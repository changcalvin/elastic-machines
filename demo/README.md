# Demo

The basics for the Demo Day demo and the 3–5 minute fallback video. The video's script is in [video-script.md](video-script.md). The video isn't recorded yet.

## The deck

[demo-day.html](demo-day.html): 7 slides in one HTML file. Open it in a browser and use the arrow keys. The eval slide carries the December 3 results from `eval/report.md`, and its PDF is [`deliverables/deck.pdf`](../deliverables/deck.pdf). After editing the slides, re-export it from Chrome's print dialog (the deck prints one slide per page).

## What it shows, in about 7 minutes

The narrative is a user story: the same buyer before and after Elastic Machines (deck slides 2 and 5).

1. **Before (30 s).** The Head of Developer Productivity at a 300-engineer company spends about $36,000 a month on Claude Code, mostly on Opus by default. Finance wants a cheaper model, but nothing says whether one would have finished the same tasks, so they'd have to guess.
2. **After: the replay, before rollout (2 min).** The dashboard's replay section, from `eval/report.json`: each strategy's cost per finished task and completion rate on 52 held-out tasks. Opus finished 47 at $0.144 per finished task. Sonnet and Haiku each finished 41, at 45% and 93% less. Both routers stayed on Opus for 44–46 tasks and saved 3–4%, because the prompt didn't predict which tasks the cheaper models fail.
3. **After: a live session (3 min).** Claude Code fixes the failing test in [`bugfix/`](bugfix/) through the gateway, with Opus requested. We run our router at the eval's setting, `CONFIDENCE=0.94`. It scores this prompt 0.935, just under the bar, so the session stays on Opus. That was measured on December 3: test passed, $0.127.

   Say it on stage: when the router isn't sure, it keeps the model you asked for. At 0.9 this session would go to Sonnet. But on the 52 held-out tasks, 0.9 sent 50 to Sonnet and finished 41, six fewer than Opus. That's always-Sonnet, which the eval rejected.
4. **After: watching it hold (1 min).** The dashboard's quality section shows re-asks and the last test run per model, and this session's test run passed. Tool calls are most of Claude Code's traffic and the judge can't check them, so these signals do. The judge panels stay empty, because nothing went to a cheaper model.
5. **Vision and business (30 s).** Next: start on Sonnet and retry on Opus when the tests fail (up to 29% saved in the eval, no task lost), and replay on each customer's own repos. About 410 US companies clear break-even. We charge 20% of verified net savings ([brief](../deliverables/brief.md#business)).

## Run it live

This needs Docker, Python 3.12 or later, Claude Code and an [Anthropic API key](https://console.anthropic.com/). From the repo root:

```sh
cp backend/.env.example backend/.env
```

In `backend/.env`, set `ANTHROPIC_API_KEY`, change `ROUTER` to `own`, and add `CONFIDENCE=0.94`. A fresh clone has no trained router, so build it. This rebuilds the eval's router exactly, with the pinned dependencies:

```sh
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -e ".[dev]"
.venv/bin/python train_router.py ../eval/labels.csv swebench_labels.csv --out router.joblib
cd ..
docker compose up --build          # gateway on localhost:8000, dashboard on localhost:5173
```

In a second terminal, from the repo root. The gateway key is the part before the colon in `GATEWAY_KEYS`:

```sh
cp -r demo/bugfix /tmp/bugfix && cd /tmp/bugfix
ANTHROPIC_BASE_URL=http://localhost:8000 ANTHROPIC_AUTH_TOKEN=<gateway key> \
  claude -p "The test in test_calc.py fails. Fix calc.py so it passes, then run the tests with pytest -q." \
  --model claude-opus-5-5 --permission-mode acceptEdits --allowedTools Read Edit "Bash(pytest:*)"
```

`pytest` must be installed where Claude Code runs it. Copying the task to `/tmp` keeps the repo's copy failing for the next run. Then open http://localhost:5173.

## Run it without keys

To see the dashboard with simulated traffic and no keys at all, from the repo root:

```sh
cp backend/.env.example backend/.env
docker compose run --rm -e DB_PATH=/data/sim.db gateway python simulate_drift.py
DB_PATH=/data/sim.db docker compose up --build
```

The simulator replays 9,000 made-up requests through the real gateway code. It covers parts 2 and 4 without spending anything, but its requests are single-turn, with no tool calls or test runs, so they don't look like Claude Code's. `docker compose down -v` clears it.

## Measured so far

Live checks with Opus requested, on the failing test in `bugfix/`:

| Date | Router | Sent the session to | Test | Cost | Same session on Opus |
| --- | --- | --- | --- | --- | --- |
| Nov 30 | Jev | Sonnet | Passed | $0.044 | $0.088 |
| Nov 30 | Our router, before eval training, confidence 0.9 | Sonnet | Passed | $0.022 | $0.044 |
| Dec 3 | Our router, trained on the eval, confidence 0.94 | Opus | Passed | $0.127 | $0.127 |

Haiku 5.5 also fixed the same test with Claude Code's tools, at medium and at high effort, for about $0.003 a session. The second router run cost less because the prompt cache was warm. One task proves the path works end to end, not that routing saves money in general. The eval's 52 held-out tasks answer that (part 2).

## Still to do

- Record the fallback video from [video-script.md](video-script.md).
- Rehearse against the clock.
