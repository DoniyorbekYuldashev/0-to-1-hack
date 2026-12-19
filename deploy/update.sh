#!/bin/sh
# Update to the latest code on GitHub. Keeps the running image as refill-demo:prev for ./rollback.sh.
# Run on the server from the deploy folder:  ./update.sh
set -e
cd "$(dirname "$0")"
if docker image inspect refill-demo:latest > /dev/null 2>&1; then
  docker tag refill-demo:latest refill-demo:prev
  git rev-parse HEAD > .prev-commit
  echo "saved current image as refill-demo:prev (commit $(cat .prev-commit | cut -c1-8))"
fi
git pull --ff-only
docker compose build
docker compose up -d
docker image prune -f > /dev/null
echo "updated to commit $(git rev-parse --short HEAD)"
docker compose ps
