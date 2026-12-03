"""Run one phase of the eval, a few runs at a time, with a progress bar.

    backend/.venv/bin/python eval/batch.py pilot --dry-run   # list what would run, and what each rung has cost so far
    backend/.venv/bin/python eval/batch.py pilot             # pilot tasks × sonnet, opus
    backend/.venv/bin/python eval/batch.py train             # train tasks × sonnet
    backend/.venv/bin/python eval/batch.py test              # test tasks × sonnet, opus
    backend/.venv/bin/python eval/batch.py noise             # 8 test tasks × sonnet, opus, once more

Each phase also covers its Haiku rungs; those are done, so they're skipped. Pairs already in results.csv are
skipped, so the same command again picks up where it stopped and retries runs the watchdog stopped.
It starts watchdog.sh, keeps the Mac awake, and takes the key from backend/.env if EVAL_ANTHROPIC_API_KEY isn't set.
Ctrl-C stops it; run.py removes its container on the way out, and an unfinished run is not recorded.
"""
import argparse
import os
import random
import subprocess
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

from tqdm import tqdm

from common import EVAL_DIR, RESULTS, RUNG_NAMES, load_tasks, next_run, read_csv, spent_usd

NOISE_TASKS, NOISE_SEED = 8, 0  # the noise tasks: random.Random(0).sample of the sorted test task ids

PHASES = {
    "haiku": (lambda t: True, ["haiku", "haiku-high"]),
    "pilot": (lambda t: t.get("pilot"), RUNG_NAMES),
    "train": (lambda t: t["split"] == "train", ["haiku", "haiku-high", "sonnet"]),
    "test": (lambda t: t["split"] == "test", RUNG_NAMES),
}


def noise_ids(tasks: list[dict]) -> set[str]:
    test = sorted(t["task_id"] for t in tasks if t["split"] == "test")
    return set(random.Random(NOISE_SEED).sample(test, NOISE_TASKS))


def plan(phase: str, tasks: list[dict], rows: list[dict]) -> list[tuple[str, str, int]]:
    """(task_id, rung, run number) still to do. Noise wants each pair's run 2, after its run 1 exists."""
    if phase == "noise":
        ids = noise_ids(tasks)
        jobs = [(t["task_id"], r) for t in tasks if t["task_id"] in ids for r in ("sonnet", "opus")]
        missing = [j for j in jobs if next_run(rows, *j) == 1]
        if missing:
            sys.exit(f"Run `test` first: {len(missing)} noise pairs have no run 1 yet, e.g. {missing[0]}.")
        return [(t, r, 2) for t, r in jobs if next_run(rows, t, r) == 2]
    keep, rungs = PHASES[phase]
    return [(t["task_id"], r, 1) for t in tasks if keep(t) for r in rungs if next_run(rows, t["task_id"], r) == 1]


def eval_env() -> dict[str, str]:
    env = dict(os.environ)
    if not env.get("EVAL_ANTHROPIC_API_KEY"):
        dotenv = EVAL_DIR.parent / "backend" / ".env"
        for line in dotenv.read_text().splitlines() if dotenv.exists() else []:
            if line.startswith("ANTHROPIC_API_KEY="):
                env["EVAL_ANTHROPIC_API_KEY"] = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not env.get("EVAL_ANTHROPIC_API_KEY"):
        sys.exit("Set EVAL_ANTHROPIC_API_KEY, or put ANTHROPIC_API_KEY in backend/.env.")
    return env


def mean_cost(rows: list[dict], rung: str) -> str:
    costs = [float(r["cost_usd"]) for r in rows if r["rung"] == rung and r["cost_usd"]]
    return f"${sum(costs) / len(costs):.3f}/run over {len(costs)}" if costs else "no runs yet"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("phase", choices=[*PHASES, "noise"])
    parser.add_argument("-j", "--jobs", type=int, default=3, help="runs at a time (default 3)")
    parser.add_argument("--dry-run", action="store_true", help="list what would run, and stop")
    args = parser.parse_args()

    tasks, rows = load_tasks(), read_csv(RESULTS)
    jobs = plan(args.phase, tasks, rows)
    by_rung = Counter(r for _, r, _ in jobs)
    print(f"{args.phase}: {len(jobs)} runs to do. Spent so far ${spent_usd(rows):.2f}.")
    for rung, n in by_rung.items():
        print(f"  {rung:<10} {n:>3} runs   measured so far: {mean_cost(rows, rung)}")
    if args.dry_run or not jobs:
        return

    env = eval_env()
    helpers = []
    if sys.platform == "darwin":  # no idle sleep while this runs
        helpers.append(subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())]))
    if subprocess.run(["pgrep", "-f", "watchdog.sh"], capture_output=True).returncode:
        helpers.append(subprocess.Popen([str(EVAL_DIR / "watchdog.sh")], stdout=subprocess.DEVNULL))

    stop = threading.Event()

    def one(job):
        task_id, rung, run = job
        if stop.is_set():
            return job, None
        cmd = [sys.executable, str(EVAL_DIR / "run.py"), task_id, "--rung", rung] + (["--rerun"] if run > 1 else [])
        out = subprocess.run(cmd, capture_output=True, text=True, env=env)
        if "kill switch" in out.stdout + out.stderr:
            stop.set()  # run.py refuses every run past it, so start no more
        return job, out

    recorded = passed = spent = 0
    bar = tqdm(total=len(jobs), unit="run", dynamic_ncols=True)
    pool = ThreadPoolExecutor(args.jobs)
    try:
        for future in as_completed([pool.submit(one, job) for job in jobs]):
            (task_id, rung, run), out = future.result()
            row = next((r for r in read_csv(RESULTS) if r["task_id"] == task_id and r["rung"] == rung
                        and r["run"] == str(run)), None)
            if row:
                recorded += 1
                passed += row["passed"] == "1"
                spent += float(row["cost_usd"] or 0)
                verdict = "PASS" if row["passed"] == "1" else "fail"
                tqdm.write(f"{verdict}  {rung:<10} {task_id:<40} ${float(row['cost_usd']):.3f}  "
                           f"{float(row['seconds']):.0f}s  {row['error']}")
            elif out is not None:
                why = (out.stdout + out.stderr).strip().splitlines()[-1:] or ["stopped (watchdog?)"]
                tqdm.write(f"----  {rung:<10} {task_id:<40} not recorded: {why[0][:120]}")
            bar.set_postfix_str(f"passed {passed}/{recorded}, this batch ${spent:.2f}")
            bar.update()
    except KeyboardInterrupt:
        stop.set()
        tqdm.write("Stopping: waiting for the runs in progress to clean up. Unfinished runs aren't recorded.")
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
        bar.close()
        for helper in helpers:
            helper.terminate()

    rows = read_csv(RESULTS)
    print(f"Done: {recorded} of {len(jobs)} recorded, {passed} passed, ${spent:.2f} this batch, ${spent_usd(rows):.2f} in all.")
    for rung in by_rung:
        print(f"  {rung:<10} {mean_cost(rows, rung)}")
    if recorded < len(jobs):
        print(f"{len(jobs) - recorded} not recorded. " + ("Stopped early: the kill switch, or Ctrl-C." if stop.is_set()
              else "Run the same command again to do them."))


if __name__ == "__main__":
    main()
