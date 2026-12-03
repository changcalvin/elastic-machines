#!/bin/bash
# Run alongside run.py. Under x86 emulation on Apple Silicon, Claude Code sometimes freezes: the process is
# alive, has no child process, and writes nothing to its transcript, sometimes for half an hour. This stops a
# run in that state after 12 minutes, before run.py records it, so a freeze is never scored as the model
# failing. The pair has no row, so running it again later just works. Each stop goes in stalls.log.
# An agent that is working (say, waiting on a slow test suite) has a child process and is left alone, and so
# is any run under 12 minutes old (before 2026-12-03 12:05 a run could be stopped before its first transcript
# write; such a stop just meant running it again).
LOG="$(cd "$(dirname "$0")" && pwd)/stalls.log"
while true; do
  for cid in $(docker ps --format '{{.ID}} {{.Names}}' | grep -v ' sweb\.eval\.' | cut -d' ' -f1); do  # skip grading containers
    state=$(docker exec "$cid" bash -c 'p=$(pgrep -f "^/run/rosetta/rosetta /opt/claude/claude|^/opt/claude/claude" | head -1); [ -z "$p" ] && { echo done; exit; }; [ "$(ps -o etimes= -p $p | tr -d " ")" -lt 720 ] && { echo young; exit; }; kids=$(pgrep -P $p | wc -l); fresh=$(find /home/agent/.claude/projects -name "*.jsonl" -mmin -12 2>/dev/null | wc -l); echo "$kids $fresh"' 2>/dev/null)
    if [ "$state" = "0 0" ]; then
      exec_pid=$(pgrep -f "docker exec -u agent .*$cid" | head -1)
      [ -z "$exec_pid" ] && continue
      run_pid=$(ps -o ppid= -p "$exec_pid" | tr -d ' ')
      what=$(ps -o args= -p "$run_pid" | grep -o 'run.py .*')
      kill "$run_pid" "$exec_pid" 2>/dev/null; docker rm -f "$cid" >/dev/null 2>&1
      echo "$(date '+%F %T') stalled, stopped before recording: $what" >> "$LOG"
    fi
  done
  sleep 60
done
