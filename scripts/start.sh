#!/bin/sh
set -eu
umask 077
python manage.py init-db
# A single threaded worker shares the in-process login rate limiter.
# Do not increase workers without moving rate-limit storage to Redis.
exec gunicorn --bind 0.0.0.0:8080 --workers 1 --threads 4 --timeout 120 \
    --worker-tmp-dir /tmp --error-logfile - wsgi:application
