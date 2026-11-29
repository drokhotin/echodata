import json
from pathlib import Path

from conftest import e
from dicom_mapping import load_mapping
from manage import init_db
from seed_defaults import MARKER


def test_defaults_install_and_preserve_user_changes(app):
    init_db(e)
    form = e.TemplateForm.get(title='Эхокардиография')
    consultation = e.Template.get(title='Консультация')
    mapping = e.Configs.get(label='dicom_conversion_table')
    assert consultation.contents == '$RTE'
    assert 'RA_AREA' in form.template_html
    assert (Path(e.app.config['UPLOAD_FOLDER']) / form.xlsx_file).is_file()
    assert len(load_mapping(Path(e.app.config['UPLOAD_FOLDER']) / json.loads(mapping.data)['filename'])) == 325
    form.title = 'My edited default'
    form.active = False
    form.save()
    consultation.delete_instance()
    mapping.data = '{"filename":"custom.xlsx"}'
    mapping.save()
    init_db(e)
    assert e.TemplateForm.select().count() == 1
    assert not e.Template.select().where(e.Template.title == consultation.title).exists()
    assert e.Ward.select().count() == 1
    assert e.Ward.get().template.title == 'Статус SOAP'
    assert e.Configs.get(label='dicom_conversion_table').data == mapping.data
    assert e.Configs.select().where(e.Configs.label == MARKER).count() == 1


def test_defaults_preserve_existing_uploaded_mapping(app):
    e.Configs.create(author=e.Doctor.get(email='admin@example.test'),
                    label='dicom_conversion_table', data='{"filename":"clinic.xlsx"}', date=e.dt.now())
    init_db(e)
    assert json.loads(e.Configs.get(label='dicom_conversion_table').data)['filename'] == 'clinic.xlsx'


def test_bundled_consultation_renamed_in_place(app):
    init_db(e)
    consultation = e.Template.get(title='Консультация')
    e.Template.update(title='Консультация (пустой бланк)').where(e.Template.id == consultation.id).execute()
    init_db(e)
    assert e.Template.get(title='Консультация').id == consultation.id
    assert not e.Template.select().where(e.Template.title == 'Консультация (пустой бланк)').exists()


def test_defaults_wait_for_an_administrator(app):
    e.Doctor.update(privileges='physician').execute()
    init_db(e)
    assert e.Configs.select().where(e.Configs.label == MARKER).count() == 0
    assert e.TemplateForm.select().count() == 0
