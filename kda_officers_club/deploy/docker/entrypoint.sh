#!/bin/sh
# Waits for PostgreSQL, applies migrations and collects static files, then
# runs the given command (gunicorn by default).
set -e
if [ "${SKIP_MIGRATE:-0}" != "1" ]; then
  i=0
  until python -c "import os,psycopg2;psycopg2.connect(dbname=os.environ['POSTGRES_DB'],user=os.environ['POSTGRES_USER'],password=os.environ['POSTGRES_PASSWORD'],host=os.environ.get('POSTGRES_HOST','db'),port=os.environ.get('POSTGRES_PORT','5432')).close()" 2>/dev/null; do
    i=$((i+1)); [ $i -gt 60 ] && echo "Database not reachable" && exit 1
    echo "Waiting for database..."; sleep 2
  done
  python manage.py migrate --noinput
  python manage.py setup_system
  python manage.py collectstatic --noinput -v0
fi
exec "$@"
