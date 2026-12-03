"""One task × one rung → one row appended to results.csv.

    python eval/run.py TASK_ID --rung haiku                    # a run
    python eval/run.py TASK_ID --rung sonnet --rerun           # a noise rerun (gets the next run number)
    python eval/run.py TASK_ID --precheck                      # does the environment build and its tests pass?
    python eval/run.py TASK_ID --via-gateway http://host.docker.internal:8000   # the live check (step 6)
    python eval/run.py TASK_ID --rung haiku --dry-run          # print what would run, spend nothing

Needs Docker, and EVAL_ANTHROPIC_API_KEY set to the eval workspace's key (never a personal one). SWE-bench
tasks are graded by the official harness: `pip install swebench==5.0.2`. Run from the repo root, one at a time or
two or three in parallel at most.

Claude Code runs inside the task's container only, with a fresh install and an empty home. The hidden tests
are applied after the agent exits. Cost is priced per response with gateway.pricing.cost_usd, and Claude
Code's own total_cost_usd is kept in runs/ as a cross-check.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    EVAL_DIR, KILL_SWITCH_USD, LIVECHECK, PRECHECK, RESULT_FIELDS, RESULTS, RUNG, RUNG_NAMES, RUNS_DIR, append_csv,
    gateway_path, load_tasks, next_run, read_csv, spent_usd, task_by_id,
)

AGENT_TIMEOUT_S = 45 * 60
SWEBENCH_DATASET = "SWE-bench/SWE-bench_Verified"  # swebench 5.x needs the image and eval_script columns this copy has
PRECHECK_FIELDS = ["task_id", "ok", "detail"]
CLAUDE_VERSION = "2.1.334"  # pinned; bump only between phases, and say so in eval.md
# A fresh user per container (containers are never reused), so no one's settings reach a run.
AGENT_SETUP = ("useradd --create-home --shell /bin/bash agent && chown -R agent:agent /testbed"
               " && git config --system --add safe.directory /testbed"
               " && git config --system user.email agent@eval.invalid && git config --system user.name agent")
AGENT_ENV = {
    "HOME": "/home/agent", "DISABLE_AUTOUPDATER": "1",
    # Under Docker Desktop on Apple Silicon some API requests never get an answer. Claude Code drops a stream
    # that goes quiet after 3 minutes, but waits 10 for one that never starts; at 2 it retries within the run.
    # From 2026-12-03 14:30, partway through the test runs. It changes nothing for a request that gets an answer.
    "API_TIMEOUT_MS": "120000",
    "PATH": "/opt/claude:/opt/miniconda3/envs/testbed/bin:/opt/miniconda3/bin:/usr/local/sbin:/usr/local/bin"
            ":/usr/sbin:/usr/bin:/sbin:/bin",
}
LIVECHECK_FIELDS = ["task_id", "requested", "models_used", "passed", "cost_usd", "seconds", "error"]


# ---------- Claude Code's output ----------

def parse_stream(lines: list[str]) -> dict:
    """Claude Code's stream-json output → the per-response usage blocks, and the final result event.

    An assistant message can arrive as several events that share one message id and one usage block,
    so each id is counted once."""
    responses, seen, result, session = [], set(), None, None
    for line in lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "assistant":
            message = event.get("message") or {}
            key = message.get("id") or id(message)
            if key in seen or not message.get("usage"):
                continue
            seen.add(key)
            responses.append({"model": message.get("model", ""), "usage": message["usage"]})
        elif event.get("type") == "result":
            result = event
        session = session or event.get("session_id")
    return {"responses": responses, "result": result, "session_id": session}


def base_model(model: str, known: list[str]) -> str:
    """'claude-sonnet-5-5-20261101' → 'claude-sonnet-5-5'; anything unknown is returned as is."""
    for name in sorted(known, key=len, reverse=True):
        if model.startswith(name):
            return name
    return model


def model_usage_as_usage(entry: dict) -> dict:
    """One entry of the result's camelCase modelUsage → a Messages API usage block."""
    return {
        "input_tokens": entry.get("inputTokens", 0),
        "output_tokens": entry.get("outputTokens", 0),
        "cache_read_input_tokens": entry.get("cacheReadInputTokens", 0),
        "cache_creation_input_tokens": entry.get("cacheCreationInputTokens", 0),
    }


