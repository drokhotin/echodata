import importlib.util
from pathlib import Path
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
    assert compose['services']['app']['depends_on']['db']['condition']=='service_healthy'
    assert set(compose['volumes'])=={'database','uploads'}


def test_beddays_counts_across_months():
    assert e.beddays(e.dt(2026,1,1),e.dt(2026,2,15))==45


def test_profile_cannot_claim_reserved_admin_email(client):
    token=login(client)
    e.app.config['admins']=['reserved@example.test']
    response=client.post('/profile',data={'csrf_token':token,'email':'reserved@example.test','password':'','password1':'',
        'signature':'','specialty':'','phone':'','name':'Test','surname':'Doctor'})
    assert response.status_code==403
