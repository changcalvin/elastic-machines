# Fallback video script

This is the 3–5 minute screencast the course asks for, to play if the live demo fails. It matches the live demo: the same router setting, the same task and the same dashboard. At a normal pace it runs about 4½ minutes.

## Router setting: our router at confidence 0.94

- **It's the setting the eval committed to.** It was chosen on the training tasks before any test run, and every number in the deck and on the dashboard is for 0.94.
- **0.9 looks better on stage, but the eval rejects it.** At 0.9 the demo session goes to Sonnet. On the 52 held-out tasks, though, 0.9 sends 50 to Sonnet and finishes 41, six fewer than Opus. That makes it always-Sonnet in practice. (This was scored from the same `eval/results.csv` and `eval/router_scores.json`; it isn't in `report.md`.)
- **Our router over Jev:** it's the pick of the rule committed before scoring. It also runs locally with no second API key, so there's one less thing to fail.

The trade-off is that the live session shows no saving. The script makes that the point.

## Before recording

1. **Settings.** `backend/.env` needs `ROUTER=own` and `CONFIDENCE=0.94`. Never open that file on screen: it holds the API key.
2. **Router file.** `backend/router.joblib` must exist. On a fresh clone, train it with `cd backend && .venv/bin/python train_router.py ../eval/labels.csv swebench_labels.csv --out router.joblib`. This rebuilds the eval's router exactly, and the demo prompt scores 0.935.
3. **Clean start.** Run `docker compose down -v && docker compose up --build`. The `-v` deletes the gateway's history, so the dashboard shows only this session.
4. **Terminal prep, off camera,** in the terminal you'll record from the repo root:
   - `export GATEWAY_KEY=<the part before the colon in GATEWAY_KEYS>`
   - `rm -rf /tmp/bugfix && cp -r deliverables/bugfix /tmp/bugfix`
5. **Screen.**
   - Turn on Do Not Disturb.
   - Set the terminal font to 18 pt or larger.
   - Open http://localhost:5173 at 125% zoom.
   - Open the deck in presentation mode on the problem slide.
6. **Dry run first.** It costs about $0.13. Then repeat steps 3 and 4 and record.

## Script

### 1. Before: the user story · 0:00–0:20 · Deck, slide 2

> Meet the Head of Developer Productivity at a 300-engineer company. Their engineers spend about thirty-six thousand dollars a month on coding agents, mostly on the top model, because a failed task costs more than the tokens. Finance wants the bill down, but the bill can't say whether a smaller model would have done the job. So today they guess. Here's the same buyer with Elastic Machines.

### 2. What we built · 0:20–0:45 · Deck, slide 3

> Elastic Machines sends each coding session to the cheapest model that can finish it, from any provider. We built and measured it on Claude first. It has three parts. Before rollout, we replay a team's past tasks on each model and check which ones pass their tests. During rollout, one setting points Claude Code at our gateway, and a router picks the model for each session, never above the one you asked for. After rollout, a dashboard tracks whether quality holds.

### 3. After, step 1: the replay · 0:45–2:00 · Dashboard, top table

Keep the whole table in view, and point at each row as you name it.

> This is the replay on 52 real GitHub issues from SWE-bench Verified, held out from everything the router trained on. Every task ran once on every model, and the project's own tests decide whether it finished.
>
> Always-Opus finished 47, at fourteen cents per finished task. Sonnet and Haiku each finished 41. Sonnet costs 45% less per finished task, and Haiku 93% less.
>
> Now the routers: Jev, a third-party router, and ours, trained on these replays. Both kept nearly every task on Opus and saved 3 to 4%.
>
> That's our main finding. The task text doesn't predict which tasks a cheaper model will fail. Our router's AUC on these tasks is 0.51, a coin flip. So to keep Opus's completion rate, a router has to stay on Opus.
>
> The last row checks the work instead of predicting it: start on Sonnet, and retry on Opus if the tests fail. It finishes 48 at 29% less. That's an upper bound, because it uses the benchmark's hidden tests.
>
> So the product is this table, run on your own code. It shows you the trade before you switch.

### 4. After, steps 2–3: a real session · 2:00–3:10 · Terminal

```sh
grep -E '^(ROUTER|CONFIDENCE)=' backend/.env
```

> Now a live session. The gateway runs our router at the setting the eval chose on the training tasks. It moves a session to Sonnet only if it's at least 94% sure Sonnet will finish.

```sh
cd /tmp/bugfix && pytest -q
```

> Here's a small project with a failing test.

```sh
ANTHROPIC_BASE_URL=http://localhost:8000 ANTHROPIC_AUTH_TOKEN=$GATEWAY_KEY \
  claude -p "The test in test_calc.py fails. Fix calc.py so it passes, then run the tests with pytest -q." \
  --model claude-opus-5-5 --permission-mode acceptEdits --allowedTools Read Edit "Bash(pytest:*)"
```

> Claude Code takes the fix through the gateway, with Opus requested.

Cut the wait while it works.

> Our router gave this prompt 0.935, just under the bar, so the session stayed on Opus.

```sh
pytest -q
```

> And the test passes. That's the finding, live: when the router isn't sure, you keep the model you asked for. A looser setting, 0.9, would have sent this session to Sonnet. On the held-out tasks, that setting sent 50 of 52 to Sonnet and finished six fewer than Opus. We run the setting we measured.

### 5. After, step 4: watch it hold · 3:10–3:50 · Dashboard, refreshed

> Back on the dashboard. The session cost [read the figure], the same as sending it to Opus as asked, because it stayed there. Spend includes routing and quality checks, so any saving shown is net of them.

Scroll to "Is quality holding?"

> After rollout, we need to know whether quality holds. Most of Claude Code's traffic is tool calls, which a text judge can't grade. So the gateway also reads each session's last test run and counts re-asks, per model. This session started on Opus, and its last test run passed. The judge panels are empty because no answer came from a cheaper model.

### 6. Vision, business and close · 3:50–4:30 · Deck, slide 3, then the last slide

> Next, we check the work instead of predicting it: start cheap and move up only when the session's tests fail, which saved up to 29% in the eval with no task lost. Then we add GPT, Gemini and open models, and run the replay on each customer's own code.
>
> We charge 20% of verified net savings, so we only get paid when a team accepts a saving the replay showed them. About 410 US companies are big enough to clear our break-even.
>
> Our honest takeaway: on coding tasks, a router alone saves little. The value is the replay on your own code. It tells you whether Haiku's 93% saving is worth six fewer finished tasks out of 52, before you switch.

Next slide.

> The code, the eval and the docs are in the repo, and it all runs with one Docker command. Thanks for watching.

## If a take goes wrong

- **The session went to Sonnet.** The running gateway doesn't have `CONFIDENCE=0.94`. Edit `backend/.env`, then restart with `docker compose up --build`.
- **The dashboard still says nothing has gone through the gateway.** Claude Code isn't pointed at it. Check `ANTHROPIC_BASE_URL` and the gateway key.
- **The test already passes before the fix.** `/tmp/bugfix` is left over from an earlier take. Copy it again (step 4).