def _tokens(usage: dict) -> dict:
    writes = usage.get("cache_creation") or {}
    write = usage.get("cache_creation_input_tokens")
    if write is None:
        write = writes.get("ephemeral_5m_input_tokens", 0) + writes.get("ephemeral_1h_input_tokens", 0)
    return {
        "input_tokens": usage.get("input_tokens") or 0,
        "output_tokens": usage.get("output_tokens") or 0,
        "cache_read_tokens": usage.get("cache_read_input_tokens") or 0,
        "cache_write_tokens": write or 0,
    }


def price_run(parsed: dict, cost_usd, prices: list[str]) -> dict:
    """Total cost and tokens of a run.

    Each streamed response is priced on its own, because Haiku's long-prompt rate depends on one request's
    size, not the session's. Whatever the result's modelUsage has beyond the streamed responses is Claude
    Code's own background calls (titles, summaries), priced as one block per model."""
    cost, unpriced = 0.0, []
    totals = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0}
    streamed: dict[str, dict] = {}
    for response in parsed["responses"]:
        model = base_model(response["model"], prices)
        price = cost_usd(model, response["usage"])
        if price is None:
            unpriced.append(model)
        else:
            cost += price
        tokens = _tokens(response["usage"])
        bucket = streamed.setdefault(model, dict.fromkeys(totals, 0))
        for k, v in tokens.items():
            totals[k] += v
            bucket[k] += v

    result = parsed["result"] or {}
    for raw_model, entry in (result.get("modelUsage") or {}).items():
        model = base_model(raw_model, prices)
        whole = _tokens(model_usage_as_usage(entry))
        already = streamed.get(model, dict.fromkeys(totals, 0))
        extra = {k: max(0, whole[k] - already[k]) for k in whole}
        if not any(extra.values()):
            continue
        usage = {
            "input_tokens": extra["input_tokens"], "output_tokens": extra["output_tokens"],
            "cache_read_input_tokens": extra["cache_read_tokens"],
            "cache_creation_input_tokens": extra["cache_write_tokens"],
        }
        price = cost_usd(model, usage)
        if price is None:
            unpriced.append(model)
            price = entry.get("costUSD") or 0.0  # better than dropping it
        cost += price
        for k, v in extra.items():
            totals[k] += v
    return {"cost_usd": cost, "unpriced": sorted(set(unpriced)), "claude_cost_usd": result.get("total_cost_usd"),
            "turns": result.get("num_turns"), "models": sorted(streamed), **totals}


def run_error(result: dict | None, timed_out: bool) -> str:
    """'' for a run that ended normally, otherwise a short reason for the error column."""
    if timed_out:
        return "timeout"
    if not result:
        return "no_result"
    subtype = str(result.get("subtype") or "")
    if "budget" in subtype:
        return "budget_cap"
    if result.get("is_error") or subtype not in ("", "success"):
        text = re.sub(r"\s+", " ", str(result.get("result") or subtype))[:120]
        status = re.search(r"\b(400|404|429|500|529)\b", text)
        return f"api_{status.group(1)}: {text}" if status else f"error: {text}"
    return ""


# ---------- Docker ----------

def sh(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, text=True, capture_output=True, **kw)


def swebench_image(task_id: str) -> str:
    return f"swebench/sweb.eval.x86_64.{task_id.replace('__', '_1776_')}:latest".lower()


