import json
import pytest
from conftest import e, login, csrf_token
from security import check_password
from manage import init_db


CONNECTION = {'dicom_server':'192.168.31.100', 'dicom_port':'4242',
              'dicom_aet':'VALSALVA', 'dicom_client':'ECHODATA'}


@pytest.mark.parametrize('path', ['/dicomsettings', '/users', '/users/new'])
def test_setup_requires_admin(client, path):
    assert client.get(path).status_code == 302
    token = login(client)
    assert client.get(path).status_code == 403
    if path != '/users':
        assert client.post(path, data={'csrf_token':token}).status_code == 403


def test_dicom_settings_persist_and_drive_queries(client, monkeypatch):
    token = login(client, 'admin@example.test')
    assert client.post('/dicomsettings', data=CONNECTION).status_code == 400
    response = client.post('/dicomsettings', data={**CONNECTION, 'csrf_token':token})
    assert response.status_code == 302
    saved = json.loads(e.Configs.get(label='dicom_connection').data)
    assert saved == {**CONNECTION, 'dicom_port':4242}
    assert 'VALSALVA' in client.get('/dicomsettings').get_data(as_text=True)
    calls = []
    monkeypatch.setattr(e, 'get_studies', lambda *args, **kwargs: calls.append((args, kwargs)) or [])
    assert client.get('/dicom').status_code == 200
    assert calls == [(('192.168.31.100', 'VALSALVA', 'ECHODATA'), {'port':4242})]


@pytest.mark.parametrize('key,value', [('dicom_server','http://host/path'), ('dicom_server',''),
    ('dicom_port','0'), ('dicom_port','65536'), ('dicom_port','1.5'),
    ('dicom_aet','A'*17), ('dicom_client','bad\\title'), ('dicom_aet','ПАКС')])
def test_invalid_connection_is_not_saved(client, key, value):
    token = login(client, 'admin@example.test')
    assert client.post('/dicomsettings', data={**CONNECTION,key:value,'csrf_token':token}).status_code == 400
    assert not e.Configs.select().where(e.Configs.label == 'dicom_connection').exists()


def test_admin_creates_user_and_user_can_log_in(client):
    token = login(client, 'admin@example.test')
    fields = {'email':'New@example.test','name':'Тест','surname':'Врач','role':'physician',
              'password':'temporary-clinic-password','password1':'temporary-clinic-password'}
    assert client.post('/users/new', data=fields).status_code == 400
    response = client.post('/users/new', data={**fields,'csrf_token':token})
    assert response.status_code == 302
    user = e.Doctor.get(email='new@example.test')
    assert user.privileges == 'physician' and user.active == 1
    assert check_password(user.passwordhash, fields['password'])
    assert e.Config.select().where(e.Config.author == user).exists()
    assert client.post('/users/new', data={**fields,'csrf_token':token}).status_code == 400
    assert 'new@example.test' in client.get('/users').get_data(as_text=True)
    with client.session_transaction() as session:
        session.clear()
    token = csrf_token(client)
    assert client.post('/login', data={'username':user.email,'password':fields['password'],'csrf_token':token}).status_code == 302
    assert client.get('/users/new').status_code == 403


def test_password_mismatch_does_not_create_user(client):
    token = login(client, 'admin@example.test')
    response = client.post('/users/new', data={'csrf_token':token,'email':'new@example.test',
        'role':'admin','password':'temporary-clinic-password','password1':'different'})
    assert response.status_code == 400
    assert not e.Doctor.select().where(e.Doctor.email == 'new@example.test').exists()
    assert 'temporary-clinic-password' not in response.get_data(as_text=True)


def test_blank_consultation_saves_safe_rich_text(client, patient):
    init_db(e)
    token = login(client)
    template = e.Template.get(title='Консультация (пустой бланк)')
    path = f'/filltemplate/{template.id}/{patient.id}'
    page = client.get(path).get_data(as_text=True)
    assert 'nicEdit.js' in page and 'initLegacyEditors' in page
    assert '<h2>' not in page and 'id="save">Сохранить</button>' in page
    assert 'Отправить' not in page
    content = '<p><b>Консультация</b> <font size="4" color="#123456">Текст</font></p><img src="x" onerror="evil()">'
    response = client.post(path, data={'csrf_token':token,'contents':content,
        'record_date':'2026-11-28','record_time':'12:30'})
    assert response.status_code == 302
    record = e.Record.select().order_by(e.Record.id.desc()).get()
    assert '<b>Консультация</b>' in record.html
    assert 'size="4"' in record.html and 'color="#123456"' in record.html
    assert 'onerror' not in record.html
    assert record.recorddate == e.dt(2026,11,28,12,30)
    assert 'm=view' in response.location
    saved_page = client.get(response.location).get_data(as_text=True)
    assert 'id="save"' not in saved_page
    assert e.Record.select().where(e.Record.patient == patient).count() == 1
