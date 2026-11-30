"""Free training labels for our router, from SWE-bench Verified's human difficulty ratings.

    .venv/bin/python swebench_labels.py ../eval/tasks.json --out swebench_labels.csv
    .venv/bin/python train_router.py ../eval/labels.csv swebench_labels.csv

A stand-in, not the real label. `sonnet_enough` is 1 when annotators judged the fix to take under an
hour: 455 of the 500 tasks, close to the share we expect Sonnet to finish. The eval's own runs give
the real label. Every task in the eval's tasks.json is left out, train and test alike, so no eval task
can leak into training and no task gets two labels.
"""
import argparse
import csv
import json
import urllib.request

ROWS_URL = (
    "https://datasets-server.huggingface.co/rows?dataset=princeton-nlp/SWE-bench_Verified"
    "&config=default&split=test&offset={offset}&length=100"
)
UNDER_AN_HOUR = {"<15 min fix", "15 min - 1 hour"}


def fetch() -> list[dict]:
    rows, offset = [], 0
    while True:
        with urllib.request.urlopen(ROWS_URL.format(offset=offset), timeout=30) as response:
            page = [r["row"] for r in json.load(response)["rows"]]
        rows += page
        if len(page) < 100:
            return rows
        offset += 100


def build(rows: list[dict], exclude: set[str]) -> list[dict]:
    # ponytail: the issue text alone is the prompt. Add the eval's prompt template if TF-IDF starts keying on it.
    return [
        {
            "task_id": row["instance_id"],
            "split": "train",
            "prompt": row["problem_statement"],
            "sonnet_enough": int(row["difficulty"] in UNDER_AN_HOUR),
        }
        for row in rows
        if row["instance_id"] not in exclude
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tasks", help="the eval's tasks.json; every task_id in it is left out")
    parser.add_argument("--out", default="swebench_labels.csv")
    args = parser.parse_args()

    with open(args.tasks) as f:
        tasks = json.load(f)
    tasks = tasks.get("tasks", []) if isinstance(tasks, dict) else tasks
    exclude = {task["task_id"] for task in tasks}

    labels = build(fetch(), exclude)
    with open(args.out, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["task_id", "split", "prompt", "sonnet_enough"])
        writer.writeheader()
        writer.writerows(labels)
    enough = sum(row["sonnet_enough"] for row in labels)
    print(f"Wrote {len(labels)} labels to {args.out}, {enough} marked Sonnet-enough; left out {len(exclude)} eval tasks")


if __name__ == "__main__":
    main()