def claude_volume() -> str:
    """The pinned Claude Code in a Docker volume, built once and mounted read-only into every task."""
    volume = f"em-claude-{CLAUDE_VERSION}"
    if sh(["docker", "volume", "inspect", volume]).returncode == 0:
        return volume
    build = sh(["docker", "build", "--platform", "linux/amd64", "--build-arg", f"CLAUDE_VERSION={CLAUDE_VERSION}",
                "-t", f"em-claude:{CLAUDE_VERSION}", str(EVAL_DIR / "docker")])
    if build.returncode:
        raise RuntimeError(f"docker build failed:\n{build.stderr[-3000:]}")
    copy = sh(["docker", "run", "--rm", "--platform", "linux/amd64", "-v", f"{volume}:/out",
               f"em-claude:{CLAUDE_VERSION}", "cp", "/opt/claude/claude", "/out/claude"])
    if copy.returncode:
        sh(["docker", "volume", "rm", volume])
        raise RuntimeError(f"copying Claude Code into {volume} failed:\n{copy.stderr[-2000:]}")
    return volume


def start(task: dict, env: dict[str, str]) -> str:
    """The task's own image with Claude Code mounted in, and a fresh `agent` user with an empty home."""
    args = ["docker", "run", "-d", "--rm", "--platform", "linux/amd64", "-v", f"{claude_volume()}:/opt/claude:ro"]
    for key, value in env.items():
        args += ["-e", f"{key}={value}"]
    if any("host.docker.internal" in v for v in env.values()):
        args += ["--add-host", "host.docker.internal:host-gateway"]
    image = task.get("image") or swebench_image(task["task_id"])
    started = sh(args + [image, "sleep", "infinity"])
    if started.returncode:
        raise RuntimeError(started.stderr)
    container = started.stdout.strip()
    user = sh(["docker", "exec", "-u", "root", container, "bash", "-c", AGENT_SETUP])
    if user.returncode:
        stop(container)
        raise RuntimeError(f"agent setup failed: {user.stderr[-2000:]}")
    if task.get("source") == "own":
        prepare_own(container, task)
    return container


def prepare_own(container: str, task: dict) -> None:
    """Our own tasks: copy the repo in at the commit before the fix, then run its setup."""
    repo = Path(task["repo_path"]).expanduser()
    if not repo.is_absolute():
        repo = (EVAL_DIR / repo).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "repo.tar"
        sh(["git", "-C", str(repo), "archive", "--format=tar", "-o", str(archive), task["base_commit"]], check=True)
        sh(["docker", "cp", str(archive), f"{container}:/tmp/repo.tar"], check=True)
    script = "cd /testbed && tar xf /tmp/repo.tar && git init -q && git add -A && git commit -qm base"
    if task.get("setup"):
        script += f" && ({task['setup']})"
    done = sh(["docker", "exec", "-u", "root", container, "bash", "-lc",
               f"chown -R agent:agent /testbed; su agent -c {quote(script)}"])
    if done.returncode:
        raise RuntimeError(f"setup failed: {done.stderr[-2000:]}")


def quote(text: str) -> str:
    return "'" + text.replace("'", "'\"'\"'") + "'"


def stop(container: str) -> None:
    sh(["docker", "rm", "-f", container])


def agent(container: str, prompt: str, rung, timeout: int = AGENT_TIMEOUT_S,
          effort: str | None = None) -> tuple[list[str], float, bool]:
    env = [arg for k, v in AGENT_ENV.items() for arg in ("-e", f"{k}={v}")]
    cmd = ["docker", "exec", "-u", "agent", "-w", "/testbed", *env, container, "/opt/claude/claude", "-p", prompt,
           "--model", rung.model, "--effort", effort or rung.effort,
           "--output-format", "stream-json", "--verbose", "--max-budget-usd", f"{rung.cap_usd:.2f}",
           "--dangerously-skip-permissions",
           "--disallowedTools", "WebSearch,WebFetch"]  # no looking up the upstream fix
    began = time.monotonic()
    try:
        done = sh(cmd, timeout=timeout)
        return done.stdout.splitlines(), time.monotonic() - began, False
    except subprocess.TimeoutExpired as expired:
        out = expired.stdout or b""
        out = out.decode(errors="replace") if isinstance(out, bytes) else out
        return out.splitlines(), time.monotonic() - began, True


def diff(container: str, task: dict) -> str:
    """Everything the agent changed, new files included, against the task's starting commit."""
    base = task.get("base_commit") if task.get("source") != "own" else "HEAD"
    script = f"cd /testbed && git add -A >/dev/null && git diff --cached {base or 'HEAD'}"
    return sh(["docker", "exec", container, "bash", "-lc", script]).stdout


