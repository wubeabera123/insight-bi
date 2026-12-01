#!/bin/sh
# Production entrypoint: apply database migrations, (optionally) seed the demo, then serve.
# Hosts like Render pass the port to listen on in $PORT.
set -e
alembic upgrade head
if [ -n "$DEMO_PASSWORD" ]; then
  python -m scripts.seed_demo  # idempotent: only loads what's missing
fi
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips="*"
