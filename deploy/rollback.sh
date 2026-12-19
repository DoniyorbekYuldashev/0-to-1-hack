#!/bin/sh
# Go back to the image that ran before the last ./update.sh. Data volumes are not touched.
# Run on the server from the deploy folder:  ./rollback.sh
set -e
cd "$(dirname "$0")"
if ! docker image inspect refill-demo:prev > /dev/null 2>&1; then
  echo "no previous image (refill-demo:prev): nothing to roll back to"
  exit 1
fi
docker tag refill-demo:prev refill-demo:latest
docker compose up -d --no-build --force-recreate refill sms call site
if [ -f .prev-commit ]; then
  echo "running the image of commit $(cut -c1-8 .prev-commit)."
  echo "the code folder is still at $(git rev-parse --short HEAD); to match it: git checkout $(cat .prev-commit)"
fi
docker compose ps
