#!/bin/sh
# Consistent database + upload snapshot. Stops writes briefly; always restarts the app.
set -eu
cd "$(dirname "$0")/.."
umask 077
backup_dir="${1:-backups/$(date +%Y%m%d-%H%M%S)}"
if [ -e "$backup_dir" ]; then echo 'Backup destination already exists' >&2; exit 1; fi
mkdir -p "$backup_dir"
docker compose stop app
trap 'docker compose start app >/dev/null' EXIT HUP INT TERM
docker compose exec -T db sh -c 'MYSQL_PWD="$(cat /run/secrets/db_password)" exec mariadb-dump --single-transaction --routines --triggers -u echodata echodata' > "$backup_dir/database.sql.partial"
docker compose run --rm --no-deps -T --entrypoint tar app -czf - -C /data uploads > "$backup_dir/uploads.tar.gz.partial"
mv "$backup_dir/database.sql.partial" "$backup_dir/database.sql"
mv "$backup_dir/uploads.tar.gz.partial" "$backup_dir/uploads.tar.gz"
printf 'Backup complete: %s\n' "$backup_dir"
