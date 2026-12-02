"""labels.csv for Calvin's train_router.py: one row per task with a Sonnet run, `sonnet_enough` = 1 if
Sonnet's first run passed. The prompt is exactly the text the agent got, from tasks.json.

    python eval/labels.py
    # then, in backend/: .venv/bin/python train_router.py ../eval/labels.csv --out router.joblib

Test rows are written too, with split=test, so the file is complete at the end; train_router.py only
reads train rows. A Sonnet run that ended on an API error is not a label (it says nothing about the task).
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import LABELS, RESULTS, first_runs, load_tasks, read_csv  # noqa: E402

FIELDS = ["task_id", "split", "prompt", "sonnet_enough"]


def build(tasks: list[dict], results: list[dict]) -> tuple[list[dict], list[str]]:
    runs = first_runs(results)
    labels, missing = [], []
    for task in tasks:
        row = runs.get((task["task_id"], "sonnet"))
        if row is None or row["error"].startswith("api_"):
            missing.append(task["task_id"])
            continue
        labels.append({"task_id": task["task_id"], "split": task["split"], "prompt": task["prompt"],
                       "sonnet_enough": int(row["passed"] == "1")})
    return labels, missing


def main() -> None:
    labels, missing = build(load_tasks(), read_csv(RESULTS))
    with open(LABELS, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(labels)
    train = [r for r in labels if r["split"] == "train"]
    enough = sum(r["sonnet_enough"] for r in train)
    print(f"Wrote {len(labels)} labels to {LABELS.name}; train: {len(train)}, {enough} Sonnet-enough.")
    if missing:
        print(f"No usable Sonnet run yet for {len(missing)} tasks: {', '.join(missing[:10])}"
              f"{' ...' if len(missing) > 10 else ''}")


if __name__ == "__main__":
    main()
