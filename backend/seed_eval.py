"""Fills an empty gateway database with the eval's 52 held-out tasks, logged the way the gateway logs a
session that starts on Sonnet and moves up to Opus when its tests fail. Gives the dashboard's "After rollout"
and "Quality" pages the same numbers as the deck: $4.86 spent against $6.75 for always-Opus, 48 of 52 passing.

    docker compose run --rm gateway python seed_eval.py

Each task's outcome, cost and tokens are its real eval runs (eval/results.csv, run 1). Moving up used the
benchmark's tests, so like the deck's 28% it's a best case. Its team is the task's repo.
"""
import csv
import json
import os
from pathlib import Path

from gateway import store

EVAL = Path(os.environ.get("EVAL_DIR", "/eval"))  # compose mounts ./eval here
OPUS = "claude-opus-5-5"

if store.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0]:
    raise SystemExit("The database already has requests. Run `docker compose down -v` first.")

repos = {t["task_id"]: t["repo"].split("/")[1] for t in json.loads((EVAL / "tasks.json").read_text())["tasks"]}
runs = {}
for row in csv.DictReader((EVAL / "results.csv").open()):
    if row["split"] == "test" and row["run"] == "1" and row["rung"] in ("sonnet", "opus"):
        runs.setdefault(row["task_id"], {})[row["rung"]] = row


def request(task: str, run: dict, route: str, baseline: float) -> None:
    store.log(
        team=repos[task], conversation=task, requested_model=OPUS, model=run["model"], tier=run["rung"], route=route,
        status=200, stop_reason="end_turn", cost_usd=float(run["cost_usd"]), baseline_usd=baseline,
        input_tokens=int(run["input_tokens"]), output_tokens=int(run["output_tokens"]),
        cache_read_tokens=int(run["cache_read_tokens"]), cache_write_tokens=int(run["cache_write_tokens"]),
        tests="passed" if run["passed"] == "1" else "failed",
        coverage="tool_call" if run["rung"] != "opus" else None,  # Claude Code's turns are tool calls
    )


for task, rungs in sorted(runs.items()):
    sonnet, opus = rungs["sonnet"], rungs["opus"]
    # Always-Opus would have paid Opus's run once, so the whole baseline sits on the first request.
    request(task, sonnet, "routed", float(opus["cost_usd"]))
    if sonnet["passed"] != "1":
        request(task, opus, "escalated", 0.0)

total = store.summary()["total"]
print(f"{total['conversations']} tasks, {total['requests']} requests: "
      f"${total['spend_usd']:.2f} spent, ${total['baseline_usd']:.2f} on always-Opus")
