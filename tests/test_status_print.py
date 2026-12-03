import json
from html import unescape

from conftest import e, login


def test_saved_status_renders_template_sections_as_headings(client, record):
    patient = record.patient
    doctor = e.Doctor.get(email='doctor@example.test')
    now = e.dt.now()
    assessment = 'A — Оценка состояния: "контроль" < 5'
    plan = 'P — План'
    template = e.Template.create(
        title='SOAP', sort='клиника', contents=f'{{{assessment}\n$4\n{{small}} {plan}\n$4',
        comments='', created=now, modified=now, author=doctor)
    ward = e.Ward.create(title='Отделение', description='', template=template, locations='101 1')
    saved_data = json.dumps({
        'fields': 'item0|item1|item2|item3', 'datafields': '',
        'item0': '{' + assessment, 'item1': 'Текст оценки',
        'item2': '{small} ' + plan, 'item3': 'Текст плана',
        '_status_complete': True,
    })
    status = e.Status.create(
        ward=ward, patient=patient, admission=now, discharge=now, followup=now,
        status='admitted', data=saved_data, template=template.contents,
        datemodified=now, whomodified=doctor, whoincharge=doctor, location='101-1')
    login(client)

    reopened = client.get(f'/status/{status.id}')
    assert reopened.status_code == 200
    assert '<h3><a name="tit1">A — Оценка состояния: &quot;контроль&quot; &lt; 5</a></h3>' in reopened.text
    small_plan = '<h3 class="status-heading-small">P — План</h3>'
    assert '<h3 class="status-heading-small"><a name="tit2">P — План</a></h3>' in reopened.text
    assert '/static/css/status-headings.css' in reopened.text

    printed = client.get(f'/printstatus/{status.id}')
    assert printed.status_code == 200
    assert f'<h3>{assessment}</h3>' in unescape(printed.text)
    assert '/static/css/status-headings.css' in printed.text
    assert small_plan in printed.text
    assert printed.text.index('Текст оценки') < printed.text.index(small_plan)
    assert '<p>Текст плана</p>' in printed.text
    assert '<h3>' not in e.templatedata_to_record(saved_data)['contents']

    config = e.Config.get(e.Config.default)
    config.hospital = 'Название клиники для печати'
    config.ward = 'Название подразделения для печати'
    config.footer = '<p>Нижний колонтитул</p>'
    config.save(only=[e.Config.hospital, e.Config.ward, e.Config.footer])
    prescriptions = client.get(f'/wardprintrx/{ward.id}')
    assert prescriptions.status_code == 200 and patient.surname in prescriptions.text
    assert config.hospital not in prescriptions.text and config.ward not in prescriptions.text
    assert config.footer in prescriptions.text

    config.head = '<p>Настраиваемая шапка</p>'
    config.save(only=[e.Config.head])
    assert config.head not in client.get(f'/wardprintrx/{ward.id}').text
    ward_diary = client.get(f'/printstatus/{status.id}').text
    assert config.head not in ward_diary
    assert config.hospital not in ward_diary
    assert config.footer in ward_diary
    assert config.head in client.get(f'/recordprint/{record.id}').text


def test_status_completion_adds_patient_records_and_draft_saves_do_not(client, patient):
    doctor = e.Doctor.get(email='doctor@example.test')
    now = e.dt.now()
    template = e.Template.create(
        title='SOAP', sort='клиника', contents='{large} A — Оценка состояния\n!Оценка|||||\n$4',
        comments='', created=now, modified=now, author=doctor)
    ward = e.Ward.create(title='Отделение', description='', template=template, locations='101 1')
    status = e.Status.create(
        ward=ward, patient=patient, admission=now, discharge=now, followup=now,
        status='admitted', data='', template=template.contents,
        datemodified=now, whomodified=doctor, whoincharge=doctor, location='101-1')
    token = login(client)
    path = f'/status/{status.id}'
    records = e.Record.select().where((e.Record.patient == patient) & (e.Record.sort == 'статус'))

    def submit(action, note):
        response = client.post(path, data={
            'csrf_token': token, 'action': action, 'room': '101', '101bed': '1',
            'fields': 'item0|item1', 'item0': '{large} A — Оценка состояния', 'item1': note,
            'datafields': 'data1', 'data1': '!Оценка|||||',
        }, follow_redirects=True)
        assert response.status_code == 200
        assert note in response.text
        return response

    submit('save', 'Первый черновик')
    assert not records.exists()
    assert client.get(f'/printstatus/{status.id}').status_code == 409

    completed = submit('complete', 'Первая завершённая запись')
    first = records.get()
    assert f'updateRecordList({first.id}, true)' in completed.text
    large_assessment = '<h3 class="status-heading-large">A — Оценка состояния</h3>'
    assert large_assessment in first.html
    assert '{large}' not in first.contents
    for endpoint in ('record', 'recordprint'):
        saved_report = client.get(f'/{endpoint}/{first.id}')
        assert saved_report.status_code == 200
        assert large_assessment in saved_report.text
        assert '/static/css/status-headings.css' in saved_report.text
    assert e.Datarecord.get(record=first).text == 'Первая завершённая запись'
    assert 'Первая завершённая запись' in client.get(f'/printstatus/{status.id}').text
    assert client.get(completed.request.path, query_string={'saved': 'complete'}).status_code == 200
    assert records.count() == 1

    submit('save', 'Следующий черновик')
    assert records.count() == 1
    assert 'Следующий черновик' not in records.get().html
    assert 'Первая завершённая запись' in client.get(f'/recordprint/{first.id}').text
    submit('complete', 'Вторая завершённая запись')
    second = records.where(e.Record.id != first.id).get()
    assert records.count() == 2
    assert e.Status.select().where(e.Status.patient == patient).count() == 1
    assert 'Первая завершённая запись' in records.where(e.Record.id == first.id).get().html
    assert 'Вторая завершённая запись' in second.html
    listed = client.get(f'/records/{patient.id}').text
    assert listed.index(f'id="rline{second.id}"') < listed.index(f'id="rline{first.id}"')
