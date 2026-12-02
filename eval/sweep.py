"""Choose every operating point on train, never on test: the simple rule's word cut-off N, and the
confidence for Jev and for our router.

    python eval/sweep.py          # → sweep.csv, sweep.svg, operating_points.json; prints the Haiku check

Train has no Opus runs except the pilot's, so wherever a strategy picks Opus on a train task without one,
Opus's outcome is estimated: it passes with the pilot's Opus pass rate and costs the pilot's mean Opus
cost. Every strategy, always-Opus included, gets the same estimate, so the comparison stays fair.

The rule, written down before looking (see eval.md, Decision rules): for each strategy, take the setting with
the lowest estimated cost per completed task whose estimated completion is no more than 5 points below
always-Opus's. Ties go to the safer setting (higher confidence, smaller N). If nothing qualifies, take the
safest setting.

Run in the backend's virtualenv. Needs results.csv, jev_answers.json and router_scores.json.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    EVAL_DIR, JEV_ANSWERS, OPERATING_POINTS, RESULTS, first_runs, gateway_path, load_tasks, read_csv,
)
import strategies as s  # noqa: E402

ROUTER_SCORES = EVAL_DIR / "router_scores.json"
SWEEP_CSV = EVAL_DIR / "sweep.csv"
SWEEP_SVG = EVAL_DIR / "sweep.svg"
CONFIDENCES = [round(0.5 + i / 100, 2) for i in range(50)]  # 0.50 … 0.99
MARGIN = 0.05


def opus_estimate(train: list[dict], runs: dict) -> tuple[float, float]:
    """The pilot's Opus pass rate and mean cost."""
    pilot = [runs[(t["task_id"], "opus")] for t in train if (t["task_id"], "opus") in runs]
    if not pilot:
        raise SystemExit("No Opus runs on train: run the pilot first.")
    return sum(r.passed for r in pilot) / len(pilot), sum(r.cost for r in pilot) / len(pilot)


def expected(runs: dict, task_id: str, rung: str, opus: tuple[float, float]) -> tuple[float, float]:
    """(expected pass, expected cost) of one task on one rung, using the Opus estimate where needed."""
    if rung == "opus" and (task_id, "opus") not in runs:
        return opus
    run = s.lookup(runs, task_id, rung)
    if rung != "opus" and run.error.startswith(s.ROUND_UP_ERRORS):
        rate, cost = expected(runs, task_id, "opus", opus)
        return rate, run.cost + cost
    return float(run.passed), run.cost


def evaluate(train: list[dict], picks: dict[str, str], runs: dict, opus: tuple[float, float]) -> dict:
    passed = cost = 0.0
    for task in train:
        p, c = expected(runs, task["task_id"], picks[task["task_id"]], opus)
        passed += p
        cost += c
    return {"completion": passed / len(train), "cost_per_completed": cost / passed if passed else None,
            "share_opus": sum(r == "opus" for r in picks.values()) / len(train)}


def choose(points: list[dict], floor: float) -> dict:
    """Cheapest point within the margin of always-Opus; ties and fallbacks go to the safest (last) point."""
    ok = [p for p in points if p["completion"] >= floor - MARGIN and p["cost_per_completed"] is not None]
    if not ok:
        return points[-1]
    best = min(p["cost_per_completed"] for p in ok)
    return [p for p in ok if p["cost_per_completed"] == best][-1]


def sweep(train: list[dict], runs: dict, jev: dict, own: dict, choose_tier, own_tier) -> tuple[list[dict], dict]:
    opus = opus_estimate(train, runs)
    always = {name: evaluate(train, {t["task_id"]: name for t in train}, runs, opus)
              for name in ("opus", "sonnet", "haiku", "haiku-high")}
    floor = always["opus"]["completion"]
    rows = [{"strategy": f"always {k}", "setting": "", **v} for k, v in always.items()]

    # Smaller N is safer (more Opus). Sorted safest last for choose().
    cuts = sorted({s.words(t["prompt"]) + 1 for t in train} | {0}, reverse=True)
    rule = [{"strategy": "rule", "setting": n, **evaluate(
        train, {t["task_id"]: s.rule_pick(t["prompt"], n) for t in train}, runs, opus)} for n in cuts]
    jev_points = [{"strategy": "jev", "setting": c, **evaluate(
        train, {t["task_id"]: s.jev_pick(jev[t["task_id"]]["answers"], c, choose_tier) for t in train},
        runs, opus)} for c in CONFIDENCES]
    own_points = [{"strategy": "own", "setting": c, **evaluate(
        train, {t["task_id"]: s.own_pick(own[t["task_id"]], c, own_tier) for t in train}, runs, opus)}
        for c in CONFIDENCES]
    rows += rule + jev_points + own_points

    chosen = {"rule_max_words": choose(rule, floor)["setting"],
              "jev_confidence": choose(jev_points, floor)["setting"],
              "own_confidence": choose(own_points, floor)["setting"]}
    haiku_rate = max(always["haiku"]["completion"], always["haiku-high"]["completion"])
    summary = {
        **chosen,
        "train_tasks": len(train),
        "opus_estimate": {"pass_rate": opus[0], "cost_usd": opus[1]},
        "always_opus_completion_estimate": floor,
        "haiku_best_train_completion": haiku_rate,
        "haiku_rule_3": "Haiku passes under 10% of train: our router stays Sonnet-or-Opus"
                        if haiku_rate < 0.10 else "Haiku passes at least 10% of train: consider a Haiku rung",
        "criterion": f"lowest estimated cost per completed task with completion >= always-Opus - {MARGIN:.2f}",
    }
    return rows, summary


