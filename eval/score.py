"""Score every strategy on the test split → report.json (the dashboard's "Before rollout") and report.md.

    python eval/score.py

Run in the backend's virtualenv. Needs tasks.json, results.csv, operating_points.json (sweep.py),
jev_answers.json and router_scores.json (routers.py). Uses each (task, rung)'s first run; noise reruns only
feed the flip rate. Applies the decision rules from eval.md, which must be committed before this runs.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    EVAL_DIR, JEV_ANSWERS, LIVECHECK, OPERATING_POINTS, REPORT_JSON, REPORT_MD, RESULTS, RUNG, first_runs,
    gateway_path, load_tasks, read_csv, spent_usd,
)
import strategies as s  # noqa: E402

ROUTER_SCORES = EVAL_DIR / "router_scores.json"
DRAWS = 10_000
ALPHA = 0.05


# ---------- scoring ----------

def strategy_table(test: list[dict], runs: dict, points: dict, jev: dict | None, own: dict | None,
                   choose_tier, own_tier) -> list[dict]:
    """[{name, role?, outcomes}] in the order the report shows them."""
    ids = [t["task_id"] for t in test]
    table = [
        {"name": "Always Opus", "role": "baseline", "outcomes": [s.outcome(runs, i, "opus") for i in ids]},
        {"name": "Always Sonnet", "outcomes": [s.outcome(runs, i, "sonnet") for i in ids]},
        {"name": "Always Haiku", "outcomes": [s.outcome(runs, i, "haiku") for i in ids]},
        {"name": f"Simple rule (Sonnet under {points['rule_max_words']} words)",
         "outcomes": [s.outcome(runs, t["task_id"], s.rule_pick(t["prompt"], points["rule_max_words"])) for t in test]},
    ]
    if jev is not None:
        c = points["jev_confidence"]
        table.append({"name": f"Jev (confidence {c})", "outcomes": [
            s.outcome(runs, i, s.jev_pick(jev[i]["answers"], c, choose_tier)) for i in ids]})
    if own is not None:
        c = points["own_confidence"]
        table.append({"name": f"Our router (confidence {c})", "role": "ours", "outcomes": [
            s.outcome(runs, i, s.own_pick(own[i], c, own_tier)) for i in ids]})
    table.append({"name": "Sonnet, then Opus if tests fail", "role": "upper_bound",
                  "outcomes": [s.cascade(runs, i) for i in ids]})
    return table


def summarize(table: list[dict], wilson, draws: list[list[int]]) -> list[dict]:
    opus = table[0]["outcomes"]
    opus_cpc = s.cost_per_completed(opus)
    out = []
    for entry in table:
        outs = entry["outcomes"]
        n, done = len(outs), sum(o.passed for o in outs)
        low, high = wilson(done, n)
        cpc = s.cost_per_completed(outs)
        cost_low, cost_high = s.cost_interval(outs, draws)
        b, c = s.discordant(outs, opus)
        diff_low, diff_high = s.paired_difference_interval(outs, opus, draws)
        row = {
            "name": entry["name"], "completed": done, "completion_low": round(low, 4), "completion_high": round(high, 4),
            "cost_per_completed_usd": _r(cpc), "cost_low_usd": _r(cost_low), "cost_high_usd": _r(cost_high),
            "lost_vs_opus": b, "won_vs_opus": c,
            # Beyond what the dashboard reads, for report.md and anyone checking the numbers:
            "completion": round(done / n, 4), "total_cost_usd": round(sum(o.cost for o in outs), 4),
            "savings_vs_opus": _r(1 - cpc / opus_cpc) if cpc is not None and opus_cpc else None,
            "mcnemar_p": round(s.mcnemar_exact(b, c), 4),
            "completion_diff_low": round(diff_low, 4), "completion_diff_high": round(diff_high, 4),
            "five_point_rule": s.five_point_verdict(diff_low, diff_high),
            "median_seconds": _r(s.median([o.seconds for o in outs]), 1),
            "median_turns": _r(s.median([o.turns for o in outs]), 1),
            "rungs": {r: sum(o.rung == r for o in outs) for r in sorted({o.rung for o in outs})},
        }
        if "role" in entry:
            row["role"] = entry["role"]
        out.append(row)
    return out


def _r(value, digits=4):
    return None if value is None else round(value, digits)


def flip_rate(rows: list[dict], test_ids: set[str]) -> dict:
    """How often the same task on the same model flips between pass and fail across runs 1 and 2."""
    by = {}
    for r in rows:
        if r["task_id"] in test_ids and r["rung"] in ("sonnet", "opus") and r["run"] in ("1", "2"):
            by.setdefault((r["task_id"], r["rung"]), {})[r["run"]] = r["passed"] == "1"
    pairs = [v for v in by.values() if len(v) == 2]
    flips = sum(v["1"] != v["2"] for v in pairs)
    return {"pairs": len(pairs), "flips": flips, "rate": round(flips / len(pairs), 4) if pairs else None}


def live_check(rows: list[dict], runs: dict, own: dict | None, confidence: float, own_tier) -> list[dict]:
    """Did the gateway (ROUTER=own) pick the rung the lookup assumes, with the same outcome?"""
    out = []
    for r in rows:
        tid = r["task_id"]
        expected = s.own_pick(own[tid], confidence, own_tier) if own and tid in own else None
        used = set(r["models_used"].split())
        lookup = runs.get((tid, expected)) if expected else None
        out.append({
            "task_id": tid, "expected_rung": expected, "models_used": sorted(used),
            "rung_matches": expected is not None and used == {RUNG[expected].model},
            "live_passed": r["passed"] == "1",
            "lookup_passed": None if lookup is None else lookup.passed,
            "outcome_matches": lookup is not None and lookup.passed == (r["passed"] == "1"),
        })
    return out


# ---------- decision rules (eval.md) ----------

def decisions(summary: list[dict], table: list[dict], points: dict) -> list[str]:
    by_role = {r.get("role"): r for r in summary}
    by_name = {r["name"]: r for r in summary}
    outcomes = {e["name"]: e["outcomes"] for e in table}
    ours, sonnet = by_role.get("ours"), by_name["Always Sonnet"]
    jev = next((r for r in summary if r["name"].startswith("Jev")), None)
    lines = []

    # 1. Default router.
    if ours and jev:
        b, c = s.discordant(outcomes[ours["name"]], outcomes[jev["name"]])  # b: Jev passed, ours failed
        p = s.mcnemar_exact(b, c)
        overlap = _overlap(ours, jev)
        jev_better = p < ALPHA and b > c
        if not jev_better:
            verdict = "**Ship our own router as the default.** It is within the noise of Jev"
        else:
            verdict = "**Jev stays the default.** It is clearly better than our router"
        lines.append(f"1. {verdict}: on test, Jev passed {b} task(s) ours failed and ours passed {c} Jev failed "
                     f"(exact McNemar p = {p:.3f}); cost intervals {'overlap' if overlap else 'do not overlap'}.")
    else:
        lines.append("1. Default router: not decided, one of the routers has no scores.")

    # 2. Always-Sonnet.
    best = max((r["savings_vs_opus"] for r in summary if (r.get("role") == "ours" or r["name"].startswith("Jev"))
                and r["savings_vs_opus"] is not None), default=None)
    mine = sonnet["savings_vs_opus"]
    clearly_below = sonnet["completion_diff_high"] < 0
    # "At least 80% of the better router's savings", compared without dividing, so a router that saves
    # nothing or costs more than Opus still gives a verdict. Always-Sonnet has to save something itself.
    enough = best is not None and mine is not None and mine > 0 and mine >= 0.8 * best
    savings = "–" if mine is None else f"{mine:.0%}"
    versus = "no router has a cost" if best is None else f"the better router's {best:.0%}"
    if not clearly_below and enough:
        lines.append(f"2. **Always-Sonnet saves {savings} against {versus}, and is not clearly below Opus. The "
                     "headline becomes \"replay report plus a recommended default model\"; the router is secondary.**")
    else:
        why = "its completion is clearly below Opus's" if clearly_below else f"it saves {savings} against {versus}"
        lines.append(f"2. Always-Sonnet does not take the headline: {why}.")

    # 3. Haiku (decided on train by sweep.py).
    lines.append(f"3. {points.get('haiku_rule_3', 'Haiku: see operating_points.json')} "
                 f"(best Haiku rung passed {points.get('haiku_best_train_completion', 0):.0%} of train).")
    return lines


def _overlap(a: dict, b: dict) -> bool:
    if None in (a["cost_low_usd"], a["cost_high_usd"], b["cost_low_usd"], b["cost_high_usd"]):
        return False
    return a["cost_low_usd"] <= b["cost_high_usd"] and b["cost_low_usd"] <= a["cost_high_usd"]


# ---------- writing ----------

def usd(v):
    return "–" if v is None else f"${v:.2f}"


def pct(v):
    return "–" if v is None else f"{v:.0%}"


def markdown(n: int, summary: list[dict], rules: list[str], noise: dict, live: list[dict], spent: float,
             points: dict) -> str:
    lines = [
        "# Replay eval: results",
        "",
        f"Held-out test split, {n} tasks, one run per task per model. Scored {date.today():%B} {date.today().day}, "
        f"{date.today().year} by "
        "`eval/score.py`; method in [eval.md](eval.md).",
        "",
        "| Strategy | Completed | 95% interval | Cost per completed task | 95% interval | Savings vs Opus "
        "| Lost / won vs Opus | McNemar p | 5-point rule | Median time | Median turns |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in summary:
        base = r.get("role") == "baseline"
        name = r["name"] + (" *(upper bound: uses the hidden tests)*" if r.get("role") == "upper_bound" else "")
        savings = "–" if base else pct(r["savings_vs_opus"])
        lost_won = "–" if base else f"{r['lost_vs_opus']} / {r['won_vs_opus']}"
        p_value = "–" if base else r["mcnemar_p"]
        rule = "–" if base else r["five_point_rule"]
        lines.append(
            f"| {name} | {r['completed']} of {n} | {pct(r['completion_low'])}–{pct(r['completion_high'])} "
            f"| {usd(r['cost_per_completed_usd'])} | {usd(r['cost_low_usd'])}–{usd(r['cost_high_usd'])} "
            f"| {savings} | {lost_won} | {p_value} | {rule} | {r['median_seconds']}s | {r['median_turns']} |"
        )
    inconclusive = [r["name"] for r in summary if r.get("five_point_rule") == "inconclusive" and r.get("role") != "baseline"]
    lines += ["", "## Decisions", "", *rules, ""]
    if inconclusive:
        lines += [f"**Inconclusive under the 5-point rule:** {', '.join(inconclusive)}. With {n} tasks the paired "
                  "interval on completion is wider than 5 points, so these are not passes.", ""]
    lines += ["## Noise", ""]
    if noise["pairs"]:
        lines.append(f"Same task, same model, run twice: {noise['flips']} of {noise['pairs']} pairs flipped between pass "
                     f"and fail ({noise['rate']:.0%}). Router labels come from single runs, so read the router results "
                     "with that in mind.")
    else:
        lines.append("No noise reruns yet.")
    lines += ["", "## Live check through the gateway", ""]
    if live:
        rung_ok = sum(x["rung_matches"] for x in live)
        out_ok = sum(x["outcome_matches"] for x in live)
        lines.append(f"{len(live)} test tasks through the gateway with `ROUTER=own`: the rung matched the lookup on "
                     f"{rung_ok}, the outcome on {out_ok}.")
        lines += ["", "| Task | Expected rung | Models used | Live passed | Lookup passed |", "| --- | --- | --- | --- | --- |"]
        lines += [f"| {x['task_id']} | {x['expected_rung']} | {', '.join(x['models_used'])} | {x['live_passed']} "
                  f"| {x['lookup_passed']} |" for x in live]
    else:
        lines.append("Not run yet.")
    lines += [
        "", "## Operating points (chosen on train)", "",
        f"Rule: Sonnet under {points['rule_max_words']} words. Jev confidence {points['jev_confidence']}. "
        f"Our router confidence {points['own_confidence']}. Criterion: {points.get('criterion', '')}.",
        "", "## Eval cost", "", f"All runs in results.csv, debugging and failures included: ${spent:.2f}.", "",
    ]
    return "\n".join(lines)


def main() -> None:
    gateway_path()
    from gateway.policy import choose_tier, own_tier
    from gateway.tuning import wilson

    test = [t for t in load_tasks() if t["split"] == "test"]
    rows = read_csv(RESULTS)
    runs = {k: s.as_run(v) for k, v in first_runs(rows).items()}
    points = json.loads(OPERATING_POINTS.read_text())
    jev = json.loads(JEV_ANSWERS.read_text()) if JEV_ANSWERS.exists() else None
    own = json.loads(ROUTER_SCORES.read_text())["test"] if ROUTER_SCORES.exists() else None
    try:
        table = strategy_table(test, runs, points, jev, own, choose_tier, own_tier)
    except s.MissingRun as missing:
        sys.exit(f"Can't score yet: {missing}. Every test task needs run 1 on all four rungs.")
    except KeyError as missing:
        sys.exit(f"Can't score yet: no router answer for task {missing}.")

    summary = summarize(table, wilson, s.bootstrap_indices(len(test), DRAWS))
    rules = decisions(summary, table, points)
    noise = flip_rate(rows, {t["task_id"] for t in test})
    live = live_check(read_csv(LIVECHECK), runs, own, points["own_confidence"], own_tier)
    spent = spent_usd(rows) + spent_usd(read_csv(LIVECHECK))

    report = {
        "tasks": len(test),
        "note": f"Held-out test split, one run per task per model, {date.today():%B %Y}.",
        "strategies": summary,
        "decisions": rules, "noise": noise, "live_check": live, "operating_points": points,
        "eval_spend_usd": round(spent, 2),
    }
    REPORT_JSON.write_text(json.dumps(report, indent=1) + "\n")
    REPORT_MD.write_text(markdown(len(test), summary, rules, noise, live, spent, points))
    print(REPORT_MD.read_text())


if __name__ == "__main__":
    main()
