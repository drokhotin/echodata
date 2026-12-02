import json

from conftest import e, login


def test_record_removal_checks_owner_and_creation_age_and_preserves_data(client, record):
    token = login(client)
    endpoint = f'/record/{record.id}/remove'
    assert endpoint in client.get(f'/record/{record.id}').text
    assert client.get(endpoint).status_code == 405
    assert client.post(endpoint).status_code == 400
    e.Record.update(created=e.dt.now() - e.tdelta(hours=6), recorddate=e.dt.now()).where(e.Record.id == record.id).execute()
    assert client.post(endpoint, data={'csrf_token': token}).status_code == 403
    assert endpoint not in client.get(f'/record/{record.id}').text
    attachment = e.Attachment.create(filename='example.txt', extension='txt', record=record)

    admin = e.app.test_client()
    admin_token = login(admin, 'admin@example.test')
    assert admin.post(endpoint, data={'csrf_token': admin_token}).status_code == 302
    archived = e.Record.get_by_id(record.id)
    assert not archived.active and archived.contents == record.contents
    assert e.Attachment.get_by_id(attachment.id).record_id == archived.id
    assert client.get(f'/record/{record.id}').status_code == 404
    assert client.get(f'/recordprint/{record.id}').status_code == 404
    assert client.get(f'/version/{record.id}').status_code == 404
    assert client.get(f'/loadattachment/{attachment.id}').status_code == 404
    assert f'rline{record.id}' not in client.get(f'/records/{record.patient_id}').text
    e.Record.update(active=True).where(e.Record.id == record.id).execute()
    assert f'rline{record.id}' in client.get(f'/records/{record.patient_id}').text


def test_regular_user_can_remove_recent_own_record_but_not_another_users(client, record):
    token = login(client)
    admin = e.Doctor.get(email='admin@example.test')
    e.Record.update(author=admin).where(e.Record.id == record.id).execute()
    endpoint = f'/record/{record.id}/remove'
    assert client.post(endpoint, data={'csrf_token': token}).status_code == 403
    e.Record.update(author=record.author_id, recorddate=e.dt(2020, 1, 1)).where(e.Record.id == record.id).execute()
    assert client.post(endpoint, data={'csrf_token': token}).status_code == 302
    assert not e.Record.get_by_id(record.id).active


def test_template_owners_can_archive_both_types_and_old_excel_reports_still_open(client, patient, record):
    author = e.Doctor.get(email='doctor@example.test')
    now = e.dt.now()
    legacy = e.Template.create(title='Legacy-archive', sort='консультация', contents='$RTE',
                               comments='', created=now, modified=now, author=author)
    excel = e.TemplateForm.create(title='Excel-archive', sort='исследование', description='',
                                  template_html='{% extends "record_form.html" %}', template_print='',
                                  xlsx_file='', comments='', created=now, modified=now, author=author)
    token = login(client)
    admin = e.app.test_client()
    admin_token = login(admin, 'admin@example.test')
    for kind, item in [('templates', legacy), ('templateforms', excel)]:
        path = f'/{kind}/{item.id}/remove'
        assert path in client.get(f'/{kind}').text
        assert path not in admin.get(f'/{kind}').text
        assert admin.post(path, data={'csrf_token': admin_token}).status_code == 403
        assert client.post(path, data={'csrf_token': token}).status_code == 302
        assert not type(item).get_by_id(item.id).active
        assert item.title not in client.get(f'/{kind}').text

    assert client.get(f'/filltemplate/{legacy.id}/{patient.id}').status_code == 404
    assert client.get(f'/filltemplateform/{excel.id}/{patient.id}/0').status_code == 404
    e.Record.update(data=json.dumps({'_templateform_id': excel.id})).where(e.Record.id == record.id).execute()
    old_form = client.get(f'/filltemplateform/{excel.id}/{patient.id}/{record.id}')
    assert old_form.status_code == 200 and f'/record/{record.id}/remove' in old_form.text


