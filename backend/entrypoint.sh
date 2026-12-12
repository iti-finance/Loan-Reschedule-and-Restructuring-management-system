#!/bin/sh
set -e
echo "Running database migrations..."
alembic upgrade head
if [ "${SEED_ON_START:-false}" = "true" ]; then
  echo "Seeding reference/sample data..."
  python -m scripts.seed ${SEED_ARGS:-}
fi
exec gunicorn app.main:app \
  --worker-class uvicorn.workers.UvicornWorker \
  --workers "${WEB_CONCURRENCY:-4}" \
  --bind 0.0.0.0:8000 \
  --timeout 120 \
  --access-logfile -
