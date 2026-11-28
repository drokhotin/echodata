import io
from pathlib import Path
import pytest
from conftest import e, login


@pytest.mark.parametrize('filename,status', [('consultation.txt',302), ('unsupported.exe',400)])
def test_first_consultation_save_includes_attachment(client, patient, filename, status):
    token = login(client)
    author = e.Doctor.get(email='doctor@example.test')
    template = e.Template.create(title='Consultation', sort='консультация', contents='$RTE',
        comments='', created=e.dt.now(), modified=e.dt.now(), author=author)
    path = f'/filltemplate/{template.id}/{patient.id}'
    page = client.get(path).get_data(as_text=True)
    assert 'multipart/form-data' in page and 'Прикрепить файл</button>' in page
    response = client.post(path, data={'csrf_token':token, 'contents':'<b>Consultation</b>',
        'record_date':'2026-11-28','record_time':'15:30',
        'file':(io.BytesIO(b'Synthetic attachment'),filename)})
    assert response.status_code == status
    if status == 400:
        assert e.Record.select().count() == 0
        assert e.Attachment.select().count() == 0
        return
    record = e.Record.get()
    attachment = e.Attachment.get(record=record)
    assert record.html == '<b>Consultation</b>'
    assert (Path(e.app.config['UPLOAD_FOLDER']) / attachment.filename).read_bytes() == b'Synthetic attachment'
    download = client.get(f'/loadattachment/{attachment.id}?m=attach')
    assert download.status_code == 200 and download.data == b'Synthetic attachment'
    assert e.Record.select().count() == 1


def test_existing_record_can_add_attachment_with_button(client, record):
    token = login(client)
    path = f'/record/{record.id}?m=html'
    assert 'Прикрепить файл</button>' in client.get(path).get_data(as_text=True)
    response = client.post(path, data={'csrf_token':token, 'contents':'<b>Edited</b>',
        'title':record.title,'sort':record.sort, 'record_date':'2026-11-28','record_time':'15:30',
        'file':(io.BytesIO(b'Additional attachment'),'additional.txt')})
    assert response.status_code == 200
    assert e.Attachment.select().where(e.Attachment.record == record).count() == 1
    assert e.Record.get_by_id(record.id).html == '<b>Edited</b>'
