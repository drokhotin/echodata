from datetime import timedelta
import io
import re
import pytest
from conftest import e, login, csrf_token
from security import check_password, hash_password, safe_next, add_csrf_fields
from clinical_safety import render_clinical_template, clean_report_html
from jinja2.exceptions import SecurityError


@pytest.mark.parametrize('path', ['/dicom', '/dicomall', '/dicom_sr_report/1.2.3', '/dicom_sr_report_raw/1.2.3', '/templateform_raw/1', '/patients', '/editbeforeprint'])
def test_sensitive_routes_require_login(client, path):
    response = client.get(path)
    assert response.status_code == 302
    assert '/login?' in response.location


def test_init_is_not_a_web_operation(client):
    assert client.get('/init').status_code == 410


def test_login_csrf_required(client):
    assert client.post('/login', data={'username':'admin@example.test','password':'a-long-test-password'}).status_code == 400


def test_bad_login_and_external_redirect(client):
    token = csrf_token(client)
    assert client.post('/login', data={'username':'doctor@example.test', 'password':'wrong', 'csrf_token':token}).status_code == 401
    response = client.post('/login', data={'username':'doctor@example.test', 'password':'a-long-test-password',
                                         'nexturl':'https://evil.example', 'csrf_token':token})
    assert response.location == '/index'


@pytest.mark.parametrize('target', ['//evil.example', 'https://evil.example', '/\\evil.example', '\n//evil.example', 'javascript:alert(1)'])
def test_safe_redirect(target):
    assert safe_next(target) == '/index'


def test_password_hash_and_legacy_compatibility():
    import hashlib
    hashed = hash_password('long-test-password')
    assert hashed.startswith('scrypt:') and check_password(hashed, 'long-test-password')
    assert not check_password(hashed, 'wrong')
    salt = 'a'*32
    old = hashlib.sha256((salt+'old-password').encode()).hexdigest()+':'+salt
    assert check_password(old, 'old-password')
    assert not check_password('malformed', 'old-password')


def test_legacy_hash_upgraded(client):
    import hashlib
    salt = 'b'*32
    with e.db.connection_context():
        e.Doctor.update(passwordhash=hashlib.sha256((salt+'a-long-test-password').encode()).hexdigest()+':'+salt).where(e.Doctor.email=='doctor@example.test').execute()
    login(client)
    with e.db.connection_context():
        assert e.Doctor.get(email='doctor@example.test').passwordhash.startswith('scrypt:')


@pytest.mark.parametrize('kind', ['expired', 'revoked', 'inactive'])
def test_invalid_session_rejected(client, kind):
    login(client)
    with e.db.connection_context():
        if kind == 'expired': e.Session.update(end=e.dt.now()-timedelta(hours=2)).execute()
        if kind == 'revoked': e.Session.update(status=False).execute()
        if kind == 'inactive': e.Doctor.update(active=0).where(e.Doctor.email=='doctor@example.test').execute()
    assert '/login?' in client.get('/patients').location


def test_logout_requires_confirmation_and_post(client):
    login(client)
    assert client.get('/logout').status_code == 200
    assert client.get('/index').status_code == 200
    token = csrf_token(client, '/logout')
    assert client.post('/logout', data={'csrf_token':token}).status_code == 302
    assert '/login?' in client.get('/index').location


def test_admin_pages_and_disabled_external_services(client):
    token = login(client)
    assert client.get('/dicomconversion').status_code == 403
    assert client.get('/newtemplate').status_code == 200
    assert client.get('/openai/1').status_code == 404
    assert client.post('/echoview', json={'username':'unknown'}).status_code == 404
    assert client.get('/signup').status_code == 403


def test_legacy_api_unknown_user_cannot_read_patients(client):
    e.app.config['ENABLE_LEGACY_API'] = True
    assert client.post('/echoview', json={'username':'unknown', 'password':'x'}).status_code == 401


def test_rate_limit(client):
    token = csrf_token(client)
    responses = [client.post('/login', data={'username':'unknown', 'password':'x', 'csrf_token':token}) for _ in range(11)]
    assert responses[-1].status_code == 429


def test_security_headers(client):
    response = client.get('/login')
    assert response.headers['X-Content-Type-Options'] == 'nosniff'
    assert response.headers['X-Frame-Options'] == 'SAMEORIGIN'
    assert 'no-store' in response.headers['Cache-Control']
    assert 'HttpOnly' in response.headers['Set-Cookie']
    assert 'SameSite=Lax' in response.headers['Set-Cookie']


def test_csrf_fields_only_local_post_forms():
    markup = '<form method="post"></form><form method="GET"></form><form method="POST" action="https://evil.test"></form>'
    assert add_csrf_fields(markup, 'secret').count('name="csrf_token"') == 1


def test_sandbox_and_report_html(app, patient):
    with app.test_request_context():
        assert render_clinical_template('{{ patient.surname }}', patient=patient) == 'Иванов'
        with pytest.raises((SecurityError, TypeError)):
            render_clinical_template("{{ ''.__class__.__mro__ }}")
        with pytest.raises(Exception):
            render_clinical_template('{{ patient.delete_instance() }}', patient=patient)
    value = clean_report_html('<table><tr><td style="color:red" onclick="evil()">0</td></tr></table><script>alert(1)</script><img src=x onerror=evil()>')
    assert '<table>' in value and 'onclick' not in value and '<script>' not in value and 'onerror' not in value


def test_record_ownership_applies_to_json_and_attachments(client, record):
    with e.db.connection_context():
        e.Record.update(sort='JSON', contents='{"schema":{},"value":{},"default":"json"}').where(e.Record.id==record.id).execute()
    token=login(client, 'admin@example.test')
    assert client.post(f'/record/{record.id}', data={'csrf_token':token}).status_code == 403
    with e.db.connection_context():
        assert e.Record_old.select().count() == 0


def test_failed_mapping_upload_keeps_previous(client, tmp_path):
    token=login(client,'admin@example.test')
    with e.db.connection_context():
        e.Configs.create(author=e.Doctor.get(email='admin@example.test'), label='dicom_conversion_table',
                         data='{"filename":"working.xlsx"}', date=e.dt.now())
    result=client.post('/dicomconversion', data={'csrf_token':token,'file':(io.BytesIO(b'not excel'),'bad.xlsx')})
    assert result.status_code==400
    with e.db.connection_context():
        assert 'working.xlsx' in e.Configs.get(label='dicom_conversion_table').data


def test_health_and_bootstrap_are_idempotent(client):
    from manage import init_db
    with e.db.connection_context():
        count=e.Doctor.select().count()
        init_db(e)
        assert e.Doctor.select().count()==count
    assert client.get('/healthz').json == {'status':'ok'}
