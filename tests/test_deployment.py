import importlib.util
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import pytest
import yaml
from conftest import e, login


def test_configuration_is_repeatable_and_keeps_secrets(tmp_path):
    spec=importlib.util.spec_from_file_location('configure_script','scripts/configure.py')
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    target=tmp_path/'new-install'
    module.configure(target,'admin@example.test','127.0.0.1')
    originals={p.name:p.read_bytes() for p in (target/'.secrets').iterdir()}
    original_env=(target/'.env').read_bytes()
    module.configure(target,'different@example.test','0.0.0.0')
    assert originals=={p.name:p.read_bytes() for p in (target/'.secrets').iterdir()}
    assert (target/'.env').read_bytes()==original_env
    assert len(set(originals.values()))==4


def test_compose_keeps_database_private_and_data_persistent():
    compose=yaml.safe_load(Path('compose.yaml').read_text())
    assert 'ports' not in compose['services']['db']
    assert compose['services']['app']['read_only'] is True
    assert compose['services']['app']['cap_drop']==['ALL']
    assert compose['services']['app']['environment']['ADMIN_EMAIL'] == '${ADMIN_EMAIL:-}'
    assert compose['services']['app']['depends_on']['db']['condition']=='service_healthy'
    assert set(compose['volumes'])=={'database','uploads'}


def test_startup_checks_schema_and_leaves_existing_data_alone(tmp_path):
    root = Path(__file__).resolve().parents[1]
    launchers = tmp_path / 'bin'
    launchers.mkdir()
    gunicorn = launchers / 'gunicorn'
    gunicorn.write_text("#!/bin/sh\nprintf 'gunicorn started\\n'\n")
    gunicorn.chmod(0o755)
    database = tmp_path / 'startup.sqlite3'
    env = dict(os.environ, DATA_DIR=str(tmp_path), DATABASE_URL=f'sqlite:///{database}',
               ADMIN_EMAIL='first-install@example.test', BOOTSTRAP_ADMIN_PASSWORD='test-install-password-123',
               PATH=os.pathsep.join((str(launchers), str(Path(sys.executable).parent), os.environ['PATH'])))

    def run(*command):
        return subprocess.run(command, cwd=root, env=env, text=True, capture_output=True, timeout=30)

    stopped = run('sh', 'scripts/start.sh')
    assert stopped.returncode == 1 and 'schema is empty' in stopped.stderr
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == []
    email = env.pop('ADMIN_EMAIL')
    missing_admin = run(sys.executable, 'manage.py', 'init-empty-db')
    assert missing_admin.returncode == 1 and 'Set a valid ADMIN_EMAIL' in missing_admin.stderr
    assert run(sys.executable, 'manage.py', 'database-state').stdout == 'empty\n'
    env['ADMIN_EMAIL'] = email
    assert run(sys.executable, 'manage.py', 'init-empty-db').returncode == 0
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE template SET title = 'Консультация (пустой бланк)' WHERE title = 'Консультация'")
    started = run('sh', 'scripts/start.sh')
    assert started.returncode == 0 and started.stdout == 'gunicorn started\n'
    refused = run(sys.executable, 'manage.py', 'init-empty-db')
    assert refused.returncode == 1 and 'requires an empty database' in refused.stderr
    with sqlite3.connect(database) as connection:
        assert connection.execute('SELECT title FROM template WHERE contents = ?', ('$RTE',)).fetchall() == [
            ('Консультация (пустой бланк)',)]
        assert connection.execute('SELECT email FROM doctor').fetchall() == [('first-install@example.test',)]


@pytest.mark.parametrize(('state', 'answer', 'flag', 'initializes', 'starts'), [
    ('ready', '', False, False, True),
    ('ready', '', True, False, True),
    ('empty', '\n', False, False, False),
    ('empty', 'initialize\n', False, True, True),
    ('empty', '', True, True, True),
    ('incomplete', '', True, False, False),
])
def test_installer_initializes_only_empty_databases_with_confirmation(tmp_path, state, answer, flag,
                                                                  initializes, starts):
    root = Path(__file__).resolve().parents[1]
    shutil.copyfile(root / 'install.sh', tmp_path / 'install.sh')
    (tmp_path / '.env').touch()
    docker = tmp_path / 'docker'
    docker.write_text("""#!/bin/sh
printf '%s\n' "$*" >> "$INSTALL_TEST_TRACE"
case "$*" in *database-state) printf '%s\n' "$INSTALL_TEST_STATE";; esac
""")
    docker.chmod(0o755)
    trace = tmp_path / 'trace'
    env = dict(os.environ, PATH=f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
               INSTALL_TEST_TRACE=str(trace), INSTALL_TEST_STATE=state)
    command = ['sh', str(tmp_path / 'install.sh')]
    if flag:
        command.append('--initialize-empty-db')
    result = subprocess.run(command, input=answer, env=env, text=True, capture_output=True, timeout=10)
    actions = trace.read_text()
    assert ('manage.py init-empty-db' in actions) == initializes
    assert ('up -d --no-deps --wait --wait-timeout 240 app' in actions) == starts
    assert (result.returncode == 0) == starts


def test_beddays_counts_across_months():
    assert e.beddays(e.dt(2026,1,1),e.dt(2026,2,15))==45


def test_profile_cannot_claim_reserved_admin_email(client):
    token=login(client)
    e.app.config['admins']=['reserved@example.test']
    response=client.post('/profile',data={'csrf_token':token,'email':'reserved@example.test','password':'','password1':'',
        'signature':'','specialty':'','phone':'','name':'Test','surname':'Doctor'})
    assert response.status_code==403
