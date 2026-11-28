import json
import pandas as pd
from conftest import e, login, csrf_token
import dicom_mapping as mapping


def setup_form(patient):
    with e.db.connection_context():
        doctor=e.Doctor.get(email='doctor@example.test')
        form=e.TemplateForm.create(title='Echo', description='', sort='исследование', xlsx_file='', comments='',
             template_html='<form method="post"><input name="RA_AREA" value="{{ echo.RA_AREA }}"></form>',
             template_print='<p>{{ echo.RA_AREA }}</p>', created=e.dt.now(), modified=e.dt.now(), author=doctor)
        e.Configs.create(author=doctor,label='dicom_conversion_table',data='{"filename":"test.xlsx"}',date=e.dt.now())
        return form


def test_latin_name_can_be_confirmed_for_cyrillic_patient(client,patient,monkeypatch):
    form=setup_form(patient)
    login(client)
    monkeypatch.setattr(e,'retrieve_comprehensive_srs',lambda **kwargs:[{
        'patient_name':'Ivanov^Ivan^Ivanovich','patient_birth_date':'19600102','patient_sex':'M',
        'study_date':'20260101','content':{'observations':[]}}])
    monkeypatch.setattr(e,'unique_decode',lambda observations:[{'Value':41.78}])
    monkeypatch.setattr(e,'dicom_to_echo',lambda *a,**k:({'RA_AREA':41.8,'_PATIENT_NAME':'Ivanov^Ivan^Ivanovich'}, {'RA_AREA':{'value':41.8}}))
    path=f'/prefilltemplateform/{form.id}/{patient.id}/0'
    response=client.get(path+'?UUID=1.2.3')
    assert response.status_code==200
    assert 'Ivanov' in response.get_data(as_text=True) and 'Иванов' in response.get_data(as_text=True)
    with client.session_transaction() as session:
        assert 'echo_data' not in session
        assert 'Ivanov' not in str(dict(session))
    with e.db.connection_context():
        draft=e.PrefillDraft.get()
    token=csrf_token(client)
    assert client.post(path,data={'csrf_token':token,'draft':draft.token}).status_code==400
    result=client.post(path,data={'csrf_token':token,'draft':draft.token,'confirm_patient':'yes'})
    assert result.status_code==302
    result=client.get(result.location)
    assert result.status_code==200 and '41.8' in result.get_data(as_text=True)
    with e.db.connection_context():
        assert e.PrefillDraft.select().count()==0


def test_prefill_cannot_cross_patient_boundary(client,patient):
    form=setup_form(patient)
    login(client)
    with e.db.connection_context():
        other=e.Patient.create(name='Other',surname='Other',fathername='',dob=e.dt(1970,1,1),sex='',address='',phone='',email='')
        draft=e.PrefillDraft.create(token='test-token',author=e.Doctor.get(email='doctor@example.test'),patient=patient,template=form,payload='{"RA_AREA":41.8}')
    with client.session_transaction() as session:
        session['prefill_token']=draft.token
    assert client.get(f'/filltemplateform/{form.id}/{other.id}/0').status_code==409


def test_existing_record_cannot_be_rendered_as_other_patient(client,patient,record):
    form=setup_form(patient)
    login(client)
    with e.db.connection_context():
        other=e.Patient.create(name='Other',surname='Other',fathername='',dob=e.dt(1970,1,1),sex='',address='',phone='',email='')
    assert client.get(f'/filltemplateform/{form.id}/{other.id}/{record.id}').status_code==404


def test_failed_form_render_rolls_back_new_record(client,patient):
    form=setup_form(patient)
    token=login(client)
    with e.db.connection_context():
        e.TemplateForm.update(template_print='{{ 1 / 0 }}').where(e.TemplateForm.id==form.id).execute()
    e.app.config['PROPAGATE_EXCEPTIONS']=False
    try:
        response=client.post(f'/filltemplateform/{form.id}/{patient.id}/0',data={
            'csrf_token':token,'_date':'2026-01-01','_time':'12:00','RA_AREA':'41.8'})
        assert response.status_code==500
        with e.db.connection_context(): assert e.Record.select().count()==0
    finally:
        e.app.config['PROPAGATE_EXCEPTIONS']=None
