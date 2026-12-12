# Demo Day: commands

Copy the commands from this file, not from a chat window.

## Before the talk

1. Open Docker Desktop and wait until it's running.

2. **Terminal A** (the gateway; keep it off screen), from the repo root:

   ```sh
   docker compose down -v && docker compose up --build
   ```

   Wait for `Application startup complete`.

3. **Browser:** open http://localhost:5173 and zoom to 125% (Cmd + twice). Open `deliverables/deck.html` in a second tab.

4. **Terminal B** (the one on screen), from the repo root:

   ```sh
   export GATEWAY_KEY=$(grep '^GATEWAY_KEYS=' backend/.env | cut -d= -f2 | cut -d: -f1)
   unset ANTHROPIC_API_KEY
   rm -rf /tmp/bugfix && cp -r deliverables/bugfix /tmp/bugfix && cd /tmp/bugfix
   echo "key length: ${#GATEWAY_KEY} (should be 11)"
   ```

   Check that it prints 11, then type `clear`. Set the font to 18 pt or larger.

5. **Dry run** (about $0.13): do steps 2–4 of "On stage" once, then do "Reset".

## On stage

1. **Dashboard:** the replay table.

2. **Terminal B:** show the failing test.

   ```sh
   pytest -q
   ```

   Expect `1 failed, 2 passed`.

3. **Terminal B:** run Claude Code through the gateway, asking for Opus.

   ```sh
   ANTHROPIC_BASE_URL=http://localhost:8000 ANTHROPIC_AUTH_TOKEN=$GATEWAY_KEY \
     claude -p "The test in test_calc.py fails. Fix calc.py so it passes, then run the tests with pytest -q." \
     --model claude-opus-5-5 --permission-mode acceptEdits --allowedTools Read Edit "Bash(pytest:*)" 2>/dev/null
   ```

4. **Terminal B:** show the fix.

   ```sh
   pytest -q
   ```

   Expect `3 passed`.

5. **Dashboard:** refresh (Cmd+R). Show the spend tiles, then scroll to "Is quality holding?"

## Reset

**Terminal A:** Ctrl+C, then:

```sh
docker compose down -v && docker compose up --build
```

**Terminal B:** `cd` back to the repo root and run step 4 of "Before the talk" again.

## If something goes wrong

- **`401 invalid gateway key`:** the key isn't loaded in Terminal B. Redo step 4 of "Before the talk" from the repo root.
- **`Credit balance is too low`:** add credit to the key's account at https://console.anthropic.com.
- **`The current directory no longer exists`:** run `cd /tmp/bugfix`.
- **The test already passes before the fix:** redo step 4 of "Before the talk".
- **The session went to Sonnet:** from the repo root, `grep -E '^(ROUTER|CONFIDENCE)=' backend/.env` must show `ROUTER=own` and `CONFIDENCE=0.94`. Fix it, then do "Reset".
- **Nothing works:** play `deliverables/demo-video.mp4`.
