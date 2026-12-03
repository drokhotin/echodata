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


def test_summary_editor_height_and_formatted_therapy_survive_history_and_print(client, patient):
    summary = f'/patient/{patient.id}/summary'
    print_path = f'{summary}/prescriptions'
    settings = '/admin/patient-summary'
    assert client.get(print_path).status_code == 302
    token = login(client)
    assert client.get(print_path).status_code == 404
    assert 'Распечатать назначения' in client.get(summary).text

    fields, _ = e.patient_summary_schema()
    admin = e.app.test_client()
    admin_token = login(admin, 'admin@example.test')
    preferences = {f"label_{field['key']}": field['label'] for field in fields}
    preferences.update(action='save', csrf_token=admin_token, schema_version=0,
                       active=[field['key'] for field in fields], rich=['medications', 'notes'])
    assert admin.post(settings, data=dict(preferences, rows_medications='32')).status_code == 400
    assert admin.post(settings, data=dict(preferences, rows_medications='8', rows_notes='4')).status_code == 302
    page = client.get(summary).text
    assert 'rows="8"' in page and 'rows="4"' in page and 'data-summary-rich=' in page
    assert 'scripts/patient-summary.js' in page

    saved = {'csrf_token': token, 'schema_version': 1, 'revision': 0, 'summary_rich': ['medications', 'notes'],
             'medications': '<p>Тестовая <b>терапия</b></p><img src="local.png" onerror="ignored()">',
             'notes': '<i>Только для карточки</i>', 'allergies': 'Другие общие сведения'}
    assert client.post(summary, data=saved).status_code == 302
    chart = client.get(summary).text
    assert print_path in chart and '&lt;b&gt;терапия&lt;/b&gt;' in chart and 'onerror' not in chart
    response = client.get(print_path)
    assert response.status_code == 200 and '<h1>Иванов Иван Иванович</h1>' in response.text
    assert '<b>терапия</b>' in response.text and '18pt' in response.text
    assert 'Только для карточки' not in response.text and 'Другие общие сведения' not in response.text
    assert 'onerror' not in response.text
    matches = client.post('/patients', data={'csrf_token': token, 'summary_query': 'ТЕСТОВАЯ ТЕРАПИЯ',
                                            'summary_field': 'medications'})
    assert f'/patient/{patient.id}"' in matches.text

    saved.update(revision=1, medications='<div>Вторая терапия</div>')
    assert client.post(summary, data=saved).status_code == 302
    assert '<b>терапия</b>' in client.get(summary).text
    assert '<b>терапия</b>' not in client.get(print_path).text
    assert 'Вторая терапия' in client.get(print_path).text

    preferences.update(schema_version=1, rich=['notes'], rows_medications='8', rows_notes='4')
    assert admin.post(settings, data=preferences).status_code == 302
    assert client.post(summary, data=dict(saved, schema_version=2, revision=2, summary_rich=['notes'],
                                          medications='Вторая терапия')).status_code == 302
    record = e.patient_summary_records(patient.id).get()
    assert record.version == 2  # A plain editor opened on formatted text does not discard its formatting.
    assert json.loads(record.data)['medications'] == {'html': '<div>Вторая терапия</div>'}


def test_next_visit_presets_use_calendar_months(client, patient, monkeypatch):
    login(client)

    class FrozenDateTime(e.dt):
        @classmethod
        def now(cls, tz=None):
            return cls(2024, 1, 31, 12, 0)

    monkeypatch.setattr(e, 'dt', FrozenDateTime)
    page = client.get(f'/patient/{patient.id}/summary').text
    for label, date in (('Через месяц', '2024-02-29'), ('Через 3 месяца', '2024-04-30'),
                        ('Через полгода', '2024-07-31'), ('Через год', '2025-01-31')):
        assert f'data-visit-date="{date}">{label}</button>' in page