def svg(rows: list[dict]) -> str:
    """Cost against completion for each family of settings, a small dependency-free chart."""
    w, h, pad = 640, 400, 50
    pts = [r for r in rows if r["cost_per_completed"] is not None]
    max_cost = max((r["cost_per_completed"] for r in pts), default=1) * 1.1 or 1
    x = lambda c: pad + (w - 2 * pad) * c / max_cost  # noqa: E731
    y = lambda p: h - pad - (h - 2 * pad) * p  # noqa: E731
    colors = {"rule": "#8a6d00", "jev": "#1f6fb2", "own": "#b2391f"}
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" font-family="sans-serif" font-size="11">',
           f'<rect width="{w}" height="{h}" fill="white"/>',
           f'<line x1="{pad}" y1="{h - pad}" x2="{w - pad}" y2="{h - pad}" stroke="#555"/>',
           f'<line x1="{pad}" y1="{pad}" x2="{pad}" y2="{h - pad}" stroke="#555"/>',
           f'<text x="{w / 2}" y="{h - 12}" text-anchor="middle">Estimated cost per completed task (USD), train</text>',
           f'<text x="14" y="{h / 2}" transform="rotate(-90 14 {h / 2})" text-anchor="middle">Estimated completion</text>']
    for family, color in colors.items():
        line = [r for r in pts if r["strategy"] == family]
        if line:
            path = " ".join(f"{x(r['cost_per_completed']):.1f},{y(r['completion']):.1f}" for r in line)
            out.append(f'<polyline points="{path}" fill="none" stroke="{color}" stroke-width="1.5"/>')
            out.append(f'<text x="{w - pad + 4}" y="{pad + 14 * list(colors).index(family)}" fill="{color}">{family}</text>')
    for r in pts:
        if r["strategy"].startswith("always"):
            out.append(f'<circle cx="{x(r["cost_per_completed"]):.1f}" cy="{y(r["completion"]):.1f}" r="4" fill="#222"/>')
            out.append(f'<text x="{x(r["cost_per_completed"]) + 6:.1f}" y="{y(r["completion"]) - 6:.1f}">{r["strategy"]}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def main() -> None:
    gateway_path()
    from gateway.policy import choose_tier, own_tier

    train = [t for t in load_tasks() if t["split"] == "train"]
    runs = {k: s.as_run(v) for k, v in first_runs(read_csv(RESULTS)).items()}
    jev = json.loads(JEV_ANSWERS.read_text())
    own = json.loads(ROUTER_SCORES.read_text())["train_out_of_fold"]
    missing = [t["task_id"] for t in train if t["task_id"] not in own]
    if missing:
        print(f"Leaving out {len(missing)} train tasks with no label yet: {', '.join(missing[:5])}")
        train = [t for t in train if t["task_id"] in own]
    rows, summary = sweep(train, runs, jev, own, choose_tier, own_tier)

    import csv
    with open(SWEEP_CSV, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["strategy", "setting", "completion", "cost_per_completed", "share_opus"])
        writer.writeheader()
        writer.writerows(rows)
    SWEEP_SVG.write_text(svg(rows))
    OPERATING_POINTS.write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary, indent=1))
    print(f"Calvin: set CONFIDENCE = {summary['own_confidence']} in gateway/policy.py if our router ships "
          f"(Jev's chosen point is {summary['jev_confidence']}).")


if __name__ == "__main__":
    main()
