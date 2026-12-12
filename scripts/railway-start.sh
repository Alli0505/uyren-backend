#!/bin/sh
# Railway runs the API and the grading worker in one service: they share the recordings volume
# (/data/audio), which two Railway services cannot (docs/deploy.md, "Railway"). Migrations run first;
# if either process stops, the container exits and Railway restarts it.
set -eu

alembic upgrade head

arq app.worker.WorkerSettings &
worker=$!

# Same flags as the Dockerfile's CMD; Railway gives the port in $PORT.
uvicorn app.main:app_from_env --factory --host 0.0.0.0 --port "${PORT:-8100}" \
  --ws-max-size 65536 --timeout-keep-alive 5 --limit-concurrency 2000 &
api=$!

trap 'kill "$worker" "$api" 2>/dev/null' TERM INT

# Whichever stops first takes the other down with it.
while kill -0 "$worker" 2>/dev/null && kill -0 "$api" 2>/dev/null; do
  sleep 5
done
kill "$worker" "$api" 2>/dev/null || true
wait
exit 1
