"""Both routers' raw outputs for every task, saved once, so scoring never calls a router.

    python eval/routers.py jev                     # → jev_answers.json. Needs JEV_API_KEY; resumes if stopped
    python eval/routers.py own --model backend/router.joblib [--extra backend/swebench_labels.csv]
                                                   # → router_scores.json

Jev is asked exactly as production asks it (gateway.router.jev_answers), once per task.

Our router's score is the chance Sonnet finishes the task. On test tasks it comes from Calvin's
router.joblib, which was trained on train rows only. On train tasks the shipped model has seen the labels,
so for the confidence sweep each train task is scored by a model trained without it (5-fold, same
pipeline as train_router.py, with any --extra stand-in labels always in training).

Run in the backend's virtualenv (Python 3.12, httpx, scikit-learn).
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import EVAL_DIR, JEV_ANSWERS, LABELS, gateway_path, load_tasks  # noqa: E402

ROUTER_SCORES = EVAL_DIR / "router_scores.json"
FOLDS = 5


async def ask_all(tasks: list[dict], saved: dict) -> dict:
    os.environ.setdefault("DB_PATH", ":memory:")
    if not os.environ.get("JEV_API_KEY"):
        sys.exit("Set JEV_API_KEY (from Calvin) first.")
    gateway_path()
    import httpx
    from gateway.router import jev_answers

    async with httpx.AsyncClient() as http:
        for task in tasks:
            if task["task_id"] in saved:
                continue
            body = {"messages": [{"role": "user", "content": task["prompt"]}]}
            answers, input_tokens = await jev_answers(http, body, task["prompt"])
            saved[task["task_id"]] = {"answers": answers, "input_tokens": input_tokens}
            JEV_ANSWERS.write_text(json.dumps(saved, indent=1, sort_keys=True) + "\n")  # resumable
            print(f"  {task['task_id']}")
    return saved


def cmd_jev(_args) -> None:
    saved = json.loads(JEV_ANSWERS.read_text()) if JEV_ANSWERS.exists() else {}
    saved = asyncio.run(ask_all(load_tasks(), saved))
    print(f"{len(saved)} tasks in {JEV_ANSWERS.name}.")


def read_labels(path: Path) -> list[dict]:
    with open(path, newline="") as f:
        return [r for r in csv.DictReader(f) if (r.get("split") or "train") == "train"]


def out_of_fold(train: list[dict], extra: list[dict]) -> dict[str, float]:
    """Each train task's score from a model that never saw it."""
    gateway_path()
    sys.path.insert(0, str(EVAL_DIR.parent / "backend"))
    from sklearn.model_selection import StratifiedKFold
    from train_router import pipeline

    y = [r["sonnet_enough"].strip() == "1" for r in train]
    folds = StratifiedKFold(n_splits=min(FOLDS, max(2, min(sum(y), len(y) - sum(y)))), shuffle=True, random_state=0)
    scores = {}
    for fit, held in folds.split(train, y):
        rows = [train[i] for i in fit] + extra
        model = pipeline().fit([r["prompt"] for r in rows], [r["sonnet_enough"].strip() == "1" for r in rows])
        probs = model.predict_proba([train[i]["prompt"] for i in held])[:, 1]
        for i, p in zip(held, probs):
            scores[train[i]["task_id"]] = float(p)
    return scores


def cmd_own(args) -> None:
    import joblib

    tasks = load_tasks()
    model = joblib.load(args.model)
    test = [t for t in tasks if t["split"] == "test"]
    test_scores = dict(zip((t["task_id"] for t in test),
                           (float(p) for p in model.predict_proba([t["prompt"] for t in test])[:, 1])))
    extra = [row for path in args.extra for row in read_labels(Path(path))]
    train_scores = out_of_fold(read_labels(LABELS), extra)
    ROUTER_SCORES.write_text(json.dumps({
        "model": str(args.model), "extra": args.extra,
        "train_out_of_fold": train_scores, "test": test_scores,
    }, indent=1, sort_keys=True) + "\n")
    print(f"Scored {len(train_scores)} train tasks (out of fold) and {len(test_scores)} test tasks.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("jev")
    own = sub.add_parser("own")
    own.add_argument("--model", default=str(EVAL_DIR.parent / "backend" / "router.joblib"))
    own.add_argument("--extra", action="append", default=[], help="stand-in label CSVs used in training")
    args = parser.parse_args()
    cmd_jev(args) if args.cmd == "jev" else cmd_own(args)


if __name__ == "__main__":
    main()
