# Demo

The basics for the Demo Day demo and the 3–5 minute fallback video. Neither the video nor a rehearsed script exists yet.

## The deck

12 slides, with speaker notes: [Elastic Machines: Demo Day deck](https://claude.ai/artifact/JkuQ9MkmtEqer6Ujyjjvfc). It covers the problem, customer and market, what we built, a diagram of how it works, the demo, the evidence, the eval, what measurement changed, the business, and where it goes.

The link is private until it's shared from the deck's Share menu. To submit a file, download it as PPTX or PDF from that page and commit it here as `demo/deck.pdf`. The eval slide has bracketed placeholders, `[__ of 25]` and `[$__]`, to fill from `eval/report.json`.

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

Haiku 5.5 also fixed the same test with Claude Code's tools, at medium and at high effort, for about $0.003 a session. The second router run cost less because the prompt cache was warm. One task proves the path works end to end, not that routing saves money in general. That's the eval's job.

## Still to do

- Record the fallback video, 3–5 minutes.
- Fill in the deck's eval slide, then export the deck to `demo/deck.pdf`.
- Fill in part 2 with the eval's numbers once `eval/report.json` exists.
- Rehearse against the clock.
