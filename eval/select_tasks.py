"""Choose the eval's tasks, then freeze the train/test split. Two steps, with the precheck between them:

    python eval/select_tasks.py candidates            # → candidates.json, SWE-bench sample + own_tasks.json
    python eval/run.py <task_id> --precheck           # for each candidate (Docker; costs no API credit)
    python eval/select_tasks.py freeze                # → tasks.json, the split. Once, before any scored run

SWE-bench tasks are sampled across difficulty buckets, with more than needed so tasks whose environment
won't build can be dropped. `freeze` keeps tasks that passed the precheck, takes each bucket's quota in
the sampled order, splits 40 train / 25 test stratified by source and difficulty, and marks 5 train
tasks as the pilot. Everything is seeded, so the same inputs give the same files.

Own-repo tasks go in own_tasks.json, a list of objects with: task_id, source "own", difficulty (same
buckets), repo_path, base_commit (the commit before the fix), image (a Docker image with the project's
runtime), setup (shell, optional), prompt (the issue or commit message through PROMPT_TEMPLATE),
test_patch (the fix's test changes, as a diff), test_cmd (exits 0 when the fix's tests and the rest of the
suite pass) and precheck_cmd (exits 0 on the untouched repo for the tests that should already pass).
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CANDIDATES, EVAL_DIR, PRECHECK, PROMPT_TEMPLATE, TASKS, load_tasks  # noqa: E402

SEED = 20261202
ROWS_URL = (
    "https://datasets-server.huggingface.co/rows?dataset=princeton-nlp/SWE-bench_Verified"
    "&config=default&split=test&offset={offset}&length=100"
)
BUCKETS = ["<15 min fix", "15 min - 1 hour", "1-4 hours", ">4 hours"]
# SWE-bench Verified is 39% / 52% / 8% / 1% by bucket. Harder tasks are over-sampled, because a set of
# mostly easy tasks overstates savings. Quotas for the ~50 SWE-bench tasks:
QUOTA = {"<15 min fix": 16, "15 min - 1 hour": 20, "1-4 hours": 12, ">4 hours": 2}
OVERSAMPLE = 1.5  # spares per bucket, for tasks the precheck drops
MAX_PER_REPO = 0.3  # Django is 46% of Verified; keep any one repo under this share of the candidates
OWN_TASKS = EVAL_DIR / "own_tasks.json"
TEST_SHARE = 25 / 65
PILOT = 5


def fetch() -> list[dict]:
    rows, offset = [], 0
    while True:
        with urllib.request.urlopen(ROWS_URL.format(offset=offset), timeout=60) as response:
            page = [r["row"] for r in json.load(response)["rows"]]
        rows += page
        if len(page) < 100:
            return rows
        offset += 100


def sample_swebench(rows: list[dict], quota: dict[str, int], seed: int = SEED,
                    exclude_repos: set[str] = frozenset()) -> list[dict]:
    """Candidates per bucket, in a seeded random order that `freeze` follows."""
    rng = random.Random(seed)
    wanted = {b: math.ceil(n * OVERSAMPLE) for b, n in quota.items()}
    limit = max(1, int(MAX_PER_REPO * sum(wanted.values())))
    per_repo: dict[str, int] = defaultdict(int)
    chosen = []
    for bucket in BUCKETS:
        pool = sorted((r for r in rows if r["difficulty"] == bucket and r["repo"] not in exclude_repos),
                      key=lambda r: r["instance_id"])
        rng.shuffle(pool)
        taken = 0
        for row in pool:
            if taken == wanted.get(bucket, 0):
                break
            if per_repo[row["repo"]] >= limit:
                continue
            per_repo[row["repo"]] += 1
            taken += 1
            chosen.append({
                "task_id": row["instance_id"],
                "source": "swebench",
                "repo": row["repo"],
                "difficulty": bucket,
                "base_commit": row["base_commit"],
                "rank": taken,  # order within the bucket; freeze takes the lowest ranks that passed
                "prompt": PROMPT_TEMPLATE.format(issue=row["problem_statement"].strip()),
            })
    return chosen


def stratified_split(tasks: list[dict], test_share: float, pilot: int, seed: int = SEED) -> list[dict]:
    """Assign `split` within each source × difficulty stratum, keeping the overall test share, then mark
    `pilot` train tasks. Largest-remainder rounding, so the test count is exact."""
    rng = random.Random(seed)
    strata: dict[tuple, list[dict]] = defaultdict(list)
    for task in sorted(tasks, key=lambda t: t["task_id"]):
        strata[(task["source"], task["difficulty"])].append(task)
    total_test = round(len(tasks) * test_share)
    ideal = {key: len(group) * test_share for key, group in strata.items()}
    counts = {key: int(v) for key, v in ideal.items()}
    leftover = sorted(strata, key=lambda k: (ideal[k] - counts[k], k), reverse=True)
    for key in leftover[: total_test - sum(counts.values())]:
        counts[key] += 1
    out = []
    for key in sorted(strata):
        group = strata[key][:]
        rng.shuffle(group)
        for i, task in enumerate(group):
            out.append({**task, "split": "test" if i < counts[key] else "train"})
    train = sorted((t for t in out if t["split"] == "train"), key=lambda t: t["task_id"])
    pilots = {t["task_id"] for t in rng.sample(train, min(pilot, len(train)))}
    for task in out:
        task["pilot"] = task["task_id"] in pilots
    return sorted(out, key=lambda t: (t["split"], t["source"], t["difficulty"], t["task_id"]))


def freeze(candidates: list[dict], passed: set[str], quota: dict[str, int]) -> list[dict]:
    keep = []
    swe = [c for c in candidates if c["source"] == "swebench" and c["task_id"] in passed]
    for bucket in BUCKETS:
        ranked = sorted((c for c in swe if c["difficulty"] == bucket), key=lambda c: c["rank"])
        keep += ranked[: quota.get(bucket, 0)]
    keep += [c for c in candidates if c["source"] == "own" and c["task_id"] in passed]
    return [{k: v for k, v in task.items() if k != "rank"} for task in keep]


def cmd_candidates(args) -> None:
    own = load_tasks(OWN_TASKS) if OWN_TASKS.exists() else []
    candidates = sample_swebench(fetch(), QUOTA, exclude_repos=set(args.exclude_repo or [])) + own
    CANDIDATES.write_text(json.dumps({"seed": SEED, "quota": QUOTA, "tasks": candidates}, indent=1) + "\n")
    by_bucket = defaultdict(int)
    for c in candidates:
        by_bucket[(c["source"], c["difficulty"])] += 1
    print(f"Wrote {len(candidates)} candidates to {CANDIDATES.name}: " +
          ", ".join(f"{s} {d}: {n}" for (s, d), n in sorted(by_bucket.items())))
    print("Next: python eval/run.py <task_id> --precheck for each, then select_tasks.py freeze.")


def cmd_freeze(args) -> None:
    if TASKS.exists() and not args.force:
        sys.exit("tasks.json exists. The split is made once; pass --force only if no run has used it yet.")
    with open(PRECHECK, newline="") as f:
        passed = {r["task_id"] for r in csv.DictReader(f) if r["ok"] == "1"}
    candidates = load_tasks(CANDIDATES)
    # --keep-spares: no own-repo tasks were made, so keep every SWE-bench candidate that passed instead.
    quota = {b: sum(c["difficulty"] == b for c in candidates) for b in BUCKETS} if args.keep_spares else QUOTA
    tasks = stratified_split(freeze(candidates, passed, quota), TEST_SHARE, PILOT)
    note = ("Frozen before any scored run. The only source of truth for the split: nothing is tuned on test, "
            "including thresholds, rule cut-offs, prompts and effort settings.")
    TASKS.write_text(json.dumps({"seed": SEED, "note": note, "tasks": tasks}, indent=1) + "\n")
    train = sum(t["split"] == "train" for t in tasks)
    print(f"Wrote {len(tasks)} tasks to {TASKS.name}: {train} train, {len(tasks) - train} test, "
          f"{sum(t['pilot'] for t in tasks)} pilot. Send it to Calvin for swebench_labels.py.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("candidates")
    c.add_argument("--exclude-repo", action="append", help="e.g. astropy/astropy if its images won't build")
    f = sub.add_parser("freeze")
    f.add_argument("--force", action="store_true")
    f.add_argument("--keep-spares", action="store_true", help="keep every candidate that passed, not just the quota")
    args = parser.parse_args()
    cmd_candidates(args) if args.cmd == "candidates" else cmd_freeze(args)


if __name__ == "__main__":
    main()