# ---------- grading (after the agent exits) ----------

def grade_swebench(task_id: str, patch: str | None, run_id: str) -> tuple[bool, str]:
    """Official SWE-bench grading: applies test_patch, runs FAIL_TO_PASS and PASS_TO_PASS.
    `patch=None` grades the gold patch, which is what --precheck uses."""
    image = swebench_image(task_id)
    if sh(["docker", "image", "inspect", image]).returncode:
        # The harness's own pull asks for the host's platform, and on Apple Silicon there is no arm64 image.
        pulled = sh(["docker", "pull", "--platform", "linux/amd64", image])
        if pulled.returncode:
            return False, f"grading_error: pull failed: {pulled.stderr[-200:]}"
    with tempfile.TemporaryDirectory() as tmp:
        if patch is None:
            predictions = "gold"
        else:
            predictions = str(Path(tmp) / "predictions.jsonl")
            with open(predictions, "w") as f:
                f.write(json.dumps({"instance_id": task_id, "model_name_or_path": "em", "model_patch": patch}) + "\n")
        done = sh([sys.executable, "-m", "swebench.harness.run_evaluation", "--dataset_name", SWEBENCH_DATASET,
                   "--split", "test", "--instance_ids", task_id, "--predictions_path", predictions,
                   "--max_workers", "1", "--run_id", run_id, "--report_dir", tmp], cwd=tmp, timeout=60 * 60)
        reports = list(Path(tmp).glob(f"*.{run_id}.json"))
        if not reports:
            return False, f"grading_error: {(done.stderr or done.stdout)[-300:]}"
        report = json.loads(reports[0].read_text())
        if task_id in report.get("error_ids", []):
            return False, "grading_error: harness error"
        return task_id in report.get("resolved_ids", []), ""


def grade_own(container: str, task: dict) -> tuple[bool, str]:
    """Our own tasks: apply the fix's test changes, then the task's test command must exit 0."""
    patch = task.get("test_patch", "")
    script = ("cd /testbed && cat > /tmp/test.patch && "
              "(git apply --whitespace=nowarn /tmp/test.patch || git apply --3way /tmp/test.patch) && "
              f"({task['test_cmd']})")
    done = subprocess.run(["docker", "exec", "-i", container, "bash", "-lc", script], input=patch, text=True,
                          capture_output=True, timeout=30 * 60)
    return done.returncode == 0, ""


def grade(container: str | None, task: dict, patch: str, run_id: str) -> tuple[bool, str]:
    if task.get("source") == "own":
        return grade_own(container, task)
    return grade_swebench(task["task_id"], patch, run_id)


# ---------- guards ----------

def check_allowed(task: dict, rung_name: str, rows: list[dict], rerun: bool) -> None:
    """The kill switches from eval.md. Raises SystemExit with the reason."""
    spent = spent_usd(rows)
    if spent >= KILL_SWITCH_USD:
        sys.exit(f"Stopped: results.csv has spent ${spent:.2f}, past the ${KILL_SWITCH_USD:.0f} kill switch.")
    if rung_name in ("sonnet", "opus") and not any(r["rung"].startswith("haiku") and not r["error"] for r in rows):
        sys.exit("Stopped: never debug on Sonnet or Opus. Get a clean Haiku run in results.csv first.")
    if rung_name == "opus" and task.get("split") != "test" and not task.get("pilot"):
        sys.exit("Stopped: Opus runs on test tasks and the pilot only.")
    done = [r for r in rows if r["task_id"] == task["task_id"] and r["rung"] == rung_name]
    if done and not rerun:
        sys.exit(f"Stopped: {task['task_id']} already has {len(done)} {rung_name} run(s). Pass --rerun for noise reruns.")


def api_key() -> str:
    key = os.environ.get("EVAL_ANTHROPIC_API_KEY")
    if not key:
        sys.exit("Set EVAL_ANTHROPIC_API_KEY to the eval workspace's key (the one with the $90 spend limit).")
    return key


