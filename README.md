# Эходата 4.2

This version builds on upstream commit `a905d0b` and keeps the Russian reporting interface and Excel-defined forms. It adds access controls, validated DICOM conversion, safer form calculations, and Docker Compose deployment with MariaDB. See [REVIEW.md](REVIEW.md) for the findings, verification performed, and remaining limits.

## What's new in 4.2

- Patient cards have shared **Общие сведения** with version history. Administrators can add, rename, and hide fields at **Настройки → Поля общих сведений**. Hidden fields retain their prior values.
- **Пациенты** supports searching the current shared details and filtering by a range of next-visit dates. **Поиск → MD** downloads every matching record as Markdown with the patient's full name and record date in each heading.
- Administrators can correct patient names and archive or restore cards under **Настройки → Архив пациентов**. Clinicians can still update dates of birth and other patient details. Archiving retains associated records and attachments.
- Template owners can archive their own forms. Clinicians can archive their own records within six hours of creation, and administrators can archive any record. Archived records remain in the database.
- Legacy templates support rich text with automatic signatures. Ward prescription printouts start with the prescription list.

## Install for one clinic

Requirements: Docker Engine with the Compose plugin, or Docker Desktop, and a terminal with `sh`. No host Python, database installation, or OpenAI account is required by the installer.

Extract this source package and run:

```sh
chmod +x install.sh
./install.sh
```

The installer asks for the administrator email, the server's LAN IPv4 address, and the PACS address/AE title. Enter the LAN address assigned to the server to allow other clinic computers to connect. The default `127.0.0.1` allows access only on the server itself. For the previously described PACS, use its actual address and configured AE title, for example `192.168.31.100`, `VALSALVA`, port `4242`. The Docker server must be able to reach the PACS.

The installer generates independent random secrets, builds the application, and checks the configured database. On a first installation, type `initialize` when it reports an empty database. The installer then creates the application tables and initial administrator. Open `http://<server-LAN-IP>:8080` once the health checks pass. Read the initial password locally:

```sh
cat .secrets/bootstrap_admin_password
```

Change that password in the profile after login. Re-running the installer preserves existing settings and skips initialization of an established database. Use the migration procedure below when importing an older database.

The application runs as an unprivileged user under Gunicorn. Database and uploaded files use separate named volumes. The database port is not exposed to the LAN. Secrets live in `.secrets/`, protected on the host by its directory permissions, and are excluded from Git and image builds. `.env` contains deployment settings. Do not share either directory/file in a support bundle.

For a server without interactive prompts, generate the configuration with host Python 3 or a temporary Docker container:

```sh
python3 scripts/configure.py --admin-email doctor@example.org --bind 192.168.31.50 --pacs 192.168.31.100 --aet VALSALVA
./install.sh --initialize-empty-db
```

`192.168.31.50` is an example: replace it with your server's address. Use a different `PORT` in `.env` when testing alongside the existing application.

## Update an existing Docker installation

From the existing checkout and Compose project, pull the version you want, then rebuild only the application:

```sh
docker compose up -d --build --no-deps --wait app
```

The app checks that the configured database already contains the required tables. An empty or incomplete schema keeps the app from starting. The update uses the existing MariaDB container and database volume.

## Configure the reports

Startup installs the bundled echo form, corrected DICOM conversion workbook, and “Консультация” under “Шаблоны (старые)”. The consultation opens directly with a rich-text editor and one “Сохранить” action, then displays the saved report. The “Прикрепить файл” button is available before the first save and when editing an existing record; the selected file is saved with the consultation. Patient record lists show date and time, newest first, and reorder after a time edit. Defaults install once and preserve later edits/deletions; an existing mapping is never replaced. See `defaults/README.md` for provenance.

1. Log in as administrator and open **Настройки → Настройки DICOM** to configure the PACS.
2. Use **Формы (новые)** or **DICOM конвертер** to upload replacement workbooks when needed.
3. Create/select the patient and the form, select the DICOM study, compare the two identities, and confirm the association.

Latin DICOM names and Cyrillic names in the main database do **not** have to match. The confirmation screen shows both identities and dates of birth. It preserves the intentional manual association while binding the prefill to the selected user, patient and form. Patient data is stored on the server, not in the session cookie.

