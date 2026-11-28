"""Boundaries for uploaded workbooks and user-authored clinical HTML."""
import datetime
import zipfile
from pathlib import Path
import bleach
from bleach.css_sanitizer import CSSSanitizer
from flask import abort, current_app, g, url_for
from flask_wtf.csrf import generate_csrf
from jinja2.sandbox import SandboxedEnvironment
from markupsafe import Markup
from peewee import Model


def clean_report_html(value):
    return bleach.clean(str(value), tags={
        'p', 'br', 'b', 'strong', 'i', 'em', 'u', 's', 'sub', 'sup', 'h1', 'h2', 'h3', 'h4',
        'ul', 'ol', 'li', 'table', 'thead', 'tbody', 'tfoot', 'tr', 'td', 'th', 'caption',
        'div', 'span', 'hr', 'blockquote', 'a', 'img', 'font', 'strike'},
        attributes={'*': ['class', 'style'], 'a': ['href', 'title'],
                    'font': ['color', 'face', 'size'],
                    'img': ['src', 'alt', 'width', 'height'], 'td': ['colspan', 'rowspan'],
                    'th': ['colspan', 'rowspan']},
        css_sanitizer=CSSSanitizer(), protocols={'http', 'https', 'mailto'}, strip=True)


def validate_xlsx_upload(file):
    if file is None or not file.filename or Path(file.filename).suffix.lower() != '.xlsx':
        abort(400, 'Upload an .xlsx workbook')
    try:
        with zipfile.ZipFile(file.stream) as archive:
            entries = archive.infolist()
            if len(entries) > 10000 or sum(i.file_size for i in entries) > 64 * 1024 * 1024:
                abort(413, 'Expanded workbook exceeds the size limit')
            if '[Content_Types].xml' not in archive.namelist() or 'xl/workbook.xml' not in archive.namelist():
                abort(400, 'Not an Excel workbook')
            if any('vbaproject' in i.filename.lower() or i.filename.startswith('xl/externalLinks/') for i in entries):
                abort(400, 'Macros and external workbook links are not allowed')
    except zipfile.BadZipFile:
        abort(400, 'Invalid .xlsx file')
    finally:
        file.stream.seek(0)


def snapshot(value, depth=0):
    """Pass data to templates, never live ORM objects with save/delete methods."""
    if depth > 4:
        return None
    if isinstance(value, Model):
        result = {key: snapshot(val, depth+1) for key, val in value.__data__.items()
                  if key not in {'passwordhash', 'session_id'}}
        for key in ('patient', 'author'):
            if key in value._meta.fields:
                result[key] = snapshot(getattr(value, key), depth+1)
        return result
    if isinstance(value, dict):
        return {k: snapshot(v, depth+1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [snapshot(v, depth+1) for v in value]
    return value


class ClinicalEnvironment(SandboxedEnvironment):
    def is_safe_callable(self, obj):
        if any(obj is v for v in self.globals.values()):
            return True
        parent = getattr(obj, '__self__', None)
        name = getattr(obj, '__name__', '')
        return ((isinstance(parent, dict) and name in {'get', 'items', 'keys', 'values', 'update'}) or
                (isinstance(parent, list) and name in {'append', 'copy'}) or
                (isinstance(parent, str) and name in {'split', 'startswith', 'endswith', 'lower', 'upper', 'strip'}) or
                (isinstance(parent, (datetime.datetime, datetime.date)) and name == 'strftime'))


def render_clinical_template(source, **context):
    env = ClinicalEnvironment(loader=current_app.jinja_loader, autoescape=True)
    env.filters.update(current_app.jinja_env.filters)
    env.globals.update(url_for=url_for, csrf_token=generate_csrf,
                       g={'doctor': snapshot(getattr(g, 'doctor', None))})
    return env.from_string(source).render(**{k: snapshot(v) for k, v in context.items()})


def safe_html(value):
    return Markup(clean_report_html(value))


def js_html(value):
    """HTML text inside a JavaScript template literal (legacy report navigation)."""
    import html
    text = html.escape(str(value))
    return Markup(text.replace('\\', r'\x5c').replace('`', r'\x60').replace('$', r'\x24')
                  .replace('\n', r'\n').replace('\r', r'\r').replace('<', r'\x3c').replace('>', r'\x3e'))
