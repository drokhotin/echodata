# Review of echodata and implemented changes

Scope: upstream `drokhotin/echodata` at `a905d0b`, the attached conversion/form workbooks, and a single-clinic LAN deployment. Review prepared 2026-11-28. This is a substantial hardening candidate, not a claim that every historical clinical formula and workflow has been clinically validated.

## Main findings

| Finding | Change and verification |
| --- | --- |
| DICOM study/report routes and raw template routes lacked authentication | Central access control protects all non-public routes, including future routes; regression tests cover these endpoints. |
| A public built-in Flask signing secret allowed forgery if left unchanged | Startup requires a secret of at least 32 characters; installer creates a random Docker secret. Debug defaults off. |
| Login trusted a username cookie without checking active/revoked/expired server sessions | Every protected request validates the database session and active account. Logout revokes it. Tests cover expired, revoked and disabled accounts. |
| Passwords used fast salted SHA-256 | New hashes use scrypt; existing valid hashes upgrade at login. Invalid hashes fail closed. |
| Missing CSRF checks and state-changing GET links | Flask-WTF checks browser mutations. Existing/generated POST forms receive tokens. GET actions show confirmation; discharge AJAX uses POST and waits for success. |
| Open redirects and credential guessing were unrestricted | Redirects are local-only. Login/signup/integration POSTs have per-IP rate limits. |
| JSON record updates bypassed authorship checks; form URL could pair a record with another patient | Ownership checks run before modifications/uploads. Existing records must belong to the URL's patient. History restoration must reference the same record. |
| DICOM prefill was placed in the readable Flask cookie | Prefills are server-side, expire after one hour, and are bound to author/patient/form. Latin/Cyrillic differences are intentionally allowed after a comparison/confirmation screen. |
| DICOM conversion could multiply RA area by 3 | The loader validates RA-area unit scaling. Numeric, precision, unit and ambiguity checks fail visibly. Converted views include source values, coefficients and mapping-row provenance. |
| Mapping priority could select a value while retaining another row's metadata | Candidate selection keeps the winning value and metadata together. Equal-priority conflicting measurements are rejected. Zero values and nonfinite inputs have explicit behavior. |
| Coded wall-motion handling could read an example from the mapping table instead of the current observation | Wall-motion and morphology values now come from the SR observation. Regression tests distinguish the observed finding from the workbook example. |
| `/dicom_sr_report_raw` actually showed converted values; source view unnecessarily required conversion | Added a clearly named converted route, kept the old URL compatible, and decoupled the source view from the mapping workbook. |
| SR retrieval assumed C-FIND returned complete SR datasets | Standard identifier query is followed by C-GET/C-STORE with role negotiation, bounded instances and timeouts. Mocked transport tests cover success and failure. Actual PACS interoperability remains to be tested. |
| Form compiler rewrote comparison operators incorrectly and allowed incomplete syntax | Added a constrained expression parser with explicit allowed functions/operators and no arbitrary JavaScript property access. Tests execute generated expressions in Node. |
| Valid zero results became blank; invalid results could leave stale numbers; dependency propagation stopped after five levels | Generated calculations preserve zero, clear missing/nonfinite results, and use cycle-aware dependency traversal. Tests cover long chains and alias cycles. |
| Imported RA-area values could be rounded again through a circular alias chain | Initialization protects the initially populated source fields. Distinct precision settings in the workbook still need intentional configuration. |
| Duplicate field codes created duplicate HTML IDs | Validation rejects duplicates. The supplied form has a normal/high LA-pressure sentence collision at B263:B264. |
| Configuration upload deleted the old file before the replacement was validated | Validation precedes activation; prior files are retained. XLSX extension, archive expansion, macros and external links are checked. |
| Database-rendered templates could access live ORM objects | Clinical template rendering uses a restricted Jinja environment and data snapshots. Template editing is admin-only. Sandbox regression tests reject object traversal/deletion. |
| Clinical HTML and some legacy JavaScript interpolations could execute markup | Added server-side HTML cleaning, sanitized report/header display, safer legacy template-literal text, and updated DOMPurify to 3.5.0. The entire legacy frontend has not been modernized. |
| AI errors silently sent the same record text to a different provider | AI is disabled by default, requires per-request confirmation when enabled, and never falls back to another provider. No patient text was sent to an AI service during these tests. |
| Email recovery tokens were logged and expiry/revocation were defective | Removed link-login recovery and message-body logging; use the administrator password-reset CLI. |
| Unknown usernames could fall through the legacy EchoView API's credential check | API is disabled by default; enabled requests reject unknown/inactive users. Record import no longer deletes same-date records. |
| Hardcoded paths/credentials and missing packaging prevented reproducible installation | Module-relative assets, environment settings, locked Python dependencies, MariaDB Compose, a nonroot app image, health checks, bootstrap administration and backup scripts. |
| Bed-day calculation used the day component of a relative interval, losing whole months | It now uses the full calendar-date difference; a cross-month regression test checks 45 days. |

## Configuration findings in the supplied files

The initial RA-area discrepancy was `41.78 × 3 = 125.34`, rounded to `125.3` by conversion and then `125` by the form. The initial workbook had coefficients 2 and 3 in B425:B426. On a later read during this review, both were already 1; this work did not write to either source workbook.

Additional findings:

- The original `unique!C279` contains `0.1` for conversion precision. That column is decimal-place count, not form step size; the old implementation cast it to 0. If one decimal is intended, use 1.
- The original first form sheet B263:B264 reused `LA_pressure_norm` for two opposing sentences. A distinct second code such as `LA_pressure_high` resolves the HTML-ID collision.
- First form sheet H293 uses whole-number precision while H294:H295 use tenths. Decide whether this is intentional; the generator does not silently rewrite the form's precision settings.

