#!/bin/sh
# Refill manager app (https://<domain>/app/): the agent, the seven scenarios and campaigns on the SIMULATED network
# (invented restaurants and guests). First start on an empty volume builds the network: 420k orders, ~3-5 min,
# ~2 GB RAM at the peak. Later starts reuse it. The Telegram bot runs here when TELEGRAM_BOT_TOKEN is set.
#   app-entrypoint.sh           start (default)
#   app-entrypoint.sh rebuild   build the simulated network again (the server must be stopped)
set -e
cd /app/refill
BIN=/app/refill/.venv/bin/refill
DB="${REFILL_VAR_DIR:-/data/app}/refill_delever.duckdb"

if [ "$1" = "rebuild" ]; then
  rm -f "$DB" "${REFILL_VAR_DIR:-/data/app}/delever_scenarios_summary.json"
fi

if [ ! -f "$DB" ]; then
  echo "[app] first start: building the simulated network (420k orders, ~3-5 min)"
  "$BIN" delever-sync --fixture network > /dev/null
  echo "[app] network ready"
fi

[ "$1" = "rebuild" ] && exit 0
exec "$BIN" serve --host 0.0.0.0 --port 8720