# ---------- the three modes ----------

def save_raw(name: str, lines: list[str]) -> Path:
    RUNS_DIR.mkdir(exist_ok=True)
    path = RUNS_DIR / f"{re.sub(r'[^A-Za-z0-9_.-]', '-', name)}.jsonl"
    path.write_text("\n".join(lines) + "\n")
    return path


def cost_function():
    gateway_path()
    from gateway.pricing import PRICES, cost_usd
    return cost_usd, list(PRICES)


def do_run(task: dict, rung_name: str, rerun: bool, dry_run: bool) -> None:
    rung = RUNG[rung_name]
    rows = read_csv(RESULTS)
    check_allowed(task, rung_name, rows, rerun)
    run = next_run(rows, task["task_id"], rung_name)
    if dry_run:
        print(f"Would run {task['task_id']} on {rung_name} ({rung.model}, effort {rung.effort}, cap ${rung.cap_usd}), "
              f"run {run}. Spent so far ${spent_usd(rows):.2f}.")
        return
    cost_usd, prices = cost_function()
    container = start(task, {"ANTHROPIC_API_KEY": api_key()})
    try:
        lines, seconds, timed_out = agent(container, task["prompt"], rung)
        patch = diff(container, task)
        parsed = parse_stream(lines)
        error = run_error(parsed["result"], timed_out)
        passed, grade_error = (False, "") if error in ("budget_cap", "timeout") else grade(
            container, task, patch, f"{task['task_id']}-{rung_name}-{run}")
    finally:
        stop(container)
    priced = price_run(parsed, cost_usd, prices)
    cost = priced["cost_usd"]
    if timed_out and not parsed["result"]:
        cost = max(cost, rung.cap_usd)  # no final tally: count the cap, so the kill switch stays honest
    raw = save_raw(f"{task['task_id']}--{rung_name}--{run}", lines)
    row = {
        "task_id": task["task_id"], "split": task.get("split", "debug"), "rung": rung_name, "model": rung.model,
        "effort": rung.effort, "run": run, "passed": int(passed), "cost_usd": f"{cost:.6f}",
        "turns": priced["turns"] if priced["turns"] is not None else "", "seconds": f"{seconds:.1f}",
        "input_tokens": priced["input_tokens"], "output_tokens": priced["output_tokens"],
        "cache_read_tokens": priced["cache_read_tokens"], "cache_write_tokens": priced["cache_write_tokens"],
        "error": error or grade_error,
    }
    append_csv(RESULTS, RESULT_FIELDS, row)
    check = priced["claude_cost_usd"]
    print(f"{task['task_id']} {rung_name} run {run}: {'PASSED' if passed else 'failed'}, ${cost:.4f}"
          f" (Claude Code says ${check if check is not None else '?'}), {seconds:.0f}s"
          f"{', ' + row['error'] if row['error'] else ''}. Raw output: {raw.relative_to(EVAL_DIR)}")
    if priced["unpriced"]:
        print(f"  Warning: no price for {priced['unpriced']}; used Claude Code's own figure for those.")
    if check and abs(check - cost) > 0.1 * max(check, cost) + 0.005:
        print("  Warning: our cost and Claude Code's differ by more than 10%. Check the parser against this run.")


def do_precheck(task: dict) -> None:
    """SWE-bench: the gold patch must resolve the task, which needs the environment to build and
    PASS_TO_PASS to pass. Our own tasks: the untouched repo must pass `precheck_cmd` (the tests that should
    already pass). A task that fails is dropped before the split."""
    if task.get("source") == "own":
        container = start(task, {})
        try:
            done = sh(["docker", "exec", container, "bash", "-lc", f"cd /testbed && ({task['precheck_cmd']})"])
            ok, detail = done.returncode == 0, (done.stdout + done.stderr)[-200:].replace("\n", " ")
        finally:
            stop(container)
    else:
        ok, detail = grade_swebench(task["task_id"], None, f"precheck-{task['task_id']}")
    append_csv(PRECHECK, PRECHECK_FIELDS, {"task_id": task["task_id"], "ok": int(ok), "detail": detail})
    print(f"{task['task_id']}: {'ok' if ok else 'DROP'} {detail}")


