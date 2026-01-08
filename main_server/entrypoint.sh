#!/usr/bin/env sh
set -e

echo "==> Building knowledge base..."
python -m app.scripts.kb_build_service_hybrid
# or: python /app/app/scripts/build_kb.py

echo "==> Starting server..."
exec "$@"