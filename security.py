"""Shared access control for legacy and new routes, including stored forms."""
import hmac
import re
from datetime import datetime, timedelta
from hashlib import sha256
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlsplit

from flask import abort, g, redirect, request, session, url_for
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_wtf.csrf import CSRFProtect, generate_csrf
from werkzeug.security import generate_password_hash, check_password_hash


def hash_password(password):
    return generate_password_hash(password, method="scrypt")


def check_password(hashed, supplied):
    if not isinstance(hashed, str) or not isinstance(supplied, str) or len(supplied) > 1024:
        return False
    if re.fullmatch(r"[0-9a-f]{64}:[0-9a-f]{32}", hashed):
        digest, salt = hashed.split(":")
        return hmac.compare_digest(digest, sha256((salt + supplied).encode()).hexdigest())
    try:
        return check_password_hash(hashed, supplied)
    except (ValueError, TypeError):
        return False


def safe_next(value):
    if not isinstance(value, str) or any(ord(c) < 32 for c in value) or "\\" in value:
        return "/index"
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc or not value.startswith("/") or value.startswith("//"):
        return "/index"
    return value


class FormTag(HTMLParser):
    def handle_starttag(self, tag, attrs):
        self.attrs = dict(attrs)


def add_csrf_fields(html, token):
    # Also handles existing generated templates stored in a database, without a migration.
    def inject(match):
        parser = FormTag()
        parser.feed(match.group())
        attrs = getattr(parser, "attrs", {})
        action = attrs.get("action") or ""
        parts = urlsplit(action)
        if (attrs.get("method", "get").lower() != "post" or parts.scheme or parts.netloc
                or "\\" in action):
            return match.group()
        return match.group() + '<input type="hidden" name="csrf_token" value="' + escape(token, quote=True) + '">'
    return re.sub(r"<form\b(?:[^>\"']|\"[^\"]*\"|'[^']*')*>", inject, html, flags=re.I)


def install_security(app, db, Doctor, Session):
    public = {"static", "healthz", "login", "signup", "lostpassword"}
    api = {"insertrecord", "echodata_from_echoview"}
    disabled = {"init", "test", "getolddb"}
    admins = {"newtemplate", "edittemplate", "newtemplateform", "dicomconversion",
              "upload_file", "templateform_raw", "users", "ward", "wardsconfig"}

    @app.before_request
    def access_control():
        g.doctor = None
        if request.endpoint is None:
            return
        if request.endpoint in disabled:
            abort(410, "This maintenance operation is available only through the administrator CLI.")
        if request.endpoint in api:
            if not app.config["ENABLE_LEGACY_API"]:
                abort(404)
            return  # These routes authenticate JSON credentials independently of browser cookies.
        if request.endpoint in public:
            return
        active = None
        if session.get("stored") and session.get("username"):
            active = (Session.select().join(Doctor).where(
                (Session.id == session["stored"]) & Session.status & (Session.end > datetime.now()) &
                (Session.session_id == "1") & (Doctor.email == session["username"]) & (Doctor.active == 1)
            ).first())
        if active is None:
            session.clear()
            return redirect(url_for("login", nexturl=request.full_path.rstrip("?")))
        g.doctor = active.whose
        g.ip = request.remote_addr
        session.permanent = True
        active.end = datetime.now() + timedelta(hours=1)
        active.save(only=[Session.end])
        if request.endpoint in admins and not is_admin(app, g.doctor):
            abort(403)
        # Legacy links now open a CSRF-protected confirmation instead of mutating on GET.
        mutation = request.endpoint in {"logout", "discharge", "delete_attachment", "record_duplicate"}
        mutation |= request.endpoint == "version" and request.args.get("a") == "update"
        mutation |= request.endpoint == "ward" and request.args.get("kill") == "1"
        if mutation and request.method in {"GET", "HEAD"}:
            return ('<!doctype html><html lang="ru"><meta charset="utf-8"><title>Подтверждение</title>'
                    '<h1>Подтвердите действие</h1><form method="post"><button type="submit">Подтвердить</button></form>'
                    '<p><a href="/index">Отмена</a></p></html>')

    csrf = CSRFProtect(app)
    for name in api:
        csrf.exempt(app.view_functions[name])
    limiter = Limiter(get_remote_address, app=app, storage_uri="memory://", default_limits=[])
    for name in {"login", "signup", "lostpassword"} | api:
        app.view_functions[name] = limiter.limit("10 per minute;100 per hour", methods=["POST"])(app.view_functions[name])

    @app.after_request
    def security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'self'; object-src 'none'; base-uri 'self'; form-action 'self'"
        if request.is_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store, private"
        if response.mimetype == "text/html" and not response.is_streamed and not response.direct_passthrough:
            text = response.get_data(as_text=True)
            if re.search(r"<form\b", text, re.I):
                response.set_data(add_csrf_fields(text, generate_csrf()))
        return response
    return csrf, limiter


def is_admin(app, doctor):
    return doctor.privileges == "admin" or doctor.email.lower() in app.config["admins"]
