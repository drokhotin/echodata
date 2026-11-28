#!/bin/sh
set -eu
cd "$(dirname "$0")"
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
docker compose up -d --build --wait --wait-timeout 240
printf '\nEchodata is ready. Open http://<configured-server-address>:8080\n'
printf 'Initial administrator password is in .secrets/bootstrap_admin_password (not printed into logs).\n'
