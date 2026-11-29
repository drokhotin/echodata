"""Install bundled clinic defaults once, preserving later edits and uploaded mappings."""
import hashlib
import json
from datetime import datetime
from pathlib import Path

from dicom_mapping import load_mapping
from form_from_xlsx import form_from_xlsx
from security import is_admin


MARKER = 'bundled_clinic_defaults_v1'
WARD_MARKER = 'bundled_soap_ward_v1'
DEFAULT_HOSPITAL = 'Больница общего профиля штата Тарусючец'
CONSULTATION_TITLE = 'Консультация'
SOAP_TEMPLATE = """{S — Субъективно: жалобы и анамнез
$4
{O — Объективно: осмотр и результаты обследований
$4
{A — Оценка состояния
$4
{P — План: обследования, лечение и наблюдение
!назначения|||||
$4"""


def install_sample_ward(e, author):
    with e.db.atomic():
        if e.Configs.select().where(e.Configs.label == WARD_MARKER).exists():
            return
        title = 'Терапевтическое отделение'
        if not e.Ward.select().where(e.Ward.title == title).exists():
            now = datetime.now()
            template = e.Template.create(title='Статус SOAP', sort='клиника', contents=SOAP_TEMPLATE,
                comments='', created=now, modified=now, author=author)
            ward = e.Ward.create(title=title, description='Общее терапевтическое отделение',
                template=template, locations='101 1 2\n102 1 2\n103 1 2 3')
            e.Wardprivilege.create(ward=ward, doctor=author, status='chief')
        e.Configs.create(author=author, label=WARD_MARKER, date=datetime.now(), data='{}')


def install_defaults(e):
    # Upgrade only the untouched default created before the rich-text option.
    # A renamed, edited or deleted template remains under the clinic's control.
    if e.Configs.select().where(e.Configs.label == MARKER).exists():
        stock_consultation = (
            (e.Template.title == 'Консультация (пустой бланк)') &
            (e.Template.contents.in_(('$9', '$RTE'))) &
            (e.Template.sort == 'консультация') &
            (e.Template.comments == 'Свободный текст консультации.') &
            (e.Template.version == 1))
        changes = {e.Template.contents: '$RTE'}
        if not e.Template.select().where(e.Template.title == CONSULTATION_TITLE).exists():
            changes[e.Template.title] = CONSULTATION_TITLE
        e.Template.update(changes).where(stock_consultation).execute()
    author = next((d for d in e.Doctor.select().order_by(e.Doctor.id)
                   if d.active and is_admin(e.app, d)), None)
    if author is None:
        return  # No owner yet; retry on the next init-db after creating an admin.
    install_sample_ward(e, author)
    if e.Configs.select().where(e.Configs.label == MARKER).exists():
        return
    assets = Path(__file__).resolve().parent / 'defaults'
    uploads = Path(e.app.config['UPLOAD_FOLDER'])
    uploads.mkdir(parents=True, exist_ok=True)

    def copy_asset(name):
        content = (assets / name).read_bytes()
        filename = hashlib.sha256(content).hexdigest()[:16] + '-' + name
        destination = uploads / filename
        if destination.exists():
            if destination.read_bytes() != content:
                raise ValueError('Bundled default upload differs from its checksum')
        else:
            destination.write_bytes(content)
        return filename

    with e.db.atomic():
        now = datetime.now()
        if not e.Template.select().where(e.Template.title == CONSULTATION_TITLE).exists():
            e.Template.create(title=CONSULTATION_TITLE, sort='консультация',
                contents='$RTE', comments='Свободный текст консультации.',
                created=now, modified=now, author=author)
        if not e.TemplateForm.select().where(e.TemplateForm.title == 'Эхокардиография').exists():
            built = form_from_xlsx(assets / 'echo-form.xlsx', title='',
                                  header='Эхокардиография', description='')
            if built['check'] != 'ok':
                raise ValueError('Invalid bundled form: ' + built['check'])
            e.TemplateForm.create(title='Эхокардиография', description='', sort='исследование',
                xlsx_file=copy_asset('echo-form.xlsx'), template_html=built['html'],
                template_print=built['printable'], comments='Исходная форма из Downloads.',
                created=now, modified=now, author=author)
        if not e.Configs.select().where(e.Configs.label == 'dicom_conversion_table').exists():
            load_mapping(assets / 'dicom-translation.xlsx')
            e.Configs.create(author=author, label='dicom_conversion_table', date=now,
                data=json.dumps({'filename': copy_asset('dicom-translation.xlsx')}))
        e.Configs.create(author=author, label=MARKER, date=now, data='{}')
