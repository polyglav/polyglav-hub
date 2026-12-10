#!/bin/sh
set -eu

polyglav-hub db upgrade

exec gunicorn \
    --bind 0.0.0.0:8080 \
    --workers 1 \
    --threads 8 \
    --access-logfile - \
    --error-logfile - \
    polyglav_hub.wsgi:app
