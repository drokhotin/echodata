import json
from conftest import e, login


def test_records_show_time_and_sort_by_datetime_with_stable_ties(client, patient):
    login(client)
    author = e.Doctor.get(email='doctor@example.test')
    records = []
    for time in [(15,30), (9,15), (15,30)]:
        records.append(e.Record.create(patient=patient, author=author, title='Test', sort='консультация',
            contents='', html='', data='{}', recorddate=e.dt(2026,11,28,*time),
            created=e.dt.now(), modified=e.dt.now()))
    for suffix in ['', '?sortsin=консультация']:
        page = client.get(f'/records/{patient.id}{suffix}').get_data(as_text=True)
        positions = [page.index(f'id="rline{record.id}"') for record in records]
        assert positions[2] < positions[0] < positions[1]
        assert '28.11.2026<br>15:30' in page and '28.11.2026<br>09:15' in page
    page = client.get(f'/patient/{patient.id}').get_data(as_text=True)
    assert f'src="/record/{records[2].id}"' in page


def test_legacy_consultation_reads_current_date_time_inputs(app):
    record = e.templatedata_to_record(json.dumps({'fields':'item0','datafields':'',
        'item0':'Consultation', 'record_date':'2026-11-28', 'record_time':'09:15'}))
    assert record['recorddate'] == e.dt(2026,11,28,9,15)
