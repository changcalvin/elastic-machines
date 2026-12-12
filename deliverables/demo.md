# Demo

The basics for the Demo Day demo. The fallback video is [demo-video.mp4](demo-video.mp4).

## The deck

[deck.html](deck.html): 9 slides in one HTML file. Open it in a browser and use the arrow keys. The eval slide carries the December 3 results from `eval/report.md`, and its PDF is [deck.pdf](deck.pdf). After editing the slides, re-export it from Chrome's print dialog (the deck prints one slide per page).

## What it shows, in about 7 minutes

The narrative is a user story: the same buyer before and after Elastic Machines (deck slides 2 and 6).

1. **Before (30 s).** The Head of Developer Productivity at a 300-engineer company spends about $36,000 a month on Claude Code, mostly on Opus by default. Finance wants a cheaper model, but nothing says whether one would have finished the same tasks, so they'd have to guess.
2. **After: a team's sessions (1 min).** `python3 deliverables/demo_sim.py` plays six simulated Claude Code sessions in the terminal. Each starts on Sonnet and runs its tests. The one whose tests fail moves up to Opus and passes there. It's scripted: no network, keys or model calls.
3. **After: all 52 tasks, with and without (1 min).** The dashboard's first tab, "With vs without", replays the eval's 52 held-out tasks two ways, with each task's real outcome and cost. Always Opus finished 47 for $6.75. Elastic Machines (start on Sonnet, move up to Opus when the tests fail) finished 48 for $4.86, 29% less per finished task. Moving up used the benchmark's tests, so treat it as a best case.
4. **The evidence (1 min).** The "Before rollout" tab's table: both routers guessed from the prompt and saved 3–4%, because the prompt doesn't show which tasks the cheaper models fail. Checking the tests did.
5. **Vision and business (30 s).** Next: move up on each team's own repos and tests, then add GPT, Gemini and open models. About 410 US companies clear break-even. We charge 20% of verified net savings ([brief](brief.md#business)).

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
cp -r deliverables/bugfix /tmp/bugfix && cd /tmp/bugfix
ANTHROPIC_BASE_URL=http://localhost:8000 ANTHROPIC_AUTH_TOKEN=<gateway key> \
  claude -p "The test in test_calc.py fails. Fix calc.py so it passes, then run the tests with pytest -q." \
  --model claude-opus-5-5 --permission-mode acceptEdits --allowedTools Read Edit "Bash(pytest:*)"
```

`pytest` must be installed where Claude Code runs it. Copying the task to `/tmp` keeps the repo's copy failing for the next run. Then open http://localhost:5173.

## Run it without keys

To see the dashboard with simulated traffic and no keys at all, from the repo root:

```sh
cp backend/.env.example backend/.env
docker compose run --rm -e DB_PATH=/data/sim.db -e ROUTER=jev gateway python simulate_drift.py
DB_PATH=/data/sim.db docker compose up --build
```

The simulator replays 9,000 made-up requests through the real gateway code. It fills the dashboard's "After rollout" and "Quality" tabs without spending anything, but its requests are single-turn, with no tool calls or test runs, so they don't look like Claude Code's. `docker compose down -v` clears it.

## Measured so far

Live checks with Opus requested, on the failing test in `bugfix/`:

| Date | Router | Sent the session to | Test | Cost | Same session on Opus |
| --- | --- | --- | --- | --- | --- |
| Nov 30 | Jev | Sonnet | Passed | $0.044 | $0.088 |
| Nov 30 | Our router, before eval training, confidence 0.9 | Sonnet | Passed | $0.022 | $0.044 |
| Dec 3 | Our router, trained on the eval, confidence 0.94 | Opus | Passed | $0.127 | $0.127 |

Haiku 5.5 also fixed the same test with Claude Code's tools, at medium and at high effort, for about $0.003 a session. The second router run cost less because the prompt cache was warm. One task proves the path works end to end, not that routing saves money in general. The eval's 52 held-out tasks answer that (part 2).
