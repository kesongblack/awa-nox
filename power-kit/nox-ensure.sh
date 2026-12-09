#!/usr/bin/env bash
# Nox power-cut kit, step 3: start Nox if it is down, then send a heartbeat.
# Called by the "Nox keep-alive" task every 10 minutes. Safe to run any number of times.
# Fill in the three settings below once (the real start command lives in your deploy script, which is not in the repo).
NOX_URL="${NOX_URL:-http://127.0.0.1:8780/}"          # Nox answers here inside WSL (confirmed 2026-12-09: / returns 200)
NOX_START="${NOX_START:-systemctl --user start awa.service}"      # Nox runs as the systemd user service awa.service
HEARTBEAT_URL="${HEARTBEAT_URL:-}"                     # e.g. a healthchecks.io ping URL; empty = no heartbeat
LOG="${HOME}/.nox-ensure.log"

up() { curl -fsS -m 5 -o /dev/null "$NOX_URL"; }

if ! up; then
  echo "$(date -Is) Nox down, starting" >> "$LOG"
  nohup bash -lc "$NOX_START" >> "$LOG" 2>&1 &
  for _ in $(seq 1 24); do sleep 5; up && break; done
fi

if up; then
  # The ping carries no data: only "still alive". If pings stop, the service alerts your phone.
  [ -n "$HEARTBEAT_URL" ] && curl -fsS -m 10 -o /dev/null "$HEARTBEAT_URL"
else
  echo "$(date -Is) Nox did not come up" >> "$LOG"
  [ -n "$HEARTBEAT_URL" ] && curl -fsS -m 10 -o /dev/null "${HEARTBEAT_URL%/}/fail"
fi
[ -f "$LOG" ] && tail -n 200 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"
up   # exit status = whether Nox is answering (the log may not exist yet, so the trimming must not decide it)