def test_patient_summary_is_shared_and_keeps_version_history(client, patient):
    doctor = e.Doctor.get(email='doctor@example.test')
    admin = e.Doctor.get(email='admin@example.test')
    e.Doctor.update(name='Первый врач').where(e.Doctor.id == doctor.id).execute()
    e.Doctor.update(name='Второй врач').where(e.Doctor.id == admin.id).execute()
    e.Patient.update(comments='Старый комментарий').where(e.Patient.id == patient.id).execute()
    path = f'/patient/{patient.id}/summary'
    assert client.get(path).status_code == 302
    token = login(client)
    other = e.app.test_client()
    other_token = login(other, admin.email)
    assert path in client.get(f'/patient/{patient.id}').text
    first = {'csrf_token': token, 'revision': 0, 'allergies': 'Тестовая аллергия',
             'next_visit': '2027-01-03', 'doctor': doctor.id}
    assert client.post(path, data=first).status_code == 302
    page = other.get(path).text
    assert 'Тестовая аллергия' in page and '2027-01-03' in page
    assert 'История правок' not in page
    assert other.post(path, data={'csrf_token': other_token, 'revision': 0, 'allergies': 'Устаревший текст'}).status_code == 409
    second = {'csrf_token': other_token, 'revision': 1, 'allergies': 'Обновлённые сведения'}
    assert other.post(path, data=second).status_code == 302
    second['revision'] = 2
    assert other.post(path, data=second).status_code == 302  # Re-saving the same values creates no version.

    page = client.get(path).text
    for value in ('Обновлённые сведения', 'История правок (1)', 'Версия 1', 'Первый врач',
                  'Второй врач', 'Тестовая аллергия', '2027-01-03'):
        assert value in page
    rows = e.Record.select().where(e.Record.patient == patient)
    assert rows.count() == 1
    summary = rows.get()
    assert summary.title == 'Общие сведения' and summary.sort == e.PATIENT_SUMMARY_SORT
    assert not summary.active and summary.author_id == admin.id and summary.version == 2
    values = json.loads(summary.data)
    assert values['doctor_id'] is None and values['next_visit'] == ''
    archived = summary.versions.get()
    assert not archived.active and archived.version == 1 and archived.modified <= summary.modified
    assert json.loads(archived.data) == {'allergies': 'Тестовая аллергия', 'diagnoses': '', 'medications': '',
                                         'notes': '', 'next_visit': '2027-01-03', 'doctor_id': doctor.id,
                                         '_editor': 'Первый врач'}
    assert e.Patient.get_by_id(patient.id).comments == 'Старый комментарий'
    assert not e.Configs.select().where(e.Configs.label == f'patient_summary:{patient.id}').exists()
    assert 'Общие сведения' not in client.get(f'/records/{patient.id}').text
    assert other.get(f'/version/{summary.id}').status_code == 404
    assert other.get(f'/record/{summary.id}').status_code == 404
    e.Record.update(active=True).where(e.Record.id == summary.id).execute()
    assert 'Общие сведения' not in client.get(f'/records/{patient.id}').text
    assert other.post(f'/record/{summary.id}/remove', data={'csrf_token': other_token}).status_code == 404


def test_legacy_patient_summary_moves_to_record_once(app, patient):
    doctor = e.Doctor.get(email='doctor@example.test')
    saved_at = e.dt(2026, 12, 2, 9, 15)
    values = {'allergies': 'Тестовая аллергия', 'doctor_id': doctor.id, 'next_visit': '2027-01-03'}
    config = e.Configs.create(label=f'patient_summary:{patient.id}', author=doctor,
                              data=json.dumps(values), date=saved_at, version=3)
    e.migrate_patient_summaries()
    e.migrate_patient_summaries()
    records = e.patient_summary_records(patient.id)
    assert records.count() == 1
    summary = records.get()
    assert json.loads(summary.data) == values
    assert not summary.active and summary.version == 3
    assert summary.modified == saved_at and summary.author_id == doctor.id
    assert e.Configs.get_by_id(config.id).label == f'migrated_patient_summary:{patient.id}'


def test_regular_record_cannot_use_reserved_summary_type(client, record):
    token = login(client)
    response = client.post(f'/record/{record.id}?m=html', data={
        'csrf_token': token, 'title': 'Ordinary', 'sort': e.PATIENT_SUMMARY_SORT.upper(),
        'contents': 'Text', 'record_date': '2026-12-02', 'record_time': '11:00',
    })
    assert response.status_code == 400
    assert e.Record.get_by_id(record.id).sort == record.sort
