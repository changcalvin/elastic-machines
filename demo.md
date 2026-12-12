# Demo Day: commands

Copy the commands from this file, not from a chat window. Nothing on stage calls a model: no key, no credit and no internet needed.

## Before the talk

1. Open Docker Desktop and wait until it's running.

2. **Terminal A** (keep it off screen), from the repo root. This loads the eval's 52 tasks into the "After rollout" and "Quality" tabs (it prints `52 tasks, 63 requests: $4.86 spent, $6.75 on always-Opus`), then starts the gateway and dashboard:

   ```sh
   docker compose down -v && docker compose build
   docker compose run --rm gateway python seed_eval.py
   docker compose up
   ```

   Wait for `Application startup complete`.

3. **Browser:** open http://localhost:5173 and make the window full screen (Ctrl + Cmd + F). The page sizes itself to fill the window, so leave the zoom at 100% (Cmd 0). Open `deliverables/deck.html` in a second tab.

4. **Terminal B** (the one on screen), from the repo root. Set the font to 18 pt or larger, rehearse once at triple speed, then `clear`:

   ```sh
   python3 deliverables/demo_sim.py 3
   ```

## On stage

1. **Deck:** slides 1–5.

2. **Terminal B:** six sessions from a team, about 50 seconds.

   ```sh
   python3 deliverables/demo_sim.py
   ```

   Say: every session starts on Sonnet. Watch session 3: its tests fail, it moves up to Opus, and then they pass. It ends with 29% less than always Opus.

3. **Dashboard:** the "With vs without" tab (the page opens on it). Click **▶ Run** (about 20 seconds).

   Say: now all 52 tasks from our eval, run both ways at once. Each tile is a task. The red flashes are tasks that failed their tests on Sonnet and moved up. It ends with 48 vs 47 finished, $4.86 vs $6.75: 29% less per finished task.

4. **Dashboard (if there's time):** click the **Before rollout** tab for the comparison table. A played replay stays finished if you switch back. Say: the router we trained guessed from the prompt and saved 4%. Checking the tests saved 29%.

5. **Deck:** slides 7–9.

## If someone asks "is this live?"

The terminal sessions and the replay are simulated displays, so nothing can fail on stage. The tiles are our eval's real per-task results. The video on slide 6 shows a real Claude Code session through the gateway.

The "After rollout" and "Quality" tabs show the same 52 eval tasks, logged the way the gateway logs a session: each task's real cost and test result, with its repo as the team. Like the 29%, moving up used the benchmark's tests, so it's a best case.

## Reset

Nothing to reset. **↻ Run again** restarts the replay, and the terminal script can run again.

## If something goes wrong

- **The dashboard can't reach the gateway:** in Terminal A, Ctrl+C, then `docker compose up`.
- **"After rollout" says nothing has gone through the gateway:** redo step 2 of "Before the talk".
- **`The database already has requests`:** step 2's first line clears it. Run that line, then the rest.
- **Nothing works:** play `deliverables/demo-video.mp4`.
