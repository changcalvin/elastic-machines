# Fallback video script

This is the 3–5 minute demo video the course asks for, to play if the live demo fails. It replaces only the demo, not the deck, so it shows what a user sees: the dashboard and a real Claude Code session, with the same router setting and task as the live demo. At a normal pace it runs about 4 minutes.

## Router setting: our router at confidence 0.94

- **It's the setting the eval committed to.** It was chosen on the training tasks before any test run, and every number in the deck and on the dashboard is for 0.94.
- **0.9 looks better on stage, but the eval rejects it.** At 0.9 the demo session goes to Sonnet. On the 52 held-out tasks, though, 0.9 sends 50 to Sonnet and finishes 41, six fewer than Opus. That makes it always-Sonnet in practice. (This was scored from the same `eval/results.csv` and `eval/router_scores.json`; it isn't in `report.md`.)
- **Our router over Jev:** it's the pick of the rule committed before scoring. It also runs locally with no second API key, so there's one less thing to fail.

The trade-off is that the live session shows no saving. The script makes that the point.

## Before recording

1. **Settings.** `backend/.env` needs `ROUTER=own` and `CONFIDENCE=0.94`. Never open that file on screen: it holds the API key.
2. **Router file.** `backend/router.joblib` must exist. On a fresh clone, train it with `cd backend && .venv/bin/python train_router.py ../eval/labels.csv swebench_labels.csv --out router.joblib`. This rebuilds the eval's router exactly, and the demo prompt scores 0.935.
3. **pytest** must be on your PATH: `brew install pytest`.
4. **Clean start.** In a terminal you won't record, run `docker compose down -v && docker compose up --build`. The `-v` deletes the gateway's history, so the dashboard shows only this session.
5. **Terminal prep, off camera,** in the terminal you'll record, from the repo root:
   - `export GATEWAY_KEY=$(grep '^GATEWAY_KEYS=' backend/.env | cut -d= -f2 | cut -d: -f1)` loads the gateway key without printing it.
   - `rm -rf /tmp/bugfix && cp -r deliverables/bugfix /tmp/bugfix`
   - `clear`
6. **Screen.**
   - Turn on Do Not Disturb.
   - Set the terminal font to 18 pt or larger.
   - Open http://localhost:5173 at 125% zoom.
7. **Dry run first.** It costs about $0.13. Then repeat steps 4 and 5 and record.

## Script

### 1. Before: the user story · 0:00–0:35 · Terminal

```sh
pytest -q /tmp/bugfix
```

> Meet the Head of Developer Productivity at a 300-engineer company. Their engineers hand tasks like this failing test to Claude Code, mostly on the top model, because a failed task costs more than the tokens. That's about thirty-six thousand dollars a month. Finance wants the bill down, but the bill can't say whether a smaller model would have done the job. So today they guess.
>
> Elastic Machines sits between Claude Code and the model. It shows the trade before rollout, picks the model for each session during rollout, and checks that quality holds after. Here's the same buyer with it.

### 2. After, step 1: the replay · 0:35–1:50 · Dashboard, top table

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

### 3. After, steps 2–3: a real session · 1:50–3:00 · Terminal

```sh
grep -E '^(ROUTER|CONFIDENCE)=' backend/.env
```

> Now a live session. The gateway runs our router at the setting the eval chose on the training tasks. It moves a session to Sonnet only if it's at least 94% sure Sonnet will finish.

```sh
cd /tmp/bugfix
ANTHROPIC_BASE_URL=http://localhost:8000 ANTHROPIC_AUTH_TOKEN=$GATEWAY_KEY \
  claude -p "The test in test_calc.py fails. Fix calc.py so it passes, then run the tests with pytest -q." \
  --model claude-opus-5-5 --permission-mode acceptEdits --allowedTools Read Edit "Bash(pytest:*)"
```

> One setting points Claude Code at our gateway. It takes the same failing test, with Opus requested.

Cut the wait while it works.

> Our router gave this prompt 0.935, just under the bar, so the session stayed on Opus.

```sh
pytest -q
```

> And the test passes. That's the finding, live: when the router isn't sure, you keep the model you asked for. A looser setting, 0.9, would have sent this session to Sonnet. On the held-out tasks, that setting sent 50 of 52 to Sonnet and finished six fewer than Opus. We run the setting we measured.

### 4. After, step 4: watch it hold · 3:00–3:40 · Dashboard, refreshed

> Back on the dashboard. The session cost [read the figure], the same as sending it to Opus as asked, because it stayed there. Spend includes routing and quality checks, so any saving shown is net of them.

Scroll to "Is quality holding?"

> After rollout, we need to know whether quality holds. Most of Claude Code's traffic is tool calls, which a text judge can't grade. So the gateway also reads each session's last test run and counts re-asks, per model. This session started on Opus, and its last test run passed. The judge panels are empty because no answer came from a cheaper model.

### 5. Close · 3:40–4:10 · Dashboard, scrolled back to the top table

> Our honest takeaway: on coding tasks, a router alone saves little. The value is this replay on your own code. It tells you whether Haiku's 93% saving is worth six fewer finished tasks out of 52, before you switch. Next, we check the work instead of predicting it: start cheap and move up only when the session's tests fail, which saved up to 29% in the eval with no task lost.
>
> The code, the eval and the docs are in the repo, and it all runs with one Docker command. Thanks for watching.

## If a take goes wrong

- **The session went to Sonnet.** The running gateway doesn't have `CONFIDENCE=0.94`. Edit `backend/.env`, then restart with `docker compose up --build`.
- **The dashboard still says nothing has gone through the gateway.** Claude Code isn't pointed at it. Check `ANTHROPIC_BASE_URL` and the gateway key.
- **The test already passes before the fix.** `/tmp/bugfix` is left over from an earlier take. Copy it again (step 5).
