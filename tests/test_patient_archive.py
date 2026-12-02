from conftest import e, login


def test_patient_name_corrections_require_admin_but_other_fields_are_editable(client, patient):
    path = f'/editpatient/{patient.id}'
    token = login(client)
    page = client.get(path).text
    for field in ('surname', 'name', 'fathername'):
        assert f'id="patient-{field}" type="text" readonly' in page
    details = {
        'record_date': '1961-03-04', 'sex': 'ж', 'address': 'Адрес', 'phone': '123',
        'email': 'new@example.test', 'comments': 'Другие сведения',
    }
    forged = client.post(path, data=dict(details, csrf_token=token, surname='Новая фамилия'))
    assert forged.status_code == 403
    assert client.post(path, data=dict(details, csrf_token=token)).status_code == 200
    saved = e.Patient.get_by_id(patient.id)
    assert (saved.surname, saved.name, saved.fathername) == (patient.surname, patient.name, patient.fathername)
    assert saved.dob == e.dt(1961, 3, 4)
    assert (saved.sex, saved.address, saved.phone, saved.email, saved.comments) == (
        'ж', 'Адрес', '123', 'new@example.test', 'Другие сведения')

    admin = e.app.test_client()
    admin_token = login(admin, 'admin@example.test')
    assert 'id="patient-surname" type="text" name="surname"' in admin.get(path).text
    corrected = dict(details, surname='Петров', name='Пётр', fathername='Петрович', csrf_token=admin_token)
    assert admin.post(path, data=corrected).status_code == 200
    saved = e.Patient.get_by_id(patient.id)
    assert (saved.surname, saved.name, saved.fathername) == ('Петров', 'Пётр', 'Петрович')


def test_admin_archives_and_restores_patient_without_removing_related_data(client, record, tmp_path, monkeypatch):
    patient = record.patient
    doctor = record.author
    now = e.dt.now()
    template = e.Template.create(title='Статус', sort='отделение', contents='$1',
                                 comments='', created=now, modified=now, author=doctor)
    ward = e.Ward.create(title='Отделение', description='', template=template, locations='101 1')
    admission = e.Status.create(
        ward=ward, patient=patient, admission=now, discharge=now, followup=now, status='admitted', data='{}',
        template=template.contents, datemodified=now, whomodified=doctor, whoincharge=doctor, location='101-1')
    attachment = e.Attachment.create(filename='note.txt', extension='txt', record=record)
    (tmp_path / attachment.filename).write_text('Saved file')
    monkeypatch.setitem(e.app.config, 'UPLOAD_FOLDER', str(tmp_path))

    token = login(client)
    admin = e.app.test_client()
    admin_token = login(admin, 'admin@example.test')
    archive_path = f'/admin/patients/{patient.id}/archive'
    restore_path = f'/admin/patients/{patient.id}/restore'
    assert '/admin/patients' not in client.get('/config').text
    assert '/admin/patients' in admin.get('/config').text
    assert client.get('/admin/patients').status_code == 403
    assert client.get(archive_path).status_code == 403
    assert client.post(archive_path, data={'csrf_token': token, 'confirm': 'archive'}).status_code == 403
    assert archive_path in admin.get('/admin/patients?view=active').text
    confirmation = admin.get(archive_path)
    assert confirmation.status_code == 200
    assert patient.surname in confirmation.text
    assert 'открытая госпитализация' in confirmation.text
    assert admin.post(archive_path, data={'confirm': 'archive'}).status_code == 400
    assert admin.post(archive_path, data={'csrf_token': admin_token}).status_code == 400
    assert e.Patient.get_by_id(patient.id).status == e.Patient.ACTIVE

    assert admin.post(archive_path, data={'csrf_token': admin_token, 'confirm': 'archive'}).status_code == 302
    assert e.Patient.get_by_id(patient.id).status == e.Patient.ARCHIVED
    assert e.Record.get_by_id(record.id).active
    assert e.Status.get_by_id(admission.id).status == 'admitted'
    assert e.Attachment.get_by_id(attachment.id).filename == attachment.filename
    assert patient.surname not in client.get('/patients', query_string={'surname': patient.surname[:2]}).text
    assert patient.surname not in client.get(f'/wardpatients/{ward.id}').text
    assert patient.surname not in client.post('/search', data={'csrf_token': token}).text
    for path in (f'/patient/{patient.id}', f'/editpatient/{patient.id}', f'/patient/{patient.id}/summary',
                 f'/record/{record.id}', f'/recordprint/{record.id}', f'/status/{admission.id}',
                 f'/loadattachment/{attachment.id}', f'/uploads/{attachment.filename}'):
        assert client.get(path).status_code == 404
    assert client.post(restore_path, data={'csrf_token': token, 'confirm': 'restore'}).status_code == 403
    assert restore_path in admin.get('/admin/patients').text
    assert admin.get(restore_path).status_code == 200
    assert e.Patient.get_by_id(patient.id).status == e.Patient.ARCHIVED
    assert admin.post(archive_path, data={'csrf_token': admin_token, 'confirm': 'archive'}).status_code == 409

    assert admin.post(restore_path, data={'csrf_token': admin_token, 'confirm': 'restore'}).status_code == 302
    assert e.Patient.get_by_id(patient.id).status == e.Patient.ACTIVE
    assert patient.surname in client.get('/patients').text
    assert patient.surname in client.get(f'/wardpatients/{ward.id}').text
    assert patient.surname in client.post('/search', data={'csrf_token': token}).text
    assert client.get(f'/record/{record.id}').status_code == 200
    assert client.get(f'/loadattachment/{attachment.id}').text == 'Saved file'
