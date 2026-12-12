"""Demo Day terminal walkthrough: six simulated Claude Code sessions through Elastic Machines.

    python deliverables/demo_sim.py        # about a minute
    python deliverables/demo_sim.py 3      # three times faster, for rehearsal

Everything here is scripted: no network, no keys, no model calls. The sessions, repos and test names are
made up; the mix (most pass on Sonnet, a few move up to Opus) and the ~29% saving follow the eval's
52 held-out tasks (eval/report.md), which the dashboard's "With vs without" section replays.
"""
import sys
import time

SPEED = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0

RESET, BOLD, DIM = "\033[0m", "\033[1m", "\033[2m"
GREEN, RED, SONNET, OPUS = "\033[32m", "\033[31m", "\033[96m", "\033[95m"

# repo, issue, test file, Sonnet's edit and test run, then Opus's (None when Sonnet passed), Sonnet cost,
# Opus cost. A test run is a string of "." and "F"; Opus's cost is also what an always-Opus team pays.
SESSIONS = [
    ("payments-api", "Invoice totals round the wrong way", "tests/test_invoice.py",
     ("billing/invoice.py", "........"), None, 0.08, 0.14),
    ("search-web", "An empty search query crashes the results page", "tests/test_search.py",
     ("search/query.py", "......"), None, 0.07, 0.12),
    ("mobile-sync", "Offline edits overwrite newer server changes", "tests/test_sync.py",
     ("sync/merge.py", "..F.F...F.."), ("sync/merge.py, sync/clock.py", "..........."), 0.09, 0.17),
    ("auth-service", "Refresh tokens expire an hour early", "tests/test_tokens.py",
     ("auth/tokens.py", "........."), None, 0.06, 0.15),
    ("data-pipeline", "CSV export drops the last row", "tests/test_export.py",
     ("export/csv_writer.py", "......."), None, 0.07, 0.13),
    ("notifications", "A retry sends the same email twice", "tests/test_retry.py",
     ("notify/retry.py", "....."), None, 0.06, 0.14),
]


def pause(seconds):
    time.sleep(seconds / SPEED)


def say(text="", wait=0.35):
    print(text, flush=True)
    pause(wait)


def work(model, color, files):
    """A spinner while Claude Code works, then the files it edited."""
    for i in range(16):
        frame = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[i % 10]
        print(f"\r   {color}{frame}{RESET} Claude Code is working on {color}{model}{RESET}…", end="", flush=True)
        pause(0.1)
    say(f"\r\033[K   ✎ {color}{model}{RESET} edited {files}")


def pytest(test_file, run):
    """pytest -q, one result character at a time. True when every test passed."""
    say(f"   {DIM}${RESET} pytest -q", 0.4)
    print(f"   {test_file:<22}", end="", flush=True)
    for char in run:
        print(f"{RED}F{RESET}" if char == "F" else f"{GREEN}.{RESET}", end="", flush=True)
        pause(0.11)
    failed, passed = run.count("F"), run.count(".")
    padding = " " * (14 - len(run))
    if failed:
        say(f"{padding}{RED}{BOLD}{failed} failed{RESET}, {passed} passed {RED}✗{RESET}", 0.7)
    else:
        say(f"{padding}{GREEN}{BOLD}{passed} passed{RESET} {GREEN}✓{RESET}", 0.5)
    return not failed


def main():
    say(f"\n{BOLD}Elastic Machines{RESET} {DIM}· simulated Claude Code sessions at a 300-engineer company{RESET}", 0.2)
    say(f"Every session starts on {SONNET}Sonnet 5.5{RESET} and moves up to {OPUS}Opus 5.5{RESET} only if its tests fail.", 1.2)

    ours = opus_only = 0.0
    moved = 0
    for n, (repo, issue, test_file, first, retry, sonnet_cost, opus_cost) in enumerate(SESSIONS, 1):
        say(f"\n{BOLD}━━ {n}/{len(SESSIONS)}  {repo}{RESET} · {issue}", 0.5)
        work("Sonnet 5.5", SONNET, first[0])
        cost = sonnet_cost
        if not pytest(test_file, first[1]):
            moved += 1
            say(f"   {OPUS}{BOLD}↑ Tests failed. Moving the session up to Opus 5.5{RESET}", 0.8)
            work("Opus 5.5", OPUS, retry[0])
            pytest(test_file, retry[1])
            cost += opus_cost
            say(f"   {BOLD}${cost:.2f}{RESET} {DIM}(${sonnet_cost:.2f} Sonnet + ${opus_cost:.2f} Opus) · always Opus: ${opus_cost:.2f}{RESET}", 1.0)
        else:
            say(f"   {BOLD}${cost:.2f}{RESET} {DIM}· always Opus: ${opus_cost:.2f}{RESET}", 1.0)
        ours += cost
        opus_only += opus_cost

    count = len(SESSIONS)
    say(f"\n{BOLD}━━ {count} sessions{RESET}", 0.4)
    say(f"   {'':<16}{'Elastic Machines':>18}{'Always Opus':>14}", 0.3)
    say(f"   {'Cost':<16}{BOLD}{f'${ours:.2f}':>18}{RESET}{f'${opus_only:.2f}':>14}   "
        f"{GREEN}{BOLD}{1 - ours / opus_only:.0%} less{RESET}", 0.3)
    say(f"   {'Tests passing':<16}{f'{count} of {count}':>18}{f'{count} of {count}':>14}", 0.3)
    say(f"   {DIM}{count - moved} stayed on Sonnet · {moved} moved up to Opus{RESET}\n", 0)


if __name__ == "__main__":
    main()
