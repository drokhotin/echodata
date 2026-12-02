import json

from conftest import e, login


def test_next_visit_search_uses_current_dates_and_inclusive_open_ranges(client, patient):
    endpoint = '/patients/next-visits'
    assert client.get(endpoint).status_code == 302
    token = login(client)
    assert endpoint in client.get('/patients').text
    page = client.get(endpoint)
    assert page.status_code == 200 and 'Этот месяц' in page.text and 'До сегодня' in page.text

    def add_patient(surname, visit, status=e.Patient.ACTIVE):
        other = e.Patient.create(surname=surname, name='Пётр', fathername='Петрович', dob=patient.dob,
                                 sex='м', address='', phone='', email='', status=status)
        if status == e.Patient.ACTIVE:
            path = f'/patient/{other.id}/summary'
            assert client.post(path, data={'csrf_token': token, 'revision': 0, 'next_visit': visit}).status_code == 302
        else:
            now = e.dt.now()
            e.Record.create(
                patient=other, author=e.Doctor.get(email='doctor@example.test'), title=e.PATIENT_SUMMARY_TITLE,
                sort=e.PATIENT_SUMMARY_SORT, recorddate=now, created=now, modified=now,
                contents='', html='', data=json.dumps({'next_visit': visit}), active=False,
            )
        return other

    early = add_patient('Ранний', '2027-01-03')
    late = add_patient('Поздний', '2027-01-09')
    later = add_patient('Следующий', '2027-02-01')
    archived = add_patient('Архивный', '2027-01-03', e.Patient.ARCHIVED)
    missing = add_patient('Без даты', '')
    path = f'/patient/{patient.id}/summary'
    assert client.post(path, data={'csrf_token': token, 'revision': 0, 'next_visit': '2027-01-06'}).status_code == 302
    assert client.post(path, data={'csrf_token': token, 'revision': 1, 'next_visit': '2027-03-01'}).status_code == 302

    def link(other):
        return f'href="/patient/{other.id}"'

    bounded = client.get(endpoint, query_string={'from': '2027-01-03', 'to': '2027-01-09'})
    assert bounded.status_code == 200
    assert bounded.text.index(link(early)) < bounded.text.index(link(late))
    for other in (patient, later, archived, missing):
        assert link(other) not in bounded.text
    past = client.get(endpoint, query_string={'to': '2027-01-03'})
    assert link(early) in past.text and link(late) not in past.text
    upcoming = client.get(endpoint, query_string={'from': '2027-02-01'})
    assert link(later) in upcoming.text and link(patient) in upcoming.text and link(early) not in upcoming.text
    assert client.get(endpoint, query_string={'from': '2027-02-01', 'to': '2027-01-09'}).status_code == 400
    assert client.get(endpoint, query_string={'to': '2027-02-30'}).status_code == 400

    fields, _ = e.patient_summary_schema()
    for field in fields:
        if field['key'] == 'next_visit':
            field['active'] = False
    e.Configs.create(label=e.PATIENT_SUMMARY_SCHEMA_LABEL, data=json.dumps(fields),
                     date=e.dt.now(), author=e.Doctor.get(email='admin@example.test'))
    assert endpoint not in client.get('/patients').text
    hidden = client.get(endpoint, query_string={'from': '2027-01-03', 'to': '2027-01-09'})
    assert link(early) not in hidden.text and 'скрыто' in hidden.text


def test_markdown_export_uses_search_filters_and_downloads_full_matching_records(client, record):
    patient = record.patient
    token = login(client)
    assert 'name="mds"' in client.get('/search').text
    now = e.dt.now()
    e.Record.update(recorddate=e.dt(2027, 1, 5), contents='контроль',
                    html='<p><strong>Первая запись</strong></p>').where(e.Record.id == record.id).execute()

    def add_record(title, **changes):
        values = dict(author=record.author_id, patient=patient.id, created=now, modified=now,
                      title=title, sort='исследование', recorddate=e.dt(2027, 1, 6), data='{}',
                      contents='контроль', html=f'<p>{title}</p>')
        values.update(changes)
        return e.Record.create(**values)

    add_record('Вторая запись', sort='JSON',
               contents=json.dumps({'value': {'note': 'контроль, вторая запись'}}, ensure_ascii=False),
               html='<p>{{ report.note }}</p>')
    add_record('Исключённая запись', contents='контроль исключить')
    add_record('За пределами дат', recorddate=e.dt(2027, 2, 1))
    add_record('Удалённая запись', active=False)
    add_record('Общие сведения', sort=e.PATIENT_SUMMARY_SORT)
    another = e.Patient.create(surname=patient.surname, name='Пётр', fathername=patient.fathername, dob=patient.dob,
                               sex='м', address='', phone='', email='')
    add_record('Другой пациент', patient=another)
    add_record('Третья запись', contents='контроль, запись без HTML', html='')

    filters = {'csrf_token': token, 'after': '2027-01-01', 'before': '2027-02-01',
               'surname': patient.surname, 'name': patient.name, 'fathername': patient.fathername,
               'words': 'контроль', 'nowords': 'исключить'}
    download = client.post('/search', data=dict(filters, mds='on'), buffered=True)
    assert download.status_code == 200
    assert download.mimetype == 'text/markdown'
    assert download.headers['Content-Disposition'] == 'attachment; filename=records.md'
    assert 'no-store' in download.headers['Cache-Control']
    first = '## [Иванов Иван Иванович, 05.01.2027]\n\n**Первая запись**'
    second = '## [Иванов Иван Иванович, 06.01.2027]\n\nконтроль, вторая запись'
    third = '## [Иванов Иван Иванович, 06.01.2027]\n\nконтроль, запись без HTML'
    assert download.text.startswith(first)
    assert download.text.index(second) < download.text.index(third)
    assert download.text.count('## [') == 3
    for text in ('За пределами дат', 'Удалённая запись', 'Общие сведения', 'Другой пациент', 'Исключённая запись'):
        assert text not in download.text
    csv = client.post('/search', data=dict(filters, csvs='on'))
    assert csv.mimetype == 'text/csv' and 'output.csv' in csv.headers['Content-Disposition']
