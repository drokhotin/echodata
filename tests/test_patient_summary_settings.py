import json

from conftest import e, login


def test_admin_manages_fields_without_losing_values_or_versions(client, patient):
    settings_path = '/admin/patient-summary'
    summary_path = f'/patient/{patient.id}/summary'
    token = login(client)
    admin = e.app.test_client()
    admin_token = login(admin, 'admin@example.test')
    assert settings_path in admin.get('/config').text
    assert settings_path not in client.get('/config').text
    assert client.get(settings_path).status_code == 403
    create = {'action': 'add', 'schema_version': 0, 'label': 'Важное ограничение', 'kind': 'text'}
    assert client.post(settings_path, data=dict(create, csrf_token=token)).status_code == 403
    assert admin.post(settings_path, data=create).status_code == 400
    assert admin.post(settings_path, data=dict(create, csrf_token=admin_token)).status_code == 302
    assert admin.post(settings_path, data=dict(create, csrf_token=admin_token)).status_code == 409
    fields, setting = e.patient_summary_schema()
    key = fields[-1]['key']
    assert key in client.get(summary_path).text
    assert client.post(summary_path, data={'csrf_token': token, 'revision': 0,
                                          'schema_version': setting.version, key: 'Реакция на латекс'}).status_code == 302
    assert f'/patient/{patient.id}"' in client.post('/patients', data={
        'csrf_token': token, 'summary_query': 'ЛАТЕКС', 'summary_field': key}).text

    rename_and_hide = {f"label_{field['key']}": field['label'] for field in fields}
    rename_and_hide.update({'csrf_token': admin_token, 'action': 'save', 'schema_version': 1,
                            f'label_{key}': 'Материалы', 'active': [field['key'] for field in fields[:-1]]})
    assert admin.post(settings_path, data=rename_and_hide).status_code == 302
    assert f'name="{key}"' not in client.get(summary_path).text
    assert f'value="{key}"' not in client.get('/patients').text

    stale = {'csrf_token': token, 'revision': 1, 'schema_version': 1, key: 'Подмена', 'allergies': 'Черновик'}
    response = client.post(summary_path, data=stale)
    assert response.status_code == 409
    assert 'Настройки полей изменились' in response.text and 'Черновик' in response.text
    assert 'name="schema_version" value="1"' in response.text
    stale.update(schema_version=2, allergies='Новые сведения')
    assert client.post(summary_path, data=stale).status_code == 302
    record = e.patient_summary_records(patient.id).get()
    assert json.loads(record.data)[key] == 'Реакция на латекс'
    assert json.loads(record.versions.get().data)[key] == 'Реакция на латекс'
    assert 'Реакция на латекс' in client.get(summary_path).text
    assert f'/patient/{patient.id}"' not in client.post('/patients', data={
        'csrf_token': token, 'summary_query': 'латекс'}).text

    rename_and_hide['active'].append(key)
    rename_and_hide['schema_version'] = 2
    assert admin.post(settings_path, data=rename_and_hide).status_code == 302
    restored = client.get(summary_path).text
    assert f'name="{key}"' in restored and 'Материалы' in restored
    assert 'Реакция на латекс</textarea>' in restored
    assert f'/patient/{patient.id}"' in client.post('/patients', data={
        'csrf_token': token, 'summary_query': 'латекс', 'summary_field': key}).text


def test_search_uses_current_active_summaries_and_matches_dates_and_doctors(client, patient):
    doctor = e.Doctor.get(email='doctor@example.test')
    e.Doctor.update(name='Пётр', surname='Сергеев').where(e.Doctor.id == doctor.id).execute()
    token = login(client)
    path = f'/patient/{patient.id}/summary'
    values = {'csrf_token': token, 'revision': 0, 'allergies': 'Аллергия на пыль',
              'next_visit': '2027-01-03', 'doctor': doctor.id}
    assert client.post(path, data=values).status_code == 302
    values.update(revision=1, allergies='Аллергия на латекс', notes='Контроль')
    assert client.post(path, data=values).status_code == 302
    expected_link = f'/patient/{patient.id}"'

    def search(query, field='', **filters):
        response = client.post('/patients', data=dict(filters, csrf_token=token, summary_query=query, summary_field=field))
        assert response.status_code == 200 and response.request.query_string == b''
        return expected_link in response.text

    assert search('ЛАТЕКС')
    assert not search('пыль')
    assert not search('латекс', field='notes')
    assert search('Контроль', field='notes', surname=patient.surname)
    assert not search('Контроль', field='notes', surname='Другая фамилия')
    assert search('03.01.2027', field='next_visit')
    assert search('2027-01-03')
    assert search('СЕРГЕЕВ', field='doctor_id')
    assert client.get('/patients?surname=Иванов').status_code == 200
    e.Patient.update(status=e.Patient.ARCHIVED).where(e.Patient.id == patient.id).execute()
    assert not search('латекс')
