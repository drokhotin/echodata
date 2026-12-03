#!/bin/sh
set -eu
umask 077
state=$(python manage.py database-state)
if [ "$state" != ready ]; then
    printf 'Echodata cannot start: database schema is %s. Check the configured database.\n' "$state" >&2
    exit 1
fi
# A single threaded worker shares the in-process login rate limiter.
# Do not increase workers without moving rate-limit storage to Redis.
exec gunicorn --bind 0.0.0.0:8080 --workers 1 --threads 4 --timeout 120 \
    --worker-tmp-dir /tmp --error-logfile - wsgi:application