The source view `/dicom_sr_report/<study-uid>` shows the original measurements without requiring a valid mapping. `/dicom_sr_report_converted/<study-uid>` shows source values, coefficients, results, mapping rows and priorities. The old `/dicom_sr_report_raw/` URL remains an alias for the converted view for compatibility.

### Corrections identified in the supplied configuration workbooks

The requested workbook copies are bundled under `defaults/`. Original Downloads files are unchanged; patient reports are not included.

- `dicom_sr_translate_16.xlsx`, `unique`: the original RA-area coefficients in `B425` and `B426` were `2` and `3`; for cm² to cm² both must be `1`. On the final reread, these cells were already `1`. Selection order belongs in column E (`priority`), not column B. The new loader rejects the erroneous RA-area scaling.
- The same workbook has `C279 = 0.1` for `LV_LVOT_CI`. The **DICOM conversion** precision column means a number of decimal places: use `1` if one decimal place is intended. The old code truncated `0.1` to `0`. The bundled copy corrects C279 to 1.
- `echo-ase_-_2025-11-29t211603.364.xlsx`, first sheet: `B263` and `B264` originally both contained `LA_pressure_norm`. The current source copy already uses `LA_pressure_high` for the second sentence; it is bundled unchanged. Duplicate codes are rejected because they produce duplicate HTML IDs.
- The form precision column means a **step**, unlike the conversion table. `H293 = 1` rounds calculated `RA_area` to whole cm², whereas `H294:H295 = 0.1` allow tenths. If all three aliases should retain tenths, review `H293` and set it to `0.1`. Imported source values are now protected from being overwritten by an alias cycle during initialization.

The validator fails visibly rather than silently guessing at units, conflicting observations, or invalid precision. If multiple matching observations produce different values at the same priority, refine the mapping or set explicit priorities. `Output.Units` is an optional column for transformed values; absent output units are shown as unspecified, rather than falsely labeling a scaled measurement with its source units.

The revised generator applies to newly uploaded/rebuilt forms. Existing generated forms stored in the database keep their previous calculation scripts until rebuilt from their workbook. Rebuilding a form does not rewrite previously saved reports; recheck affected reports separately.

## PACS connection

Admins can edit the host, port, server AE Title and client AE Title at **Настройки → Настройки DICOM** (`/dicomsettings`). Changes are validated, stored in the database and used by every new DICOM request without restarting the application. Saved settings take precedence over the initial `DICOM_SERVER`, `DICOM_PORT`, `DICOM_AET`, and `DICOM_CLIENT` environment values. Configure the PACS to accept the chosen calling AE from the Docker host. Saving settings does not test or contact the PACS.

The client queries Comprehensive SR identifiers and uses **C-GET** with Storage SCP role negotiation to retrieve the full SR. It does not require a separate inbound C-MOVE listener. PACS that include a complete `ContentSequence` in a C-FIND response remain supported. PACS installations must support/enable C-GET for standard retrieval; an association/retrieval failure is surfaced, not treated as an empty successful report. Multiple SR instances in one study require reconciliation: this version refuses to silently use the first. Basic Text/Enhanced/3D SR and explicit multi-SR selection are not implemented here.

## Accounts and administration

All authenticated, active clinicians share access to this clinic's patients. This is not a multi-tenant or patient-by-patient authorization model. A clinician can edit their own records; administrator privileges do not silently bypass authorship checks.

Admins can create accounts at **Настройки → Пользователи → Добавить пользователя**, including selecting a role and setting an initial password. Passwords are hashed and never displayed after submission. Ordinary users cannot access these pages. Public signup remains disabled. The CLI is also available:

```sh
docker compose exec app python manage.py create-user --email colleague@example.org
docker compose exec app python manage.py create-user --email administrator@example.org --admin
docker compose exec app python manage.py reset-password --email colleague@example.org
```

Passwords are entered interactively, not passed on the command line. Resetting a password through the CLI revokes that user's existing sessions. Legacy SHA-256 password hashes are upgraded to scrypt on successful login. Public signup and the old email link-login recovery are disabled by default; administrator-mediated recovery replaces the unsafe link-login implementation.

An established installation can leave `ADMIN_EMAIL` empty if administrator access is provided by an active account with the administrator role. Clearing this setting leaves stored roles intact.

Actions previously performed by GET links now show a confirmation form and require a CSRF-protected POST. Uploaded configuration files are validated before activation, and previous uploads are retained for rollback. Failed report writes roll back the report and its history together.

