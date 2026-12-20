#!/bin/sh
# Copy all data volumes (Refill data, SMS store, site database with pilot requests, the app) to deploy/backups/.
# Run on the server from the deploy folder:  ./backup.sh
# The archives contain pilot contacts: keep them on the server, never in git.
set -e
cd "$(dirname "$0")"
mkdir -p backups
stamp=$(date +%Y%m%d-%H%M%S)
for v in refill_var sms_data site_data app_data; do
  docker volume inspect "refill_${v}" > /dev/null 2>&1 || continue
  docker run --rm -v "refill_${v}:/v:ro" -v "$(pwd)/backups:/b" alpine tar czf "/b/${v}-${stamp}.tgz" -C /v .
  echo "backups/${v}-${stamp}.tgz"
done
