"""Environment configuration; no built-in credentials or machine-specific paths."""
import os
from pathlib import Path
from urllib.parse import quote


def secret(name, default=""):
    filename = os.getenv(name + "_FILE")
    return Path(filename).read_text().strip() if filename else os.getenv(name, default)


def enabled(name, default=False):
    return os.getenv(name, str(default)).lower() in {"true", "1", "yes"}


def configure(app):
    data_dir = Path(os.getenv("DATA_DIR", Path(__file__).parent / "data")).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    key = secret("SECRET_KEY")
    if len(key) < 32 or key == "QAZWSXWCFEVRGBTYHNTBGRVCFE":
        raise RuntimeError("Set SECRET_KEY or SECRET_KEY_FILE to a random secret of at least 32 characters. Run scripts/configure.py for Docker setup.")
    uploads = Path(os.getenv("UPLOAD_FOLDER", data_dir / "uploads")).resolve()
    uploads.mkdir(parents=True, exist_ok=True)
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        if os.getenv("DB_HOST"):
            password = secret("DB_PASSWORD")
            if not password:
                raise RuntimeError("DB_PASSWORD_FILE or DB_PASSWORD is required")
            database_url = "mysql://{}:{}@{}:{}/{}".format(
                quote(os.getenv("DB_USER", "echodata"), safe=""), quote(password, safe=""),
                os.environ["DB_HOST"], int(os.getenv("DB_PORT", "3306")),
                os.getenv("DB_NAME", "echodata"))
        else:
            database_url = "sqlite:///" + str(data_dir / "echodata.sqlite3")
    app.config.update(
        SECRET_KEY=key, DEBUG=enabled("DEBUG"), DATABASE_URL=database_url,
        DATA_DIR=str(data_dir), UPLOAD_FOLDER=str(uploads),
        MAX_CONTENT_LENGTH=int(os.getenv("MAX_UPLOAD_MB", "16")) * 1024 * 1024,
        MAX_FORM_MEMORY_SIZE=1024 * 1024, MAX_FORM_PARTS=5000,
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=enabled("COOKIE_SECURE"),
        SESSION_COOKIE_NAME="echodata_session", PERMANENT_SESSION_LIFETIME=3600,
        WTF_CSRF_TIME_LIMIT=3600,
        admins=[s.strip().lower() for s in os.getenv("ADMINS", os.getenv("ADMIN_EMAIL", "")).split(",") if s.strip()],
        code_word=secret("CODE_WORD"), ALLOW_SIGNUP=enabled("ALLOW_SIGNUP"),
        ENABLE_AI=enabled("ENABLE_AI"), ENABLE_LEGACY_API=enabled("ENABLE_LEGACY_API"),
        ENABLE_EMAIL_RECOVERY=enabled("ENABLE_EMAIL_RECOVERY"),
        dicom_server=os.getenv("DICOM_SERVER", ""), dicom_aet=os.getenv("DICOM_AET", "ORTHANC"),
        dicom_client=os.getenv("DICOM_CLIENT", "ECHODATA"), dicom_port=int(os.getenv("DICOM_PORT", "4242")),
    )
    hosts = os.getenv("TRUSTED_HOSTS", "")
    if hosts:
        app.config["TRUSTED_HOSTS"] = [h.strip() for h in hosts.split(",") if h.strip()]
