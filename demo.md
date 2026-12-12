# Demo Day: the 7-minute plan

About 6:35 of talk, which leaves 25 seconds of buffer. Copy commands from this file, not from a chat window.

## Timing

| Clock | Screen | Length |
|---|---|---|
| 0:00 | Slide 1: Title | 0:20 |
| 0:20 | Slide 2: Before | 0:50 |
| 1:10 | Slide 3: Solution | 0:45 |
| 1:55 | Slide 4: How it works | 0:40 |
| 2:35 | Slide 5: Architecture | 0:30 |
| 3:05 | **Slide 6, then the demo** | **2:15** |
| 5:20 | Slide 7: Eval | 0:45 |
| 6:05 | Slide 8: Future | 0:30 |
| 6:35 | Slide 9: Close (buffer after) | 0:25 |

## Talk track

**1 · Title (0:20).** "We're Elastic Machines: cost-efficiency focused routing for agents and model usage. Every coding session starts on a cheaper model and moves up only if its tests fail."

**2 · Before (0:50).** "Meet the Head of Developer Productivity at a 300-engineer company. 180 engineers run coding agents. That's about **$36,000 a month**, almost all on the top model. Engineers pick the biggest model because a failed task costs more than the tokens. Finance wants the bill down. But the bill only shows spend. It can't say whether a cheaper model would have done the job. So they're stuck: switch the default and risk failures, or keep paying."

**3 · Solution (0:45).** "Our fix is one URL change. Claude Code points at our gateway. Every session starts below the model the engineer picked, and moves up only when its tests fail. It never goes above what they asked for. Before anyone switches, we replay their past tasks, so the buyer sees the trade-off first. After rollout, it keeps checking."

**4 · How it works (0:40).** "Here's the main lesson. Don't guess which tasks are easy: check. First we trained a router to guess from the prompt. It was a coin flip, AUC 0.51, and it saved only 4%. Checking the tests instead finished **48 of 52 tasks for 29% less**."

**5 · Architecture (0:30).** Point along the arrows: "The agent talks to our gateway instead of the provider. The gateway picks the model, relays the call, and logs cost and test results for every session. That log feeds two things: the replay eval and the buyer's dashboard."

**6 · Demo (2:15).**

- **On slide 6** (10 s): "Same buyer, after. Let me show you."
- **Terminal** (switch to it and press Enter, about 40 s): "Here's a team's day through the gateway. Every session starts on Sonnet… tests pass, done at Sonnet's price. Session 3: the tests fail, so it moves up to Opus, and now they pass. Six sessions, all passing, 29% cheaper."
- **Dashboard, With vs without** (click **▶ Run**, about 20 s, then 15 s of talking): "Now all 52 tasks from our eval, run both ways at once. Top row: always Opus. Bottom row: Elastic Machines. The red flashes are tasks that failed on Sonnet and moved up. Watch the spend bars." When it ends: "One more task finished, for 29% less per finished task."
- **Before rollout tab** (20 s): "This is what the buyer sees before switching: every strategy on the same tasks. Always Sonnet is cheap but loses six tasks. Both guessing routers stay on Opus. Elastic Machines is the only row that's cheaper *and* finishes more."
- **After rollout tab** (20 s): "And after rollout, spend per team, at their scale. **$36,000 a month becomes about $25,900. That's $121,000 a year.**"
- Go back to the deck and press → to reach slide 7.

**7 · Eval (0:45).** "Here's the full evaluation: 52 held-out SWE-bench tasks, run with Claude Code on each model, graded by the benchmark's hidden tests.

- Always Opus finishes 47.
- Always Sonnet is 45% cheaper but finishes 6 fewer.
- Jev and our router guess from the prompt, stay on Opus, and save 3–4%.
- Elastic Machines finishes the most, 48, for 29% less.

One caveat: retries used the benchmark's tests, so it's a best case. The whole eval cost $17.29."

**8 · Future (0:30).** "This works anywhere there's a check: SQL against known results, document extraction against a schema, support tickets closed without a re-ask. The ideal future: nobody picks a model. Every request starts on the cheapest one that can pass its check, and the bill proves it."

**9 · Close (0:25).** "Three choices made this work: checking tests instead of guessing, tests instead of an AI judge, and one model per session to keep the cache warm. Measuring changed our plan. Guessing saved 4%. Checking saves 29%. Thank you, we're happy to take questions."

## Stage setup

1. **Docker:** open Docker Desktop and wait until it's running.
2. **Terminal A** (off screen), from the repo root. The second line prints `52 tasks, 63 requests: $4.86 spent, $6.75 on always-Opus`. Wait for `Application startup complete`.

   ```sh
   docker compose down -v && docker compose build
   docker compose run --rm gateway python seed_eval.py
   docker compose up
   ```

3. **Chrome, full screen** (Ctrl + Cmd + F, zoom at 100%, Cmd 0):
   - Tab 1 is `deliverables/deck.html` on slide 1.
   - Tab 2 is http://localhost:5173 on "With vs without". Don't press Run before the talk.
4. **Terminal B** (on screen), from the repo root, with the font at 18 pt or larger:
   - Rehearse once with `python3 deliverables/demo_sim.py 3`, then `clear`.
   - Type `python3 deliverables/demo_sim.py` and don't press Enter. On stage you only press Enter.
5. **Switching windows:**
   - Cmd + Tab switches between Chrome and Terminal.
   - Cmd + 1 / Cmd + 2 switches between the deck and the dashboard.
6. **Rehearse twice with a timer.** The demo is where time slips.

## If something goes wrong

- **Running long at 5:20:** skip the Before rollout tab. Slide 7 makes the same point.
- **The dashboard fails:** stay on slide 6. Its screenshot is the finished replay, so talk over it.
- **The dashboard can't reach the gateway:** in Terminal A, Ctrl+C, then `docker compose up`.
- **`The database already has requests`:** run the first line of step 2, then the rest.
- **Nothing works:** play `deliverables/demo-video.mp4`.

## Likely questions

| Question | Answer |
|---|---|
| Is the demo live? | No model is called on stage, so nothing can break. Every tile is a real eval run. The gateway itself works with real Claude Code sessions: the repo has the steps and our recorded video. |
| Isn't 29% inflated by the hidden tests? | Yes, it's a best case. In production the agent's own tests decide. Measuring on each team's own repos is the next step. |
| What if a repo has no tests? | Then there's nothing to check, so the session stays on the model the engineer asked for. Re-asks and the sampled judge are the backup signals. |
| Doesn't moving up add time? | Only on the 21% that move up. Sonnet is also faster: in the eval its median task took 19 s against Opus's 35 s. |
| Why not just use Sonnet? | It's 45% cheaper but finished 6 fewer tasks, and a failed task costs an engineer's time. |
| How do you make money? | 20% of verified net savings. About 410 US companies clear break-even. |
| Why only Claude? | Claude Code needs Claude's API for tool use. Adding a provider means replaying its models first. |

If all three of you present, a natural split is: slides 1–4, then slide 5 and the demo, then slides 7–9 and Q&A.
