import os
from pathlib import Path
import sys
import tempfile
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix='echodata-tests-')
os.environ['SECRET_KEY'] = 'test-only-secret-not-for-deployment-1234567890'
os.environ['DATA_DIR'] = _data.name
os.environ['DATABASE_URL'] = 'sqlite:///' + str(Path(_data.name) / 'test.db')
os.environ.pop('DB_HOST', None)
os.environ.pop('ADMIN_EMAIL', None)
os.environ.pop('ADMINS', None)

import echodata as e
from manage import models, create_user


@pytest.fixture
def app():
    e.app.config.update(TESTING=True, WTF_CSRF_ENABLED=True, ENABLE_AI=False, ENABLE_LEGACY_API=False,
                        ALLOW_SIGNUP=False, admins=[])
    e.db.connect(reuse_if_open=True)
    e.db.drop_tables(models(e), safe=True)
    e.db.create_tables(models(e))
    e.limiter.reset()
    create_user(e, 'admin@example.test', 'a-long-test-password', True)
    create_user(e, 'doctor@example.test', 'a-long-test-password')
    e.db.close()
    yield e.app
    if not e.db.is_closed():
        e.db.close()


@pytest.fixture
def client(app):
    return app.test_client()


def csrf_token(client, path='/login'):
    import re
    response = client.get(path)
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.get_data(as_text=True))
    assert match, response.get_data(as_text=True)[:500]
    return match.group(1)


def login(client, email='doctor@example.test'):
    token = csrf_token(client)
    response = client.post('/login', data={'username':email, 'password':'a-long-test-password', 'csrf_token':token})
    assert response.status_code == 302
    return csrf_token(client)


@pytest.fixture
def patient(app):
    with e.db.connection_context():
        return e.Patient.create(name='Иван', surname='Иванов', fathername='Иванович', dob=e.dt(1960,1,2),
                               sex='м', address='', phone='', email='')


@pytest.fixture
def record(patient):
    with e.db.connection_context():
        return e.Record.create(patient=patient, author=e.Doctor.get(email='doctor@example.test'),
            title='Echo', sort='исследование', contents='Before', data='{}', html='<p>Before</p>',
            recorddate=e.dt.now(), created=e.dt.now(), modified=e.dt.now())
