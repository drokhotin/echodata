#!/bin/sh
set -eu
cd "$(dirname "$0")"
initialize_empty=false
if [ "${1:-}" = --initialize-empty-db ]; then
    initialize_empty=true
    shift
fi
if [ "$#" -ne 0 ]; then
    printf 'Usage: %s [--initialize-empty-db]\n' "$0" >&2
    exit 2
fi
command -v docker >/dev/null 2>&1 || { echo 'Install Docker Engine/Desktop with Compose first.' >&2; exit 1; }
docker compose version >/dev/null
if [ ! -f .env ]; then
    printf 'Administrator email: '; read -r admin_email
    printf 'Server LAN IPv4 to listen on [127.0.0.1]: '; read -r bind_address
    printf 'PACS hostname/IP (empty to configure later): '; read -r pacs_host
    printf 'PACS AE title [ORTHANC]: '; read -r pacs_aet
    docker run --rm -e "HOST_UID=$(id -u)" -e "HOST_GID=$(id -g)" \
        -v "$PWD:/setup" -w /setup python:3.12-slim python scripts/configure.py \
        --admin-email "$admin_email" --bind "${bind_address:-127.0.0.1}" \
        --pacs "$pacs_host" --aet "${pacs_aet:-ORTHANC}"
fi
docker compose config --quiet
docker compose build app
docker compose up -d --no-recreate --wait --wait-timeout 240 db
state=$(docker compose run --rm --no-deps -T app python manage.py database-state)
initialized=false
case "$state" in
    ready)
        printf 'Using the existing Echodata database.\n'
        ;;
    empty)
        if [ "$initialize_empty" = false ]; then
            printf 'The configured database has no tables. For a first installation, type initialize. For an update, check the database and volume instead.\n'
            printf 'Initialize a new database? '
            if ! read -r answer || [ "$answer" != initialize ]; then
                printf 'Installation stopped before database initialization.\n' >&2
                exit 1
            fi
        fi
        docker compose run --rm --no-deps -T app python manage.py init-empty-db
        initialized=true
        ;;
    *)
        printf 'Existing database schema is %s. Check the configured database or run an explicit upgrade after a backup.\n' "$state" >&2
        exit 1
        ;;
esac
docker compose up -d --no-deps --wait --wait-timeout 240 app
printf '\nEchodata is ready. Open http://<configured-server-address>:8080\n'
if [ "$initialized" = true ]; then
    printf 'Initial administrator password is in .secrets/bootstrap_admin_password (not printed into logs).\n'
fi
