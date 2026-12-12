# Fallback video script

The 3–5 minute demo video, to play if the live demo fails. It shows only the product: the dashboard and one Claude Code session. With the on-screen actions it runs about 3 minutes, the course's minimum, so don't rush it.

## Before recording

1. **Settings.** `backend/.env` needs `ROUTER=own` and `CONFIDENCE=0.94`, and its API key needs credit. Never open that file on screen.
2. **Router file.** `backend/router.joblib` must exist. On a fresh clone, run `cd backend && .venv/bin/python train_router.py ../eval/labels.csv swebench_labels.csv --out router.joblib`.
3. **pytest** must be on your PATH: `brew install pytest`.
4. **Clean start.** In a terminal you won't record, run `docker compose down -v && docker compose up --build`.
5. **Terminal prep, off camera,** in the terminal you'll record, from the repo root:
   ```sh
   export GATEWAY_KEY=$(grep '^GATEWAY_KEYS=' backend/.env | cut -d= -f2 | cut -d: -f1)
   unset ANTHROPIC_API_KEY
   rm -rf /tmp/bugfix && cp -r deliverables/bugfix /tmp/bugfix && cd /tmp/bugfix
   clear
   ```
6. **Screen.** Do Not Disturb on, terminal font 18 pt or larger, http://localhost:5173 at 125% zoom.
7. **Dry run first** (about $0.13), then repeat steps 4 and 5 and record.

## Script

### 1. The problem · 0:00–0:20 · Terminal

```sh
pytest -q
```

> Teams hand coding tasks like this failing test to Claude Code, usually on Opus, the most expensive model, because nobody knows which tasks a cheaper model could finish. Elastic Machines answers that in three steps.

### 2. Before rollout: the replay · 0:20–1:20 · Dashboard, top table

> First, before rollout, we replay real tasks on every model. Here that's 52 GitHub issues from SWE-bench Verified, each graded by its own tests.
>
> Opus finished 47. Sonnet and Haiku finished 41 each, at 45% and 93% less per finished task. Routers that guess from the prompt, a third-party one and ours, saved only 3 to 4%, because the prompt doesn't predict which tasks fail. Checking the work does better: start on Sonnet, retry on Opus when the tests fail, and you finish 48 at 29% less. That's a best case, because it peeks at the benchmark's hidden tests. Making it work with your own tests is what we build next, on the same gateway.
>
> Run on your own code, this table shows you the trade before you switch.

### 3. During rollout: a real session · 1:20–2:20 · Terminal

```sh
ANTHROPIC_BASE_URL=http://localhost:8000 ANTHROPIC_AUTH_TOKEN=$GATEWAY_KEY \
  claude -p "The test in test_calc.py fails. Fix calc.py so it passes, then run the tests with pytest -q." \
  --model claude-opus-5-5 --permission-mode acceptEdits --allowedTools Read Edit "Bash(pytest:*)"
```

> Second, during rollout, one setting points Claude Code at our gateway, and a router picks the model for each session. Here we ask for Opus.

Cut the wait.

> The router wasn't confident a cheaper model would finish this one, so it kept Opus.

```sh
pytest -q
```

> And the test passes.

### 4. After rollout: watch it hold · 2:20–2:50 · Dashboard, refreshed

Scroll from the spend tiles down to "Is quality holding?"

> Third, after rollout, the dashboard tracks spend against what you asked for, and whether quality holds: each session's last test run and re-asks, per model. This session stayed on Opus, and its tests passed.

### 5. Close · 2:50–3:05 · Dashboard

> Elastic Machines: see the trade on your own code, then route with proof. The code and the eval are in the repo, and it runs with one Docker command. Thanks for watching.

## If a take goes wrong

- **"Credit balance is too low."** The API key in `backend/.env` is out of credit. Add credit in the Anthropic Console.
- **401 invalid gateway key.** Redo step 5 in the terminal you're recording.
- **The session went to Sonnet.** The gateway isn't running with `CONFIDENCE=0.94`. Fix `backend/.env`, then redo step 4.
- **The test already passes before the fix.** Redo step 5.
