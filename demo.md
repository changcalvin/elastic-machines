# Demo Day: commands

Copy the commands from this file, not from a chat window. Nothing on stage calls a model: no key, no credit and no internet needed.

## Before the talk

1. Open Docker Desktop and wait until it's running.

2. **Terminal A** (keep it off screen), from the repo root. This loads the simulated teams for the lower dashboard sections, then starts the gateway and dashboard:

   ```sh
   docker compose down -v
   docker compose run --rm -e DB_PATH=/data/sim.db -e ROUTER=jev gateway python simulate_drift.py
   DB_PATH=/data/sim.db docker compose up --build
   ```

   Wait for `Application startup complete`.

3. **Browser:** open http://localhost:5173 and zoom to 125% (Cmd + twice). Open `deliverables/deck.html` in a second tab.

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

3. **Dashboard:** the "With vs without" tab (the page opens on it). Click **▶ Play** (about 20 seconds).

   Say: now all 52 tasks from our eval, run both ways at once. Each tile is a task. The red flashes are tasks that failed their tests on Sonnet and moved up. It ends with 48 vs 47 finished, $4.86 vs $6.75: 29% less per finished task.

4. **Dashboard (if there's time):** click the **Before rollout** tab for the comparison table. A played replay stays finished if you switch back. Say: the router we trained guessed from the prompt and saved 4%. Checking the tests saved 29%.

5. **Deck:** slides 7–9.

## If someone asks "is this live?"

The terminal sessions and the replay are simulated displays, so nothing can fail on stage. The tiles are our eval's real per-task results. The video on slide 6 shows a real Claude Code session through the gateway.

Don't open the "After rollout" tab on stage: those teams come from a separate drift simulator (they're labelled "simulated") and its 49% saving isn't the eval's.

## Reset

Nothing to reset. **↻ Play again** restarts the replay, and the terminal script can run again.

## If something goes wrong

- **The dashboard can't reach the gateway:** in Terminal A, Ctrl+C, then `DB_PATH=/data/sim.db docker compose up`.
- **The "After rollout" tab says nothing has gone through the gateway:** the gateway started without the simulated data. Redo step 2 of "Before the talk".
- **`sim.db already exists`:** run `docker compose down -v` first. Step 2 already starts with it.
- **Nothing works:** play `deliverables/demo-video.mp4`.
