"""What every eval script shares: the rungs, the per-run caps, the files and the prompt template.

Plain standard library, so the scripts that don't touch the gateway run on any Python 3.9+.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from typing import NamedTuple

EVAL_DIR = Path(__file__).resolve().parent
TASKS = EVAL_DIR / "tasks.json"
CANDIDATES = EVAL_DIR / "candidates.json"
RESULTS = EVAL_DIR / "results.csv"
PRECHECK = EVAL_DIR / "precheck.csv"
LIVECHECK = EVAL_DIR / "livecheck.csv"
LABELS = EVAL_DIR / "labels.csv"
JEV_ANSWERS = EVAL_DIR / "jev_answers.json"
OPERATING_POINTS = EVAL_DIR / "operating_points.json"
REPORT_JSON = EVAL_DIR / "report.json"
REPORT_MD = EVAL_DIR / "report.md"
RUNS_DIR = EVAL_DIR / "runs"  # Claude Code's raw JSON output, one file per run

# One effort level for Sonnet and Opus, because the gateway keeps the effort Claude Code sent when it swaps
# Opus for Sonnet. `medium` is the budget choice from eval.md; change it here after the pilot, and say so there.
EFFORT = "medium"


class Rung(NamedTuple):
    name: str
    model: str
    effort: str
    cap_usd: float  # --max-budget-usd


# Cheapest first, matching gateway.policy.TIERS, so a tier index from choose_tier/own_tier is an index here.
RUNGS = [
    Rung("haiku", "claude-haiku-5-5", "medium", 0.50),
    Rung("haiku-high", "claude-haiku-5-5", "high", 0.50),
    Rung("sonnet", "claude-sonnet-5-5", EFFORT, 1.50),
    Rung("opus", "claude-opus-5-5", EFFORT, 3.00),
]
RUNG = {rung.name: rung for rung in RUNGS}
RUNG_NAMES = [rung.name for rung in RUNGS]

KILL_SWITCH_USD = 85.0  # run.py refuses to start once results.csv has spent this much

PROMPT_TEMPLATE = "{issue}\n\nFix this issue. Don't modify the tests."

RESULT_FIELDS = [
    "task_id", "split", "rung", "model", "effort", "run", "passed", "cost_usd", "turns", "seconds",
    "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "error",
]


def load_tasks(path: Path = TASKS) -> list[dict]:
    with open(path) as f:
        data = json.load(f)
    return data["tasks"] if isinstance(data, dict) else data


def task_by_id(tasks: list[dict]) -> dict[str, dict]:
    return {task["task_id"]: task for task in tasks}


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def append_csv(path: Path, fields: list[str], row: dict) -> None:
    """Append one row, writing the header first if the file is new. Rows are never edited."""
    new = not path.exists() or path.stat().st_size == 0
    with open(path, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        if new:
            writer.writeheader()
        writer.writerow({field: row.get(field, "") for field in fields})


def spent_usd(rows: list[dict]) -> float:
    return sum(float(row["cost_usd"] or 0) for row in rows)


def next_run(rows: list[dict], task_id: str, rung: str) -> int:
    runs = [int(r["run"]) for r in rows if r["task_id"] == task_id and r["rung"] == rung]
    return max(runs, default=0) + 1


def first_runs(rows: list[dict]) -> dict[tuple[str, str], dict]:
    """(task_id, rung) -> that pair's run 1. Scoring and labels use first runs; reruns are only for noise."""
    return {(r["task_id"], r["rung"]): r for r in rows if r["run"] == "1"}


def gateway_path() -> None:
    """Make `import gateway` work from the repo checkout without installing it."""
    backend = str(EVAL_DIR.parent / "backend")
    if backend not in sys.path:
        sys.path.insert(0, backend)