def served(gateway_url: str, session_id: str | None) -> tuple[list[str], float]:
    """The models the gateway really answered a session with, and what they cost. The gateway puts the requested
    model's name on every answer, so the transcript can't tell. Asks its admin API from this machine."""
    url = gateway_url.replace("host.docker.internal", "localhost") + "/admin/requests?limit=500"
    request = urllib.request.Request(url, headers={"x-api-key": os.environ["EVAL_GATEWAY_ADMIN_TOKEN"]})
    with urllib.request.urlopen(request, timeout=30) as response:
        rows = [r for r in json.load(response) if session_id and r["session"] == session_id]
    return sorted({r["model"] for r in rows}), sum(r["cost_usd"] or 0 for r in rows)


def do_livecheck(task: dict, gateway_url: str, effort: str) -> None:
    """Step 6: run the task through the gateway (ROUTER=own), asking for Opus, and record which models
    answered, as the gateway logged it. score.py compares that with the rung our router picks in the lookup."""
    if task.get("split") != "test":
        sys.exit("The live check uses test tasks.")
    if spent_usd(read_csv(RESULTS)) + spent_usd(read_csv(LIVECHECK)) >= KILL_SWITCH_USD:
        sys.exit("Stopped: past the kill switch.")
    key = os.environ.get("EVAL_GATEWAY_KEY")
    if not key:
        sys.exit("Set EVAL_GATEWAY_KEY to a key from the gateway's GATEWAY_KEYS.")
    if not os.environ.get("EVAL_GATEWAY_ADMIN_TOKEN"):
        sys.exit("Set EVAL_GATEWAY_ADMIN_TOKEN to the gateway's ADMIN_TOKEN: the gateway, not the transcript, "
                 "knows which model answered.")
    opus = RUNG["opus"]
    container = start(task, {"ANTHROPIC_BASE_URL": gateway_url, "ANTHROPIC_AUTH_TOKEN": key})
    try:
        lines, seconds, timed_out = agent(container, task["prompt"], opus, effort=effort)
        patch = diff(container, task)
        parsed = parse_stream(lines)
        error = run_error(parsed["result"], timed_out)
        passed, grade_error = grade(container, task, patch, f"live-{task['task_id']}")
    finally:
        stop(container)
    models, cost = served(gateway_url, parsed["session_id"])
    save_raw(f"{task['task_id']}--live", lines)
    append_csv(LIVECHECK, LIVECHECK_FIELDS, {
        "task_id": task["task_id"], "requested": opus.model, "models_used": " ".join(models),
        "passed": int(passed), "cost_usd": f"{cost:.6f}", "seconds": f"{seconds:.1f}",
        "error": error or grade_error,
    })
    print(f"{task['task_id']} live: models {models}, {'PASSED' if passed else 'failed'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("task_id")
    parser.add_argument("--rung", choices=RUNG_NAMES)
    parser.add_argument("--rerun", action="store_true", help="allow a second run of the same task and rung")
    parser.add_argument("--precheck", action="store_true")
    parser.add_argument("--via-gateway", metavar="URL", help="live check through the gateway")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--tasks", default=None, help="defaults to tasks.json; candidates.json for --precheck")
    args = parser.parse_args()

    source = Path(args.tasks) if args.tasks else (EVAL_DIR / ("candidates.json" if args.precheck else "tasks.json"))
    tasks = task_by_id(load_tasks(source))
    if args.task_id not in tasks:
        sys.exit(f"{args.task_id} is not in {source.name}")
    task = tasks[args.task_id]

    if args.precheck:
        do_precheck(task)
    elif args.via_gateway:
        do_livecheck(task, args.via_gateway, RUNG["opus"].effort)
    elif args.rung:
        do_run(task, args.rung, args.rerun, args.dry_run)
    else:
        parser.error("give --rung, --precheck or --via-gateway")


if __name__ == "__main__":
    main()
