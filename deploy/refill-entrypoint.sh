#!/bin/sh
# Refill container: the only process that opens DuckDB (single writer). First start on an empty volume generates
# the simulator data; once the SMS service answers, it runs one quiet-hours campaign and the win-back campaign
# (both dry-run) so the walkthrough has offers and results to show.
#   refill-entrypoint.sh             start (default)
#   refill-entrypoint.sh run-funnel  run both campaigns again inside the running server (dry-run)
set -e
cd /app/refill
BIN=/app/refill/.venv/bin/refill

post() {
  curl -fsS -X POST -H "content-type: application/json" -H "x-owner-token: ${REFILL_OWNER_TOKEN:-}" \
       -d "$2" --max-time 900 "http://127.0.0.1:8700$1" > /dev/null
}

run_funnel() {
  echo "[refill] running quiet hours (tomorrow) and win-back (dry-run, ~40 s)"
  if post /api/quiet/run '{"params": {"day": "tomorrow"}}' && post /api/winback/run '{}'; then
    echo "[refill] campaigns done"
  else
    echo "[refill] campaign run failed; see: docker compose logs refill"
    return 1
  fi
}

if [ "$1" = "run-funnel" ]; then
  run_funnel
  exit $?
fi

if [ ! -f "${REFILL_VAR_DIR:-/data/refill}/refill.duckdb" ]; then
  echo "[refill] first start: generating simulator data (12 months, 18,000 guests, ~30 s)"
  "$BIN" simulate > /dev/null
fi

"$BIN" serve --port 8700 &
PID=$!
trap 'kill -TERM "$PID" 2>/dev/null; wait "$PID"' TERM INT

(
  for _ in $(seq 1 150); do
    if curl -fsS http://127.0.0.1:8700/api/health > /dev/null 2>&1 \
       && curl -fsS http://127.0.0.1:8701/health > /dev/null 2>&1; then
      break
    fi
    sleep 2
  done
  if ! curl -fsS http://127.0.0.1:8700/api/quiet | grep -q '"results": *{'; then
    run_funnel || true
  fi
) &

wait "$PID"
