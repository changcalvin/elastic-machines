# Demo

The basics for the Demo Day demo and the 3–5 minute fallback video. Neither the video nor a rehearsed script exists yet.

## What it shows, in about 7 minutes

1. **The problem (30 s).** A 300-engineer company spends about $36,000 a month on Claude Code, mostly on Opus by default. Would a cheaper model have finished the same tasks?
2. **Before rollout (2 min).** The dashboard's replay section: each strategy's cost per finished task and completion rate on held-out tasks. The strategies are always Opus, always Sonnet, a prompt-length rule, Jev, and our router. This needs `eval/report.json` from the eval.
3. **Live (3 min).** Claude Code fixes the failing test in [`bugfix/`](bugfix/) through the gateway, with Opus requested. The router sends the session to Sonnet, the test passes, and the dashboard shows the saving and the passing test run.
4. **After rollout (1 min).** The dashboard's quality section:
   - re-asks and test outcomes per model
   - how much of the traffic the judge can check: tool calls are most of it, and the judge can't check those
   - the judge's verdicts
5. **Business (30 s).** About 410 US companies clear break-even. We charge 20% of verified net savings ([market size](../docs/market-size.md)).

## Run it live

This needs `ANTHROPIC_API_KEY` in `backend/.env`, plus `JEV_API_KEY` for `ROUTER=jev` or a trained `router.joblib` for `ROUTER=own`. From the repo root:

```sh
docker compose up --build          # or run the gateway and dashboard as in the main README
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

The [main README](../README.md#without-api-keys) shows the dashboard with simulated traffic. It covers parts 2 and 4 without spending anything, but its traffic isn't Claude Code's.

## Measured so far

From a live check on November 30, 2026. Opus was requested, and the task was the failing test in `bugfix/`:

| Router | Sent the session to | Test | Cost | Same session on Opus |
| --- | --- | --- | --- | --- |
| Jev | Sonnet | Passed | $0.044 | $0.088 |
| Our router | Sonnet | Passed | $0.022 | $0.044 |

The second run cost less because the prompt cache was warm. One task proves the path works end to end, not that routing saves money in general. That's the eval's job.

## Still to do

- Record the fallback video, 3–5 minutes.
- Fill in part 2 with the eval's numbers once `eval/report.json` exists.
- Rehearse against the clock.
