#!/bin/sh
# Qayt container: the only process that opens DuckDB (single writer). First start on an empty volume generates
# the simulator data; once the SMS and call services answer, it runs the win-back funnel once (dry-run).
#   qayt-entrypoint.sh             start (default)
#   qayt-entrypoint.sh run-funnel  run the funnel again inside the running server (dry-run)
set -e
cd /app/qayt
BIN=/app/qayt/.venv/bin/qayt

run_funnel() {
  echo "[qayt] running the win-back funnel (dry-run, ~20 s)"
  if curl -fsS -X POST -H "content-type: application/json" -H "x-owner-token: ${QAYT_OWNER_TOKEN:-}" \
       -d '{}' --max-time 900 http://127.0.0.1:8700/api/winback/run > /dev/null; then
    echo "[qayt] funnel done"
  else
    echo "[qayt] funnel run failed; see: docker compose logs qayt"
    return 1
  fi
}

if [ "$1" = "run-funnel" ]; then
  run_funnel
  exit $?
fi

if [ ! -f "${QAYT_VAR_DIR:-/data/qayt}/qayt.duckdb" ]; then
  echo "[qayt] first start: generating simulator data (12 months, 18,000 guests, ~30 s)"
  "$BIN" simulate > /dev/null
fi

"$BIN" serve --port 8700 &
PID=$!
trap 'kill -TERM "$PID" 2>/dev/null; wait "$PID"' TERM INT

(
  for _ in $(seq 1 150); do
    if curl -fsS http://127.0.0.1:8700/api/health > /dev/null 2>&1 \
       && curl -fsS http://127.0.0.1:8701/health > /dev/null 2>&1 \
       && curl -fsS http://127.0.0.1:8702/health > /dev/null 2>&1; then
      break
    fi
    sleep 2
  done
  if ! curl -fsS http://127.0.0.1:8700/api/winback/report | grep -q '"run_id": *"'; then
    run_funnel || true
  fi
) &

wait "$PID"