## Network and optional integrations

Use a private clinic network/firewall. For encrypted access, terminate HTTPS at the clinic's existing reverse proxy and set `COOKIE_SECURE=true`. Optionally set `TRUSTED_HOSTS` to a comma-separated hostname/IP allowlist; include `127.0.0.1` for the container health check. HTTP is available for local/LAN compatibility but does not encrypt traffic.

External AI is off by default. Enabling it requires `ENABLE_AI=true` and `OPENAI_API_KEY`. Each request requires explicit confirmation that record text will be sent to OpenAI. Name replacement is not reliable anonymization. The automatic fallback to a second provider has been removed.

Legacy EchoView JSON endpoints are off by default. If needed, set `ENABLE_LEGACY_API=true` and use authenticated HTTPS requests. Unknown/inactive users are rejected, and `/insertrecord` returns a conflict instead of deleting existing records at the same date. Self-registration is intended to stay disabled; custom non-Docker deployments can configure `ALLOW_SIGNUP=true` and a nonempty secret `CODE_WORD` if required.

Gunicorn deliberately uses one worker with four threads so login rate limits share one process. Do not scale to multiple workers/replicas until the rate-limit store has been moved to a shared backend. DICOM requests and uploads have bounds/timeouts.

## Back up and restore

Back up before migration or updates:

```sh
./scripts/backup.sh
```

This briefly stops the app, exports MariaDB, archives uploads, and restarts the app even if backup fails. Only completed files are renamed from `.partial`. Store backups securely and test restoration on an isolated instance. Keep `.env` and `.secrets` separately in your protected administrator backup; they are intentionally not included in the clinical backup archive.

For restoration, use a fresh isolated Compose project first. Start the database, stop the application, then restore the reviewed backup:

```sh
docker compose up -d db
docker compose stop app
docker compose exec -T db sh -c 'MYSQL_PWD="$(cat /run/secrets/db_password)" exec mariadb -u echodata echodata' < backups/CHOSEN/database.sql
docker compose run --rm --no-deps -T --entrypoint tar app -xzf - -C /data < backups/CHOSEN/uploads.tar.gz
docker compose up -d --wait
```

Restoration replaces database contents and can overwrite uploads. Do it only against the intended target, preferably new empty volumes. `docker compose down` keeps named volumes; **`docker compose down -v` deletes them**.

## Migrate an existing installation

1. Export the existing MySQL/MariaDB database and copy its upload directory while writes are stopped. Keep the original installation and backups intact.
2. Set `COMPOSE_PROJECT_NAME=echodata-review` and a different `PORT` in the review installation's `.env` to keep its named volumes separate. Start its MariaDB service with `docker compose up -d --wait db`. Import the old database into that isolated `echodata` database and copy the uploads into `/data/uploads`. Keep the filenames referenced by existing `Configs` and `TemplateForm` rows.
3. Build the image with `docker compose build app`. If the imported database needs an upgrade, compare its schema with this upstream base and explicitly run `docker compose run --rm --no-deps -T app python manage.py init-db` against the reviewed copy. This command can add missing tables, install defaults, and migrate previously saved shared patient details. Once the database is ready, run `docker compose up -d --no-deps --wait app`.
4. Review admin accounts. `ADMIN_EMAIL` grants configured administrative access and creates an initial account only if that email is absent. Existing accounts with that email retain their current password; use the reset CLI if necessary. New session secrets invalidate old browser cookies.
5. Correct and re-upload the configuration workbooks as described above. Check representative reports against the original measurements and compare print output, units, rounding, and reference ranges.
6. Test backups, restore, all used workflows and the actual PACS connection before switching the clinic's users to the new port/server.

SQLite is supported for local tests and basic development. The Docker deployment uses MariaDB because legacy advanced search uses MySQL-specific SQL. Do not assume every legacy module is SQLite-portable.

## Development and verification

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt pytest PyYAML pip-audit
pytest -q
pip-audit -r requirements.txt
```

Node.js is needed for the generated-JavaScript regression tests; without it those tests explicitly skip. The checked-in GitHub Actions workflow runs tests, audits dependencies, builds Compose, tests login against MariaDB, and checks restart behavior. Dependency pins are in `requirements.txt`; `requirements.in` records the direct dependencies. Re-resolve and audit before updating pins. Base container tags receive upstream updates; record deployed image digests in your own release inventory.