The current supplied form compiles unchanged: its duplicate code was already corrected in Downloads. The bundled conversion copy corrects only C279 to 1 and validates all 325 active rows; RA coefficients were already 1. These requested configuration assets are included under `defaults/`, with repeatable initialization that preserves existing mappings and user edits. Original Downloads files and patient reports are untouched. Existing stored forms must be rebuilt explicitly to receive generator changes.

The blank legacy consultation starts with a rich-text editor, no repeated heading and a single Save action. Consultation date/time inputs are honored, record lists display time and sort by full timestamp with a stable ID tie-breaker, and saving refreshes list order. Local toolbar assets and responsive wrapping fix missing controls. Admin-only pages provide persistent PACS settings and account creation, with validation, CSRF protection and role checks.

## Verification actually performed

- 104 automated tests passed; the delivered results are recorded in `VALIDATION.txt`.
- Tests cover login, authentication gaps, session expiry/revocation, account restrictions, CSRF, local redirects, rate limits, record ownership, rollback of failed saves, upload preservation, Latin/Cyrillic prefill confirmation, cross-patient rejection, DICOM mapping/transport, and JavaScript calculations.
- Python dependency audit: 58 pinned dependencies, zero known vulnerabilities reported after upgrading the package flagged in the initial scan. This is an advisory-database result, not proof that dependencies are vulnerability-free.
- Docker Compose v5.8.1 accepted the configuration with `config --quiet`. Its downloaded validator binary was checked against the official SHA-256 checksum. Shell scripts passed `sh -n`.
- A headless browser successfully logged into the synthetic local instance and loaded patient list, settings, template list, conversion settings, profile and the full generated report form (HTTP 200).
- The follow-up headless Chrome check completed successfully: it populated the hidden imported RA-area field, confirmed all three aliases held 41.8, saved the report, reopened/reloaded it, and opened the print view. The print view showed 41.8 cm² and produced a 51,700-byte PDF. No JavaScript page errors were recorded in the completed run. The print view was visually inspected. This run also found and fixed a null-frame navigation error when the report is opened outside the normal split-screen layout. Results are recorded in `BROWSER_CHECK.json`. This checks the synthetic report workflow, not every clinical form field or physical printer.
- Browser checks also verified rich-text consultation creation/save/reopen, all 24 toolbar controls at 900px and 420px widths, settings navigation, account creation and login, and denial of admin pages to an ordinary user. No JavaScript errors occurred. See `BROWSER_DEFAULTS_CHECK.json`. Subsequent single-save/date-time browser checks are recorded in `BROWSER_RECORD_FLOW_CHECK.json`.
- No Docker Engine was installed on the task machine. Actual image build, MariaDB container startup, volume permissions, restart/restore smoke tests and the included GitHub Actions workflow have not run here.
- No real PACS connection or production database migration was performed. Only mocked DICOM transport and synthetic local patient records were used.

## Remaining deployment gates and limits

1. Build/run the included Compose smoke test on a Docker host. Exercise backup and restore on fresh test volumes. Validate your existing database schema before migration.
2. Test the actual PACS's C-GET support, AE permissions, and representative SR datasets. This implementation targets Comprehensive SR and refuses ambiguous multiple reports; it does not add Enhanced/3D SR or a multi-report selector.
3. Rebuild the form from a reviewed workbook and compare representative saved/printed reports against the device measurements. This review fixed software behavior; it did not validate all clinical formula definitions, normal ranges, units, or diagnostic text in the clinical template.
4. The application remains a shared single-clinic system: logged-in clinicians can read the clinic's records. Fine-grained ward/patient authorization, full immutable audit logging, server-side recalculation of every submitted clinical value, concurrent-edit conflict resolution and a complete historical schema-migration framework are not implemented.
5. Legacy JSONForm/nicEdit pages and several bundled JavaScript libraries are still old. They were not comprehensively upgraded or penetration-tested. The Excel-based reporting path received the focused calculation/sanitizer changes. A strict script CSP is not enabled because legacy pages depend on inline scripts; do not represent this as a complete XSS audit.
6. Current reports can contain previously stored content or previously incorrect measurements. Software/configuration updates do not retrospectively correct those records. Retain originals and review any affected reports separately.
7. Configure HTTPS using the clinic's reverse proxy if network encryption is required. The default LAN HTTP mode and Docker volumes do not provide transport encryption or storage encryption. Use the host's established controls.

## References consulted

- [Upstream echodata](https://github.com/drokhotin/echodata)
- [Flask security considerations](https://flask.palletsprojects.com/en/stable/web-security/)
- [Werkzeug password utilities](https://werkzeug.palletsprojects.com/en/stable/utils/)
- [Docker Compose secrets](https://docs.docker.com/compose/how-tos/use-secrets/)
- [Docker Compose production deployment](https://docs.docker.com/compose/how-tos/production/)
- [pynetdicom association/C-GET API](https://pydicom.github.io/pynetdicom/stable/reference/generated/pynetdicom.association.Association.html)
- [DOMPurify releases](https://github.com/cure53/DOMPurify/releases)

Attachment update: a visible file-picker button is available in the initial consultation and existing-record editors. Browser verification covered selecting a file before saving, one combined save, filename display, and an exact-content download. Regression tests cover initial/edit uploads and rollback for an unsupported file type. See BROWSER_ATTACHMENT_CHECK.json.
