#!/usr/bin/python3.5
# -*- coding: utf-8 -*-

from flask import Flask
from dotenv import load_dotenv
import os

from flask import Flask, redirect, render_template, request, url_for,  \
        session, send_from_directory, render_template_string, Response, stream_with_context
from time import sleep
from flask import jsonify, g
import requests
from functools import wraps
from peewee import *
from playhouse.db_url import connect
from playhouse.shortcuts import model_to_dict, dict_to_model

from datetime import date, datetime as dt
from datetime import timedelta as tdelta

import jinja_try_catch ## echodata 4.0
from jinja2 import TemplateError
import babel.dates
from dateutil.relativedelta import relativedelta

from random import choice as randomchoice

import sqlite3 as sqlite

import json

from werkzeug.utils import secure_filename
import bleach
import csv
import re
import html2text, markdown
from html import escape as html_escape
from typing import NamedTuple

from uuid import uuid4
from hashlib import sha256

from flask import abort, flash
from settings import configure, secret
from version import APP_VERSION, APP_TITLE
from security import hash_password, check_password, safe_next, install_security, is_admin
from dicom_mapping import MappingError, load_mapping
from dicom_settings import KEYS as DICOM_SETTING_KEYS, validate_connection
from seed_defaults import DEFAULT_HOSPITAL
from clinical_safety import clean_report_html, render_clinical_template, validate_xlsx_upload, safe_html, js_html

from flask_mail import Mail, Message

# Connects echoview with echodata
from echoconnections import *
# Translation of echo terms to Russian module
from translate import *
# DICOM SR report extraction module
from dicomecho import *

# Template form 4.0 creation module
from form_from_xlsx import form_from_xlsx
import io # for search and csv output




app = Flask(__name__) #, static_folder='static', static_url_path='')
load_dotenv()

from openai import OpenAI
client = None  # Created only when AI is explicitly enabled.


configure(app)
ALLOWED_EXTENSIONS = {'txt', 'pdf', 'doc', 'docx', 'zip', 'png', 'jpg', 'jpeg', 'gif', 'odt', 'xlsx'}
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0
app.config['TEMPLATES_AUTO_RELOAD'] = False
db = connect(app.config['DATABASE_URL'], **({'charset': 'utf8mb4'} if app.config['DATABASE_URL'].startswith('mysql:') else {}))
if isinstance(db, SqliteDatabase):
    db.pragma('foreign_keys', 1, permanent=True)
    db.pragma('journal_mode', 'wal', permanent=True)
app.jinja_env.globals['hasattr'] = hasattr
app.jinja_env.globals.update(app_version=APP_VERSION, app_title=APP_TITLE)

app.config.update(
	MAIL_SERVER=os.getenv("MAIL_SERVER", 'smtp.gmail.com'),
	MAIL_PORT=int(os.getenv("MAIL_PORT", 587)),
	MAIL_USE_TLS=os.getenv("MAIL_USE_TLS", "True").lower()=="true",
	MAIL_USE_SSL=os.getenv("MAIL_USE_SSL", "False").lower()=="true",
	MAIL_USERNAME = os.getenv('MAIL_USER_NAME', ''),
    MAIL_DEFAULT_SENDER = os.getenv('MAIL_DEFAULT_SENDER', ''),
	MAIL_PASSWORD = os.getenv("MAIL_PASSWORD")

	)




    
mail=Mail(app)



@app.before_request
def before_request():
    if request.endpoint == 'static' or request.endpoint is None:
        return
    try:
        db.connect(reuse_if_open=True)
    except OperationalError:
        app.logger.error('Database unavailable')
        abort(503, 'Database unavailable')

@app.after_request
def after_request(response):
    return response

@app.teardown_request
def close_database(error=None):
    if not db.is_closed():
        db.close()

#sslify = SSLify(app)

class MediumTextField(TextField):
    field_type = 'MEDIUMTEXT'

class Doctor(Model):
    name = CharField()
    surname = CharField()
    profession = CharField() # врач, медсестра, технический работник
    specialty = CharField()  #
    signature = TextField()
    ward = CharField()
    email = CharField()
    phone = CharField()
    passwordhash = CharField()
    privileges = CharField()  # admin, physician, nurse
    active = IntegerField(default=1)
# status   (admin, registered, payed)
    class Meta:
        database = db

class Session(Model):
    whose = ForeignKeyField(Doctor, backref='sessions')
    session_id = CharField(default=1)
    beginning = DateTimeField()
    end = DateTimeField()
    ip = CharField()
    status = BooleanField(default=True)
    class Meta:
        database = db


class Patient(Model):
    ACTIVE = 1
    ARCHIVED = 0

    name = CharField()         # имя
    surname = CharField()      # фамилия
    fathername = CharField()   # отчество
    dob = DateTimeField()      # дата рождения
    sex = CharField()          # пол
    address = CharField()      # адрес
    phone = CharField()        # телефон
    email = CharField()        # электронный адрес
    comments = TextField(default='')     # комментарии
    uniqueid = CharField(default='')     # уникальный идентификатор
    status = IntegerField(default=ACTIVE)

    @classmethod
    def active(cls):
        return cls.select().where(cls.status == cls.ACTIVE)

    class Meta:
        database = db

class CurrentStatus(Model):
    patient = ForeignKeyField(Patient, backref='currentstatus')  # к какому пациенту относится
    inpatient = IntegerField(default=0) # в стационаре ли
    ward = CharField()                 # отделение
    alive =  IntegerField(default=1)   # жив ли
    medications = CharField()       # текущие назначения (медикаменты и пр.)
    diagnosis = TextField()         # диагноз
    problemlist = TextField()       # проблемный лист
    doctor = CharField()            # основной врач
    data = TextField()              # поле дополнительных данных (json)
    lastvisit = DateTimeField()     # последний визит
    plannedvisit = DateTimeField()  # время планируемого визита
    comments =  CharField()         # комментарии
    tags =  CharField()         # тэги (AVR, MVR, CABG  и пр.)
    class Meta:
        database = db

PATIENT_SUMMARY_SORT = '__patient_summary__'
PATIENT_SUMMARY_TITLE = 'Общие сведения'


class Record(Model):
    patient = ForeignKeyField(Patient, backref='records')  # пациент к которому относится запись
    title = CharField()     # название
    sort = CharField()      # сорт записи (консультация, выписка, дневник, анализ, исследование, документ)
    contents = MediumTextField()  # основное содержание
    data = TextField()      # данные
    html = TextField()      # html-формат записи
    recorddate = DateTimeField()   # дата к которой относится запись
    created = DateTimeField()   # дата создания в базе
    modified = DateTimeField()  # дата последней версии в базе
    author = ForeignKeyField(Doctor, backref='records')  # создатель записи
    active = BooleanField(default=True)   # активна ли запись (удалена?)
    version = IntegerField(default=1)     # версия (номер)

    @classmethod
    def visible(cls):
        return (cls.active & (cls.sort != PATIENT_SUMMARY_SORT) &
                cls.patient.in_(Patient.active().select(Patient.id)))

    class Meta:
        database = db

class Record_old(Model):   # для хранения старых версий записей
    current = ForeignKeyField(Record, backref='versions')
    title = CharField()     # название
    sort = CharField()      # сорт записи (консультация, выписка, дневник, анализ, исследование, документ)
    contents = MediumTextField()  # основное содержание
    html = TextField()      # html-формат записи
    data = TextField()      # данные
    recorddate = DateTimeField()   # дата к которой относится запись
    created = DateTimeField()   # дата создания в базе
    modified = DateTimeField()  # дата последней версии в базе
    active = BooleanField(default=True)   # активна ли запись (удалена?)
    version = IntegerField(default=1)     # версия (номер)
    class Meta:
        database = db

class Datarecord(Model):
    patient = ForeignKeyField(Patient, backref='datarecords')  # пациент к которому относится запись
    record = ForeignKeyField(Record, backref='datarecords')  # запись, к которой относятся данные
    name = CharField()     # название
    value = FloatField()
    text = TextField()
    low = FloatField()
    high = FloatField()
    units = CharField()
    sample = CharField()
    test = CharField()
    date = DateTimeField()   # дата к которой относится запись
    created = DateTimeField()   # дата создания в базе
    modified = DateTimeField()  # дата последней версии в базе
    author = ForeignKeyField(Doctor, backref='datarecords')  # создатель записи
    active = BooleanField(default=True)   # активна ли запись (удалена?)
    class Meta:
        database = db

class Attachment(Model):     # файлы-приложения (без версий)
    active = BooleanField(default=True)
    extension = CharField() # расширение (pdf, avi  и пр.)
    filename = CharField()
    record = ForeignKeyField(Record, backref='attachments')
    class Meta:
        database = db


class Template(Model):             # шаблоны записей
    active = BooleanField(default=True)
    title = CharField()
    sort = CharField()
    contents = MediumTextField()
    comments = TextField()
    created = DateTimeField()
    modified = DateTimeField()
    version = IntegerField(default=1)
    author = ForeignKeyField(Doctor, backref='templates')
    class Meta:
        database = db

class Template_old(Model):       # шаблоны записей (старые версии)
    active = BooleanField(default=True)
    title = CharField()
    sort = CharField()
    contents = MediumTextField()
    comments = TextField()
    created = DateTimeField()
    modified = DateTimeField()
    version = IntegerField(default=1)
    author = ForeignKeyField(Doctor, backref='templates_old')
    current = ForeignKeyField(Template, backref='versions')
    class Meta:
        database = db

class TemplateForm(Model):       # шаблоны форм (4.0)
    active = BooleanField(default=True)
    title = CharField()
    description = CharField()
    sort = CharField()
    xlsx_file = CharField()
    template_html = MediumTextField()
    template_print = MediumTextField()
    comments = TextField()
    created = DateTimeField()
    modified = DateTimeField()
    version = IntegerField(default=1)
    author = ForeignKeyField(Doctor, backref='templates_form')
    class Meta:
        database = db


class Data(Model):              # единицы хранения данных в записях (data), формат пока не разработан
    abbreviation = CharField()
    json = TextField()
    created = DateTimeField()
    modified = DateTimeField()
    version = IntegerField(default=1)
    author = ForeignKeyField(Doctor, backref='data')
    class Meta:
        database = db

class Data_old(Model):        # единицы хранения данных в записях (data), формат пока не разработан (старые версии)
    abbreviation = CharField()
    json = TextField()
    created = DateTimeField()
    modified = DateTimeField()
    version = IntegerField(default=1)
    current = ForeignKeyField(Data, backref='versions')
    class Meta:
        database = db


class Query(Model):             # запросы для быстрого вставления в текст (формат пока не разработан)
    abbreviation = CharField()
    query = TextField()
    created = DateTimeField()
    modified = DateTimeField()
    version = IntegerField(default=1)
    author = ForeignKeyField(Doctor, backref='queries')
    class Meta:
        database = db

class Query_old(Model):            # запросы (старые версии) для быстрого вставления в текст
    abbreviation = CharField()
    query = TextField()
    created = DateTimeField()
    modified = DateTimeField()
    version = IntegerField(default=1)
    current = ForeignKeyField(Query, backref='versions')
    class Meta:
        database = db

class Ward(Model):
    title = CharField()
    description = TextField()
    template = ForeignKeyField(Template, backref='wards')
    locations = TextField() #  room1 bed1 bed2 bed3) / room2 bed1 bed2 bed3
    active = BooleanField(default=True)
    class Meta:
        database = db

class Wardprivilege(Model):
    ward = ForeignKeyField(Ward, backref='doctors')
    doctor = ForeignKeyField(Doctor, backref='wards')
    status = CharField(default='doctor')  # doctor, chief, noaccess
    class Meta:
        database = db


class Status(Model):
    ward = ForeignKeyField(Ward, backref='patients')
    patient = ForeignKeyField(Patient, backref='wards')
    admission = DateTimeField()
    discharge = DateTimeField()
    followup = DateTimeField()
    status = CharField() # admitted/discharged/discarded
    data = TextField() # json, status data based on template
    template = TextField()
    datemodified = DateTimeField()
    whomodified = ForeignKeyField(Doctor)
    whoincharge = ForeignKeyField(Doctor, backref='inchargefor')
    location = CharField()

    @classmethod
    def for_active_patients(cls):
        return cls.select().where(cls.patient.in_(Patient.active().select(Patient.id)))

    class Meta:
        database = db

class Config(Model):
    author = ForeignKeyField(Doctor, backref='config')
    head = TextField(default='')
    footer = TextField(default='')
    hospital = CharField(default='')
    ward = CharField(default='')
    templates = TextField(default='')
    default = BooleanField(default=False)
    class Meta:
        database = db

class Configs(Model):
    author = ForeignKeyField(Doctor, backref='configs')
    label = TextField(default='')
    data = TextField(default='')
    version = IntegerField(default=1)
    date = DateTimeField()
    class Meta:
        database = db



class PrefillDraft(Model):
    token = CharField(unique=True)
    author = ForeignKeyField(Doctor)
    patient = ForeignKeyField(Patient)
    template = ForeignKeyField(TemplateForm)
    payload = TextField()
    created = DateTimeField(default=dt.now)
    class Meta:
        database = db


def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not getattr(g, 'doctor', None) or not is_admin(app, g.doctor):
            abort(403)
        return f(*args, **kwargs)
    return decorated_function


def active_patient_or_404(pid):
    patient = Patient.active().where(Patient.id == pid).first()
    if patient is None:
        abort(404)
    return patient



@app.route('/dicom')
def dicom():
    studies = get_studies(get_dicom_settings()['dicom_server'],
                          get_dicom_settings()['dicom_aet'],
                          get_dicom_settings()['dicom_client'],
                          port=get_dicom_settings()['dicom_port'])
    return render_template('dicom_studies.html', studies=studies)

@app.route('/dicomall')
def dicomall():
    total_obs=[]
    studies = get_studies(get_dicom_settings()['dicom_server'],
                          get_dicom_settings()['dicom_aet'],
                          get_dicom_settings()['dicom_client'],
                          port=get_dicom_settings()['dicom_port'])
    for study in studies:
        srs = retrieve_comprehensive_srs(
            server_ip=get_dicom_settings()['dicom_server'],
            server_aet=get_dicom_settings()['dicom_aet'],
            study_instance_uid=study.StudyInstanceUID,
            client_aet=get_dicom_settings()['dicom_client'],
            port=get_dicom_settings()['dicom_port'])
        try:
            observations = unique_decode(srs[0]['content']['observations'])
            metadata = srs[0].copy()
            metadata.pop('content')
            total_obs.append(observations)
        except:
            observations = [{'Finding Site': 'No SR report'}]
            metadata = {}
    return Response(str(total_obs), mimetype='text/csv',
               headers={"Content-Disposition":"attachment;filename=output.csv"})


@app.route('/dicom_sr_report/<uuid>')
def dicom_sr_report(uuid):
    observations, metadata = get_sr_observations(uuid)
    # The source view must remain available even when a conversion table is invalid.
    return render_template('dicom_sr_report.html', observations=observations, metadata=metadata)

def get_sr_observations(uid):
    reports = retrieve_comprehensive_srs(server_ip=get_dicom_settings()['dicom_server'], server_aet=get_dicom_settings()['dicom_aet'],
                    study_instance_uid=uid, client_aet=get_dicom_settings()['dicom_client'], port=get_dicom_settings()['dicom_port'])
    if not reports:
        abort(404, 'No comprehensive SR report found')
    if len(reports) != 1:
        abort(409, 'Multiple SR reports found; do not silently choose the first')
    metadata = reports[0].copy()
    observations = unique_decode(metadata.pop('content')['observations'])
    return observations, metadata


@app.route('/dicom_sr_report_converted/<uuid>')
@app.route('/dicom_sr_report_raw/<uuid>')
def dicom_sr_report_raw(uuid):
    observations, metadata = get_sr_observations(uuid)
    conf = Configs.get_or_none(Configs.label == 'dicom_conversion_table')
    filename = json.loads(conf.data).get('filename', '') if conf else ''
    if not filename:
        abort(400, 'Upload a DICOM conversion table first')
    warnings = []
    echo, values = dicom_to_echo(observations, metadata, os.path.join(app.config['UPLOAD_FOLDER'], filename),
                                warnings=warnings)
    return render_template('dicom_converted.html', echo=echo, values=values, uid=uuid, warnings=warnings)


## dicomconversion table upload
@app.route('/dicomconversion', methods=['GET', 'POST'])
@admin_required
def dicomconversion():
    conf = Configs.get_or_none(Configs.label == 'dicom_conversion_table')
    if request.method == 'POST':
        file = request.files.get('file')
        validate_xlsx_upload(file)
        filename = unique_secure_filename(file.filename)
        path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(path)
        try:
            load_mapping(path)
        except Exception:
            os.remove(path)
            raise
        with db.atomic():
            if conf is None:
                conf = Configs(author=g.doctor, label='dicom_conversion_table', version=0)
            conf.data = json.dumps({'filename': filename})
            conf.date = dt.now()
            conf.version += 1
            conf.save()
        # Preserve the previous workbook for audit/rollback; never delete it before validation.
    filename = json.loads(conf.data).get('filename', '') if conf else ''
    return render_template('dicomconversion.html', filename=filename)


@app.route('/viewimages')
def viewimages():
    return render_template('viewimages.html')


@app.route('/getoldtb')
@admin_required
def getolddb():
    echodata = Doctor.get(email='echodata@echodata.ru')
    connection = sqlite.connect('patients.db')
    cursor = connection.cursor()
    query = "SELECT id FROM patients WHERE deleted=0"
    query_patient = "SELECT * FROM patients WHERE (id={}) AND (deleted=0)"
    query_exams = "SELECT * FROM examinations WHERE (patient_id={}) and (deleted=0)"
    cursor.execute(query)
    patients = cursor.fetchall()
    a=[]
    for p_id in patients:
        cursor.execute(query_patient.format(p_id[0]))
        p = cursor.fetchone()
        try:
            sex = ('м' if (p[4]=='м' or p[3]=='' or p[3][-1]!='а') else 'ж')
        except:
            sex = 'м'
        try:
            dob = dt(year=int(p[5][0:4]), month = int(p[5][4:6]), day = int(p[5][6:8]))
        except:
            dob = dt(year=1901, month=1, day=1)


        pc, new = Patient.get_or_create(
            name = '{}'.format(p[2].strip()),
            surname = '{}'.format(p[1].strip()),
            fathername = '{}'.format(p[3].strip()),
            dob = dob, defaults = {
            'sex':sex,
            'address': '{}'.format(p[6]), 'phone': '{}'.format(p[7]), 'email':'',
            'comments': '{}\n{}'.format(p[10], p[9]),
            'uniqueid': 'old{}'.format(p[0])})
        print(pc.uniqueid, pc.surname, new)
        cursor.execute(query_exams.format(p_id[0]))
        exams = cursor.fetchall()
        for exam in exams:
            if exam[3]=='консультация': sort='консультация'
            elif exam[3]=='выписка': sort='выписка'
            elif exam[3]=='госпитализация': sort='статус'
            elif exam[3]=='эхокардиография': sort='исследование'
            elif exam[3] in ['стресс-эхокардиография', 'нормальная стресс-эхо', 'чреспищеводная эхокардиография']: sort='исследование'
            elif exam[3] in ['катетеризация центральной вены', 'плевральная пункция', 'электрическая кардиоверсия']: sort='процедура'
            else: sort='другое'
            try:
                examdate = dt(year=int(exam[2][0:4]), month = int(exam[2][4:6]), day = int(exam[2][6:8]))
            except:
                examdate = dt(year=1901, month=1, day=1)
            contents = exam[4].replace('\r', '').replace('\n', '  \n')
            Record.create(
                patient = pc, title = exam[3], sort = sort,
                contents = contents, html = markdn(contents),
                data='', recorddate=examdate, created = examdate, modified = examdate,
                author = echodata)
    connection.close()
    return render_template("plainprint.html", message='Done', messages='')







@app.route('/init')
#@admin_required
def init():
    # Create the tables.
    #db.drop_tables([Doctor, Patient, Session, CurrentStatus, Record, Record_old, Attachment, Template, Template_old, Query, Query_old, Data, Data_old])
    # db.drop_tables([CurrentStatus, Datarecord])
    # db.drop_tables([Attachment, Record_old, Status])
    # db.drop_tables([Record])
    # db.drop_tables([Patient])
    # db.create_tables([Datarecord, Doctor, Patient, Session, CurrentStatus, Record, Record_old, Attachment,
    #                  Template, Template_old, Query, Query_old, Data, Data_old], safe=True)
    #db.create_tables([Ward, Config, Status, Wardprivilege], safe=True)
    #db.drop_tables([TemplateForm], safe=True)
    #db.create_tables([TemplateForm], safe=True)
    #db.drop_tables([Configs])
    #db.create_tables([Configs], safe=True)

    return 'Tables created'



def hash_password(password):
    from security import hash_password as secure_hash
    return secure_hash(password)

def check_password(hashed_password, user_password):
    from security import check_password as secure_check
    return secure_check(hashed_password, user_password)


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not getattr(g, 'doctor', None):
            return redirect(url_for('login', nexturl=request.path))
        return f(*args, **kwargs)
    return decorated_function

@app.route('/')
def indexx():
    return redirect(url_for('index'))

@app.route('/index')
@login_required
def index():
    if 'username' in session:
        return render_template('index.html', admin=(session['username'] in app.config["admins"]))
    else:
        return redirect(url_for('login', nexturl=request.url, error='Для доступа нужно войти в систему.'))



@app.route('/openai/<id>', methods=['GET', 'POST'])
@login_required
def openai(id):
    if not app.config['ENABLE_AI'] or not secret('OPENAI_API_KEY'):
        abort(404)
    patient = active_patient_or_404(id)
    client = OpenAI(api_key=secret('OPENAI_API_KEY'), timeout=30.0, max_retries=0)
    if request.method == 'POST':
        if request.form.get('confirm_external_processing') != 'yes':
            abort(400, 'Confirm external processing of patient text')
        prompt = request.form['prompt']
        date_after = request.form.get('date_after', (dt.now()-tdelta(days=30)).strftime('%Y-%m-%d'))
        date_before_str = request.form.get('date_before', (dt.now()-tdelta(days=30)).strftime('%Y-%m-%d'))
        date_before = dt.strptime(date_before_str, '%Y-%m-%d') + tdelta(days=1)

        records = Record.select().where(Record.visible() & (Record.patient==id) & (Record.recorddate >= date_after) & (Record.recorddate <= date_before)).order_by(Record.recorddate.desc())
        num_records = len(records)
        all_records = "\nСледующая запись\n".join([f"Дата {rec.recorddate}, {html2text.html2text(rec.html)}" for rec in records])
        all_records = all_records.replace(patient.name[:-1], "ИМЯ_ПАЦИЕНТА").replace(patient.surname[:-1], "ФАМИЛИЯ_ПАЦИЕНТА")
        messages=[
            {
                "role": "system",
                "content": (
                    "Ты помощник врача. "
                    "Анализируй историю болезни пациента и давай осторожные, "
                    "осмотрительные рекомендации. Никогда не ставь окончательный диагноз "
                    "и не отменяй назначения врача."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"История болезни пациента:\n\n{all_records}\n\n"
                    f"Вопрос врача:\n{prompt}"
                ),
            },
        ]

        try:
            response = client.chat.completions.create(
                model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),  # or another current model
                messages=messages
            )
            answer = response.choices[0].message.content
        except Exception:
            app.logger.warning('External AI request failed; no fallback provider was used')
            abort(502, 'AI service unavailable')

        return render_template('openai.html', id=id, prompt=prompt, num_records=num_records, 
                               answer=answer, patient=patient, 
                               date_after=date_after, date_before=date_before_str)
    return render_template('openai.html', id=id, patient=patient, 
                           date_after = (dt.now()-tdelta(days=30)).strftime('%Y-%m-%d'),
                           date_before = (dt.now()).strftime('%Y-%m-%d'), num_records=0)



def default_ward_setting(doctor):
    return (Configs.select().where((Configs.author == doctor) & (Configs.label == 'default_ward'))
            .order_by(Configs.id.desc()).first())


@app.route('/wards', methods=['GET', 'POST'])   # основная страница отделений (на входе отделение и пациент, не обязательно)
@login_required
def wards():
    pid = request.args.get('patient', type=int)
    wid = request.args.get('ward', type=int)
    active_wards = list(Ward.select().where(Ward.active).order_by(Ward.title, Ward.id))
    selected_ward = next((item for item in active_wards if item.id == wid), None)
    if 'ward' not in request.args:
        preference = default_ward_setting(g.doctor)
        if preference is not None:
            selected_ward = next((item for item in active_wards if str(item.id) == preference.data), None)
    selected_status = None
    if selected_ward is not None:
        admissions = (Status.for_active_patients()
                      .where((Status.ward == selected_ward) & (Status.status == 'admitted'))
                      .order_by(Status.location, Status.id))
        if pid is not None:
            selected_status = admissions.where(Status.patient == pid).first()
        if selected_status is None:
            selected_status = admissions.first()
    return render_template('wards-main.html', wards=active_wards, ward=selected_ward,
                           status=selected_status)


@app.route('/config')   # настройки
@login_required
def config():
    return render_template('config-bi.html', wards=wards, admin=is_admin(app, g.doctor))


@app.get('/admin/patients')
@admin_required
def patient_archive():
    archived = request.args.get('view') != 'active'
    surname = request.args.get('surname', '').strip()
    page = max(1, min(request.args.get('page', 1, type=int), 1_000_000))
    page_size = 50
    patients = Patient.select().where(Patient.status == (Patient.ARCHIVED if archived else Patient.ACTIVE))
    if surname:
        patients = patients.where(Patient.surname ** (surname + '%'))
    patients = patients.order_by(Patient.surname, Patient.name, Patient.fathername, Patient.id)
    patients = list(patients.offset((page - 1) * page_size).limit(page_size + 1))
    return render_template('patient-archive.html', patients=patients[:page_size], archived=archived,
                           surname=surname, page=page, has_next=len(patients) > page_size,
                           result=request.args.get('result'))


@app.route('/admin/patients/<int:pid>/<action>', methods=['GET', 'POST'])
@admin_required
def change_patient_archive_status(pid, action):
    transitions = {
        'archive': (Patient.ACTIVE, Patient.ARCHIVED),
        'restore': (Patient.ARCHIVED, Patient.ACTIVE),
    }
    if action not in transitions:
        abort(404)
    previous, target = transitions[action]
    patient = Patient.get_or_none(Patient.id == pid)
    if patient is None:
        abort(404)
    if patient.status != previous:
        abort(409, 'Статус пациента уже изменился. Вернитесь в архив пациентов.')
    view = 'active' if action == 'archive' else 'archived'
    surname = request.args.get('surname', '')
    page = request.args.get('page', 1, type=int)
    back_url = url_for('patient_archive', view=view, surname=surname, page=page)
    if request.method == 'POST':
        if request.form.get('confirm') != action:
            abort(400, 'Подтвердите действие.')
        changed = Patient.update(status=target).where((Patient.id == pid) & (Patient.status == previous)).execute()
        if not changed:
            abort(409, 'Статус пациента уже изменился. Вернитесь в архив пациентов.')
        return redirect(url_for('patient_archive', view=view, surname=surname, page=page, result=action))
    admitted = Status.select().where((Status.patient == pid) & (Status.status == 'admitted')).exists()
    return render_template('patient-archive-confirm.html', patient=patient, action=action,
                           admitted=admitted, back_url=back_url)


PRINT_FIELDS = ('hospital', 'ward', 'head', 'footer')


def clinic_print_config():
    config = Config.select().where(Config.default == True).order_by(Config.id).first()
    if config is None:
        config = Config(default=True)
    config.hospital = config.hospital or DEFAULT_HOSPITAL
    return config


def private_print_config(doctor, clinic):
    settings = Configs.get_or_none((Configs.author == doctor) & (Configs.label == 'private_print'))
    if settings:
        values = json.loads(settings.data)
        return values, values['enabled']
    previous = (Config.select().where((Config.author == doctor) & (Config.default == False))
                .order_by(Config.id.desc()).first())
    source = previous if previous and any(getattr(previous, field) for field in PRINT_FIELDS) else clinic
    return {field: getattr(source, field) for field in PRINT_FIELDS}, False


def print_config_for_user(doctor):
    clinic = clinic_print_config()
    personal, enabled = private_print_config(doctor, clinic)
    return personal if enabled else clinic


@app.route('/printdefaults', methods=['GET', 'POST'])
@admin_required
def printdefaults():
    config = clinic_print_config()
    if request.method == 'POST':
        for field in PRINT_FIELDS:
            setattr(config, field, request.form.get(field, '').strip())
        if config.id is None:
            config.author = g.doctor
        config.save()
        return redirect(url_for('printdefaults', saved=1))
    return render_template('printdefaults.html', config=config, saved=request.args.get('saved') == '1')


def get_dicom_settings():
    if not hasattr(g, 'dicom_connection'):
        values = {key: app.config[key] for key in DICOM_SETTING_KEYS}
        saved = Configs.get_or_none(Configs.label == 'dicom_connection')
        if saved:
            values.update(validate_connection(json.loads(saved.data)))
        g.dicom_connection = values
    return g.dicom_connection


@app.route('/dicomsettings', methods=['GET', 'POST'])
@admin_required
def dicomsettings():
    values, error = get_dicom_settings(), ''
    if request.method == 'POST':
        values = {key: request.form.get(key, '') for key in DICOM_SETTING_KEYS}
        try:
            validated = validate_connection(values)
        except ValueError as exc:
            error = str(exc)
        else:
            with db.atomic():
                saved = Configs.get_or_none(Configs.label == 'dicom_connection')
                if saved is None:
                    saved = Configs(label='dicom_connection', version=0)
                saved.author, saved.date = g.doctor, dt.now()
                saved.data = json.dumps(validated)
                saved.version += 1
                saved.save()
            return redirect(url_for('dicomsettings', saved='1'))
    return render_template('dicomsettings.html', values=values, error=error,
                           saved=request.args.get('saved') == '1'), 400 if error else 200


@app.route('/wardsconfig')   # список клиник
@login_required
def wardsconfig():
    wards=Ward.select().where(Ward.active).order_by(Ward.title)
    return render_template('wards-config.html', wards=wards)

@app.route('/wardpatients/<wid>')   # список клиник
@login_required
def wardpatients(wid):
    wrd=Ward.get((Ward.id==wid) & (Ward.active))
    patients=Status.for_active_patients().where((Status.ward==wrd) & (Status.status=='admitted'))
    return render_template('ward-patients.html', patients=patients, wid=wid)


@app.route('/wardslist')   # список клиник
@login_required
def wardslist():
#    wards=Ward.select().where(Ward.active)
    wards=Wardprivilege.select().where((Wardprivilege.status=='chief'))
    return render_template('wards.html', wards=wards)



@app.route('/ward/<int:wid>', methods=['GET', 'POST'])   # настройки клиники
@login_required
def ward(wid):
    selected_ward = Ward.get_or_none(Ward.id == wid) if wid else None
    if wid and selected_ward is None:
        abort(404)
    if request.args.get('kill') == '1' and selected_ward is not None:
        selected_ward.active = False
        selected_ward.save(only=[Ward.active])
        return redirect(url_for('wardsconfig'))

    # Casefold in Python so Cyrillic matching works on SQLite and MariaDB alike.
    eligible_templates = {
        item.id: item for item in Template.select().where(Template.active).order_by(Template.title, Template.id)
        if item.sort.strip().casefold() in {'клиника', 'отделение'}
    }
    current_template_id = selected_ward.template_id if selected_ward is not None else None
    legacy_template = (selected_ward.template
                       if current_template_id is not None and current_template_id not in eligible_templates else None)
    if request.method == 'POST':
        template_id = request.form.get('template', type=int)
        template = eligible_templates.get(template_id)
        if template is None and legacy_template is not None and template_id == current_template_id:
            template = legacy_template
        if template is None:
            abort(400, 'Выберите шаблон типа «Клиника» или «Отделение».')
        chief = Doctor.get_or_none(Doctor.id == request.form.get('chief', type=int))
        if chief is None:
            abort(400, 'Выберите ответственного врача.')
        target = selected_ward if selected_ward is not None else Ward()
        target.title = request.form['title']
        target.description = request.form['description']
        target.template = template
        target.locations = request.form['locations']
        with db.atomic():
            target.save(only=[Ward.title, Ward.description, Ward.template, Ward.locations, Ward.active])
            privileges = Wardprivilege.select().where(Wardprivilege.ward == target)
            if not privileges.where((Wardprivilege.doctor == chief) & (Wardprivilege.status == 'chief')).exists():
                Wardprivilege.update(status='doctor').where(
                    (Wardprivilege.ward == target) & (Wardprivilege.status == 'chief')).execute()
                privilege, _ = Wardprivilege.get_or_create(ward=target, doctor=chief, defaults={'status': 'chief'})
                if privilege.status != 'chief':
                    privilege.status = 'chief'
                    privilege.save(only=[Wardprivilege.status])
        return redirect(url_for('ward', wid=target.id))

    chief = (Wardprivilege.select().where((Wardprivilege.ward == selected_ward)
             & (Wardprivilege.status == 'chief')).order_by(Wardprivilege.id).first()
             if selected_ward is not None else None)
    return render_template('wardconfig.html', templates=eligible_templates.values(), doctors=Doctor.select(),
                           ward=selected_ward, chief_id=chief.doctor_id if chief is not None else None,
                           legacy_template=legacy_template, current_template_id=current_template_id)


@app.route('/admit/<pid>', methods=['GET', 'POST'])   # госпитализировать пациента
@login_required
def admit(pid):
    patient = active_patient_or_404(pid)
    if request.method=='POST':
        st={}
        wid=request.form['ward']
        st['ward']=wid

#            patient.dob = dt.strptime('{:02d}-{:02d}-{:04d}'.format(int(request.form['month']), int(request.form['day']), int(request.form['year'])), '%m-%d-%Y')
        admission_date = dt.strptime(request.form['record_date'], '%Y-%m-%d')
#                    dt.strptime(date_str, "%Y-%m-%d %H:%M")

 #       year = int(request.form['year'])
 #       month = int(request.form['month'])
 #       day = int(request.form['day'])
 #       hour = int(request.form['hour'])
 #       minute = int(request.form['minute'])
        st['admission'] = admission_date
        st['patient']=pid
        st['discharge']=st['admission']
        st['followup']=st['admission']
        st['status']='admitted'
        st['data']=''
        wrd = Ward.get((Ward.id==st['ward']) & (Ward.active))
        templ = wrd.template
        if not templ.active:
            existing = Status.get_or_none((Status.patient == pid) & (Status.ward == wid) & (Status.status == 'admitted'))
            if existing is not None:
                return redirect(url_for('status', sid=existing.id))
            abort(409, 'Шаблон отделения удалён. Выберите действующий шаблон в настройках отделения.')
        st['template']=templ.contents
        st['datemodified']=st['admission']
        st['whomodified']=g.doctor.id
        st['whoincharge']=g.doctor.id
        st['location']=''
        newst, created = Status.get_or_create(patient=pid, status='admitted', ward=wid, defaults=st)
        return redirect(url_for('status', sid=newst.id))
    wards=Ward.select().where(Ward.active)
    return render_template('admit.html', patient=patient, wards=wards,
        dateform = date_form(dt.now(), 1,1),
        timeform = time_form(dt.now()))

@app.route('/discharge/<sid>', methods=['GET', 'POST'])   # госпитализировать пациента
@login_required
def discharge(sid):
    status = Status.for_active_patients().where(Status.id == sid).first()
    if status is None:
        abort(404)
    status.status='discharged'
    status.discharge=dt.now()
    status.save()
    return 'discharged'


def status_is_complete(data):
    if '_status_complete' in data:
        if data['_status_complete'] is not True:
            return False
        record_id = data.get('_status_record_id')
        return not record_id or Record.select().where((Record.id == record_id) & Record.visible()).exists()
    # Before drafts were introduced, saving a populated status created a report.
    return bool(data.get('fields'))


@app.route('/status/<sid>', methods=['GET', 'POST'])   # статус пациента в клинике
@login_required
def status(sid):
    status = Status.for_active_patients().where(Status.id == sid).first()
    if status is None:
        abort(404)
    current_data = json.loads(status.data or '{}')
    completed = status_is_complete(current_data)
    field_sources = {}
    form = template_to_form(status.template, status.patient, status.data, field_sources=field_sources)
    if request.method=='POST':
        payload = {key: value for key, value in legacy_template_submission(request.form, field_sources).items()
                   if key != 'action' and not key.startswith('_status_')}
        action = request.form.get('action', 'save')
        if action not in ('save', 'complete'):
            abort(400, 'Неизвестное действие')
        complete = action == 'complete'
        now = dt.now()
        if complete:
            if not {'fields', 'datafields'} <= payload.keys():
                abort(400, 'Не удалось прочитать форму статуса.')
            report = templatedata_to_record(json.dumps(payload, ensure_ascii=False), field_sources=field_sources)
            if not isinstance(report, dict):
                abort(400, 'Не удалось прочитать форму статуса.')
            observations = report.pop('datarecords')
            report['recorddate'] = now
            record = Record.create(patient=status.patient, title=f'Статус ({status.ward.title})',
                                   sort='статус', author=g.doctor, created=now, modified=now, **report)
            for observation in observations:
                Datarecord.create(patient=status.patient, record=record, author=g.doctor,
                                  created=now, modified=now, **observation)
            payload['_status_record_id'] = record.id
        payload['_status_complete'] = complete
        room = request.form.get('room', '')
        bed = request.form.get(room + 'bed', '')
        status.location = f'{room}-{bed}' if room else ''
        status.datemodified = now
        status.whomodified = g.doctor
        status.data = json.dumps(payload, ensure_ascii=False)
        status.save()
        return redirect(url_for('status', sid=status.id, saved=action))

    locations = status.ward.locations
    rooms = [{'room':room.split(' ')[0], 'beds':room.split(' ')[1:]} for room in locations.split('\n')]
    if '-' in status.location:
        location = {'room': status.location.split('-')[0], 'bed':status.location.split('-')[1]}
    else:
        location = {'room': status.location.split('-')[0], 'bed':''}
    saved = request.args.get('saved')
    return render_template("status.html", status=status, form=form, rooms=rooms, location=location,
                           completed=completed, saved=saved == 'save',
                           has_rich_fields='$RTE' in field_sources.values(),
                           completed_record_id=current_data.get('_status_record_id') if saved == 'complete' else None)

@app.route('/printstatus/<sid>', methods=['GET', 'POST'])   # последняя запись в статусе
@login_required
def printstatus(sid):
    status = Status.for_active_patients().where(Status.id == sid).first()
    if status is None:
        abort(404)
    data = json.loads(status.data or '{}')
    if not status_is_complete(data):
        abort(409, 'Сначала завершите статус, чтобы его распечатать.')
    field_sources = {}
    template_to_form(status.template, status.patient, field_sources=field_sources)
    record = templatedata_to_record(status.data, field_sources=field_sources)
    record['recorddate'] = status.datemodified
    return render_template('status-print.html', record=record, status=status,
                           has_template_signature='@signature' in field_sources.values(),
                           config=print_config_for_user(g.doctor))

@app.route('/wardprintrx/<wid>',  methods=['GET', 'POST'])
@login_required
def wardprintrx(wid):
    ward = Ward.get(Ward.id==wid)
    location=request.args.get('location', '')+'%'
    status = Status.for_active_patients().where((Status.ward==ward) & (Status.status=='admitted') & (Status.location ** location))
    rxs = []
    for st in status:
        if not status_is_complete(json.loads(st.data or '{}')):
            continue
        rx={}
        rx['name'] = st.patient.surname + ' ' + st.patient.name + ' ' + st.patient.fathername
        rx['age'] = st.patient.dob
        rx['days'] = relativedelta(dt.now(), st.admission).days
        rx['location'] = st.location
        rx['doctor'] = st.whomodified.surname + ' ' + st.whomodified.name
        rx['date'] = st.datemodified
        r, f = data_from_status(st.id, '!назначения')
        rx['rx']=markdn(r.replace('\r', '').replace('\n', '  \n'))
        rxs.append(rx)
    return render_template('wardprintrx.html', rxs=rxs, config=print_config_for_user(g.doctor))


@app.route('/editbeforeprint',  methods=['GET', 'POST'])
def editbeforeprint():
    if request.method=='POST':
        mode = yn(request.form, 'mode')
        html = yn(request.form, 'html')
        header = yn(request.form, 'footer')
        footer = yn(request.form, 'header')
        if yn(request.form, 'format') !='html':
            html = markdn(html)
            header = markdn(header)
            footer = markdn(footer)
    else:
        html=header=footer=mode=''
    return render_template('editbeforeprint.html', header=header, html=html, footer=footer, mode=mode)


@app.route('/data_from_status/<sid>/<s>')
@login_required
def data_from_status(sid, s):
    status = Status.for_active_patients().where(Status.id == sid).first()
    if status is None:
        abort(404)
    try:
        record = templatedata_to_record(status.data)
        data = [(d['text'], d['value']) for d in record['datarecords'] if d['name']==s]
        if len(data)>0:
            return data[0] #, data['value']
        else:
            return '', 0
    except:
        return '', 0


def filled_form_to_print(template, data, patient):
    return 1


@app.route('/search_by_age', methods=['GET', 'POST'])                           # расширенный поиск больных
@login_required
def search_by_age():
    data = {}
    words = request.args.get('words', '')
    logic = request.args.get('logic', 'and')
    for target_age in range(100):
        word_list = words.split('_')
        word_conditions = (Record.contents.contains(word)
            for word in word_list)

        word_query = None
        for cond in word_conditions:
            word_query = cond if word_query is None else word_query | cond

        age_at_record = fn.TIMESTAMPDIFF(SQL('YEAR'), Patient.dob, Record.recorddate)

#        age_at_record = fn.FLOOR(
 #           (fn.JULIANDAY(Record.recorddate) - fn.JULIANDAY(Patient.dob)) / 365.25
  #      )
        
        query = Record.select().join(Patient).where(
            Record.visible() & (age_at_record == target_age) & word_query
        )
        

        count = Record.select().join(Patient).where(
            Record.visible() & (age_at_record == target_age) & word_query
        ).count()
        data[target_age] = count

    rows=[['age', 'count', 'words', 'logic']]

    for age in data.keys():
        rows.append([age, data[age], words, logic])
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerows(rows)

    return Response(output.getvalue(), mimetype='text/csv; charset=utf-8',
                headers={"Content-Disposition": "attachment; filename=record_count.csv"})

    

    

@app.route('/search', methods=['GET', 'POST'])                           # расширенный поиск больных
@login_required
def search():
    try:
        doctor_id = Doctor.get(email=session['username'])
    except:
        return redirect(url_for('logout'))
    records=[]
    patients=[]
    csvs = mds = recs = nowords = surname = name = fathername = words = sort = ''
    after, before = '1900-01-01', '2100-01-01'
    if request.method=='POST':
        recs = yn(request.form, 'recs')
        csvs = yn(request.form, 'csvs')
        mds = yn(request.form, 'mds')
        surname = yn(request.form, 'surname')
        name = yn(request.form, 'name')
        fathername = yn(request.form, 'fathername')
        words = yn(request.form, 'words')
        nowords = yn(request.form, 'nowords')
        sort = yn(request.form, 'sort')
        after = yn(request.form, 'after') or after
        before = yn(request.form, 'before') or before
        try:
            after_date, before_date = (dt.strptime(value, '%Y-%m-%d') for value in (after, before))
        except ValueError:
            abort(400, 'Укажите даты записей в формате ГГГГ-ММ-ДД.')
        patients = Patient.active()
        for field, value in ((Patient.surname, surname), (Patient.name, name), (Patient.fathername, fathername)):
            if value:
                patients = patients.where(field ** (value + '%'))
        records = (Record.select()
                    .where(Record.visible() & (Record.sort ** ('%' + sort + '%')) &
                           (Record.recorddate < before_date) & (Record.recorddate > after_date) &
                           (Record.patient << patients))
                            )
        for word in words.split('&'):
            if word!='':
                records = Record.select().where((Record.id << records) &
                                             (Record.contents **('%'+word+'%')))

        for noword in nowords.split('&'):
            if noword!='':
                records = Record.select().where((Record.id << records) &
                                             ~(Record.contents **('%'+noword+'%')))


        if mds == 'on':
            return search_markdown_download(records)

        patients = (Patient.select().join(Record).where(Record.id<<records).distinct()
                          .order_by(Patient.surname, Patient.name, Patient.fathername))


        #patients = set([r.patient for r in records])

    if csvs=='on':
        csv_cont=render_template('search.html', records=records, surname=surname,
                           words=words, after=after, before=before,
                           patients=patients, nowords=nowords, recs=recs, csvs=csvs)
        return Response(csv_cont, mimetype='text/csv', 
               headers={"Content-Disposition":"attachment;filename=output.csv"})

    return render_template('search.html', records=records, surname=surname,
                           name=name, fathername=fathername, words=words, after=after, before=before, sort=sort,
                           patients=patients, nowords=nowords, recs=recs, csvs=csvs, mds=mds)


def record_markdown_contents(record):
    report = record.html
    if record.sort == 'JSON':
        try:
            report = render_clinical_template(report, report=json.loads(record.contents)['value'])
        except (ValueError, KeyError, TypeError, TemplateError):
            report = ''
    if report:
        converter = html2text.HTML2Text(bodywidth=0)
        converter.images_to_alt = True
        text = converter.handle(clean_report_html(report)).strip()
        if text:
            return text
    return record.contents.strip()


def search_markdown_download(records):
    ordered = records.select(Record, Patient).join(Patient).order_by(Record.recorddate, Record.id)

    def generate():
        for record in ordered.iterator():
            patient = record.patient
            name = ' '.join(f'{patient.surname} {patient.name} {patient.fathername}'.split())
            name = re.sub(r'([\\\[\]*_<>\x60])', r'\\\1', name)
            yield f'## [{name}, {record.recorddate:%d.%m.%Y}]\n\n{record_markdown_contents(record)}\n\n'

    return Response(stream_with_context(generate()), content_type='text/markdown; charset=utf-8',
                    headers={'Content-Disposition': 'attachment; filename=records.md'})




@app.route('/search_2', methods=['GET', 'POST'])                           # расширенный поиск больных
@login_required
def search_2():
    try:
        doctor_id = Doctor.get(email=session['username'])
    except:
        return redirect(url_for('logout'))
    records=[]
    patients=[]
    csvs=recs=nowords=surname=words=after=before=sort=''
    if request.method=='POST':
        recs = yn(request.form, 'recs')
        csvs = yn(request.form, 'csvs')
        surname = yn(request.form, 'surname')
        words = yn(request.form, 'words')
        nowords = yn(request.form, 'nowords')
        title = yn(request.form, 'title')
        sort = yn(request.form, 'sort')
        after = yn(request.form, 'after', default='1900-01-01')
        before = yn(request.form, 'before', default='2100-01-01')
        patients = Patient.active().where(Patient.surname ** (surname+'%'))
        dtn = lambda s: dt(*[int(i) for i in s.split('-')])
        records = (Record.select()
                    .where(Record.visible() & (Record.sort ** ('%'+sort+'%')) & (Record.title ** ('%'+title+'%')) &
                           (Record.recorddate < dtn(before)) & (Record.recorddate > dtn(after)) &
                           (Record.patient << patients))
                            )
        for word in words.split('&'):
            if word!='':
                records = Record.select().where((Record.id << records) &
                                             (Record.contents **('%'+word+'%')))

        for noword in nowords.split('&'):
            if noword!='':
                records = Record.select().where((Record.id << records) &
                                             ~(Record.contents **('%'+noword+'%')))


        patients = (Patient.select().join(Record).where(Record.id<<records).distinct()
                          .order_by(Patient.surname, Patient.name, Patient.fathername))


        #patients = set([r.patient for r in records])

    if csvs=='on':
        csv_cont=render_template('search_2.html', records=records, surname=surname,
                           words=words, after=after, before=before,
                           patients=patients, nowords=nowords, recs=recs, csvs=csvs)
        csv_cont='['+ ',\n'.join(['{{"rec_id":"{}", "pat_id":"{}",'.format(rec.id, rec.patient) + rec.data.replace('\n', ' ')[1:] for rec in records])+']'
#        csv_cont='['+',\n'.join([rec.data.replace('\n', ' ') for rec in records])+']'
        return Response(csv_cont, mimetype='text/csv',
               headers={"Content-Disposition":"attachment;filename=output.csv"})

    return render_template('search_2.html', records=records, surname=surname,
                           words=words, after=after, before=before, sort=sort,
                           patients=patients, nowords=nowords, recs=recs, csvs=csvs)





@app.route('/research_schema', methods=['GET', 'POST']) # схема исследовательской карточки
@login_required
def research_template():
    try:
        doctor_id = Doctor.get(email=session['username'])
    except:
        return redirect(url_for('logout'))
    jsonschema = request.form.get('jsonschema', '')
    jsontext = json.dumps(request.form)
    jsontext_f = json.loads(jsontext)
    jsontext_f['jsonschema']=jsonschema
#    if jsonschema=='':
#        jsontext = json.dumps(request.form + )
    return render_template('research_schema.html', jsonschema=jsonschema, jsontext = jsontext_f, requesttext=jsontext)



@app.route('/patients', methods=['GET', 'POST'])                            # список больных
@login_required
def patients():
    try:
        doctor_id = Doctor.get(email=session['username'])
    except:
        return redirect(url_for('logout'))
    filters = request.values
    name = filters.get('name', '')
    surname = filters.get('surname', '')
    fathername = filters.get('fathername', '')

    patients = Patient.active().order_by(Patient.surname, Patient.name, Patient.fathername, Patient.id)
    if name or surname or fathername:
        patients = patients.where((Patient.name ** (name + '%')) & (Patient.fathername ** (fathername + '%')) &
                                  (Patient.surname ** (surname + '%')))

    fields, _ = patient_summary_schema()
    fields = [field for field in fields if field['active']]
    term = request.form.get('summary_query', '').strip()
    field_key = request.form.get('summary_field', '')
    selected = [field for field in fields if not field_key or field['key'] == field_key]
    search_error = bool(field_key and not selected)
    if search_error:
        patients = []
    elif term:
        patients = find_patients_by_summary(patients, selected, term)

    return render_template('patients.html', patients=patients, name=name, surname=surname, fathername=fathername,
                           summary_fields=fields, summary_query=term, summary_field=field_key, search_error=search_error,
                           show_visit_search=any(field['key'] == 'next_visit' for field in fields))


@app.get('/patients/next-visits')
@login_required
def next_visits():
    fields, _ = patient_summary_schema()
    enabled = any(field['key'] == 'next_visit' and field['active'] for field in fields)
    start = request.args.get('from', '')
    end = request.args.get('to', '')
    today = dt.now().date()
    month_start = today.replace(day=1)
    month_end = month_start + relativedelta(months=1) - tdelta(days=1)
    results = None
    error = ''
    if enabled and (start or end):
        try:
            first = date.fromisoformat(start) if start else date.min
            last = date.fromisoformat(end) if end else date.max
        except ValueError:
            error = 'Укажите даты в формате ГГГГ-ММ-ДД.'
        else:
            if first > last:
                error = 'Дата начала должна быть раньше даты окончания или совпадать с ней.'
            else:
                results = visits_in_range(first, last)
    return render_template('next-visits.html', enabled=enabled, start=start, end=end, results=results, error=error,
                           yesterday=today-tdelta(days=1), month_start=month_start, month_end=month_end
                           ), 400 if error else 200


@app.route('/records/<id>')                                                     # список исследований
@login_required
def patient(id):
    patient = active_patient_or_404(id)
    target=request.args.get('target', '')
    sortsin=request.args.get('sortsin', '').split('|')
    sortsout=request.args.get('sortsout', '').split('|')
    if sortsin!=['']:
        records = (Record.select().where(Record.visible() & (Record.patient==id) &
                   (Record.sort << sortsin) & ~(Record.sort << sortsout))
                   .order_by(Record.recorddate.desc(), Record.id.desc()))
    else:
        records = (Record.select().where(Record.visible() & (Record.patient==id) &
                   ~(Record.sort << sortsout))
                   .order_by(Record.recorddate.desc(), Record.id.desc()))



    sorts = Record.select(Record.sort).where(Record.visible() & (Record.patient==id)).order_by(Record.sort.desc()).distinct()
    return render_template('records.html', records=records, patient=patient,
           today=dt.now(), target=target, sorts=sorts, sortsin=sortsin, sortsout=sortsout)

@app.route('/patient/<id>')                                                     # список исследований
@login_required
def records(id):
    patient = active_patient_or_404(id)
    wards = Status.select().where((Status.patient==id) & (Status.status=='admitted'))
    latest = patient.records.where(Record.visible()).order_by(Record.recorddate.desc(), Record.id.desc()).first()
    return render_template('records-bi.html', patient=patient, wards=wards, rid=latest.id if latest else 0)


PATIENT_SUMMARY_DEFAULTS = (
    ('allergies', 'Аллергии и непереносимость', 'text'),
    ('diagnoses', 'Основные диагнозы', 'text'),
    ('medications', 'Постоянная терапия', 'text'),
    ('notes', 'Прочие сведения', 'text'),
    ('next_visit', 'Дата следующего визита', 'date'),
    ('doctor_id', 'Лечащий врач', 'doctor'),
)
PATIENT_SUMMARY_FIELD_TYPES = {
    'text': 'Текст',
    'date': 'Дата',
    'doctor': 'Пользователь',
}
PATIENT_SUMMARY_SCHEMA_LABEL = 'patient_summary_fields'
PATIENT_SUMMARY_TEXT_ROWS = 3
PATIENT_SUMMARY_PRESCRIPTION_FIELD = 'medications'
PATIENT_SUMMARY_VISIT_PRESETS = ((1, 'Через месяц'), (3, 'Через 3 месяца'),
                                (6, 'Через полгода'), (12, 'Через год'))


def patient_summary_records(pid):
    return Record.select().where((Record.patient == pid) & (Record.sort == PATIENT_SUMMARY_SORT)).order_by(Record.id)


def patient_summary_transaction():
    return db.atomic('IMMEDIATE') if isinstance(db, SqliteDatabase) else db.atomic()


def lock_summary_patient(query):
    return (query.for_update() if isinstance(db, MySQLDatabase) else query).first()


def patient_summary_schema():
    setting = (Configs.select().where(Configs.label == PATIENT_SUMMARY_SCHEMA_LABEL)
               .order_by(Configs.id.desc()).first())
    fields = json.loads(setting.data) if setting is not None else [
        {'key': key, 'label': label, 'kind': kind, 'active': True}
        for key, label, kind in PATIENT_SUMMARY_DEFAULTS
    ]
    for field in fields:
        if field['key'] == PATIENT_SUMMARY_PRESCRIPTION_FIELD:
            field.setdefault('rich', True)
    return fields, setting


@app.route('/admin/patient-summary', methods=['GET', 'POST'])
@admin_required
def patient_summary_settings():
    if request.method == 'POST':
        with patient_summary_transaction():
            # Serialize clinic-wide settings changes, including creation of the first configuration.
            lock_summary_patient(Doctor.select(Doctor.id).order_by(Doctor.id))
            fields, setting = patient_summary_schema()
            revision = setting.version if setting else 0
            if request.form.get('schema_version', type=int) != revision:
                abort(409, 'Настройки полей уже изменились. Откройте страницу настроек заново.')

            previous = json.dumps(fields, ensure_ascii=False)
            action = request.form.get('action')
            if action == 'add':
                kind = request.form.get('kind')
                if kind not in PATIENT_SUMMARY_FIELD_TYPES:
                    abort(400, 'Выберите тип поля.')
                fields.append({'key': f'field_{uuid4().hex}', 'label': request.form.get('label', '').strip(),
                               'kind': kind, 'active': True})
            elif action == 'save':
                active = set(request.form.getlist('active'))
                rich = set(request.form.getlist('rich'))
                for field in fields:
                    key = field['key']
                    field['label'] = request.form.get(f'label_{key}', '').strip()
                    field['active'] = key in active
                    if field['kind'] == 'text' and f'rows_{key}' in request.form:
                        rows = request.form.get(f'rows_{key}', type=int)
                        if rows is None or not 2 <= rows <= 30:
                            abort(400, 'Высота поля должна быть от 2 до 30 строк.')
                        field['rows'] = rows
                        field['rich'] = key in rich
            else:
                abort(400, 'Неизвестное действие.')

            if any(not field['label'] or len(field['label']) > 120 for field in fields):
                abort(400, 'Введите название каждого поля длиной до 120 символов.')
            data = json.dumps(fields, ensure_ascii=False)
            if len(data.encode()) > 60_000:
                abort(400, 'Достигнут предел размера настроек полей.')
            if data != previous:
                if setting is None:
                    setting = Configs(label=PATIENT_SUMMARY_SCHEMA_LABEL)
                setting.data, setting.author, setting.date = data, g.doctor, dt.now()
                setting.version = revision + 1
                setting.save()
        return redirect(url_for('patient_summary_settings', saved=1))

    fields, setting = patient_summary_schema()
    return render_template('patient-summary-settings.html', fields=fields, field_types=PATIENT_SUMMARY_FIELD_TYPES,
                           default_rows=PATIENT_SUMMARY_TEXT_ROWS, schema_version=setting.version if setting else 0,
                           saved=request.args.get('saved') == '1')


def summary_doctor_name(doctor):
    return f'{doctor.surname} {doctor.name}'.strip() or f'Пользователь № {doctor.id}'


def summary_html(value):
    if isinstance(value, dict):
        return clean_report_html(value.get('html', ''))
    return html_escape(value or '').replace('\r\n', '\n').replace('\r', '\n').replace('\n', '<br>')


def summary_text(value):
    if isinstance(value, dict):
        converter = html2text.HTML2Text(bodywidth=0)
        converter.ignore_emphasis = True
        converter.ignore_links = True
        converter.images_to_alt = True
        return converter.handle(summary_html(value)).strip()
    return value or ''


def summary_value_matches(field, value, term, doctor_names):
    if value is None or value == '':
        return False
    if field['kind'] == 'doctor':
        value = doctor_names.get(value, f'Пользователь № {value}')
    elif field['kind'] == 'date' and re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(value)):
        value = f"{value} {'.'.join(reversed(value.split('-')))}"
    elif isinstance(value, dict):
        value = summary_text(value)
    return term in str(value).casefold()


def patient_summary_values(patients):
    summaries = (patients.join(Record).select(Patient, Record.data.alias('summary_data'))
                 .where(Record.sort == PATIENT_SUMMARY_SORT).order_by_extend(Record.id).objects())
    previous_id = None
    for patient in summaries.iterator():
        if patient.id == previous_id:
            continue
        previous_id = patient.id
        try:
            values = json.loads(patient.summary_data)
        except (TypeError, ValueError):
            continue
        if isinstance(values, dict):
            yield patient, values


def find_patients_by_summary(patients, fields, term):
    if not fields:
        return []
    doctor_names = {}
    if any(field['kind'] == 'doctor' for field in fields):
        doctor_names = {doctor.id: summary_doctor_name(doctor) for doctor in
                        Doctor.select(Doctor.id, Doctor.name, Doctor.surname)}
    term = term.casefold()
    return [patient for patient, values in patient_summary_values(patients)
            if any(summary_value_matches(field, values.get(field['key']), term, doctor_names) for field in fields)]


def visits_in_range(first, last):
    patients = Patient.active().order_by(Patient.surname, Patient.name, Patient.fathername, Patient.id)
    visits = []
    for patient, values in patient_summary_values(patients):
        try:
            visit = date.fromisoformat(values.get('next_visit', ''))
        except (ValueError, TypeError):
            continue
        if first <= visit <= last:
            visits.append((patient, visit))
    return sorted(visits, key=lambda row: row[1])


def ordinary_record_sort(value):
    if value.strip().casefold() == PATIENT_SUMMARY_SORT:
        abort(400, 'Этот тип записи зарезервирован для общих сведений о пациенте.')
    return value


def migrate_patient_summaries():
    legacy = Configs.select(Configs.id, Configs.label).where(Configs.label.startswith('patient_summary:'))
    for source_id, label in list(legacy.order_by(Configs.date.desc(), Configs.id.desc()).tuples()):
        match = re.fullmatch(r'patient_summary:([1-9][0-9]{0,18})', label)
        if not match:
            continue
        pid = int(match[1])
        with patient_summary_transaction():
            patient = lock_summary_patient(Patient.select().where(Patient.id == pid))
            if patient is None or patient_summary_records(pid).exists():
                continue
            source = Configs.get_or_none((Configs.id == source_id) & (Configs.label == label))
            if source is None:
                continue
            try:
                values = json.loads(source.data)
            except (TypeError, ValueError):
                continue
            if not isinstance(values, dict):
                continue
            Record.create(patient=patient, author=source.author_id, title=PATIENT_SUMMARY_TITLE,
                          sort=PATIENT_SUMMARY_SORT, active=False, data=source.data, contents='', html='',
                          recorddate=source.date, created=source.date, modified=source.date, version=source.version)
            source.label = f'migrated_patient_summary:{pid}'
            source.save(only=[Configs.label])


def save_patient_summary_version(entry, values):
    snapshot = {
        **values,
        '_editor': summary_doctor_name(entry.author),
    }
    previous = model_to_dict(entry, recurse=False, exclude=[Record.id, Record.author, Record.patient])
    previous.update(current=entry, data=json.dumps(snapshot, ensure_ascii=False), active=False)
    Record_old.create(**previous)


def submitted_summary_values(fields):
    values = {}
    doctor_ids = set()
    rich_fields = set(request.form.getlist('summary_rich'))
    for field in fields:
        key, kind = field['key'], field['kind']
        name = 'doctor' if key == 'doctor_id' else key
        value = request.form.get(name, '').strip()
        if kind == 'text':
            if field.get('rich') and key in rich_fields:
                value = {'html': clean_report_html(value)}
            plain = summary_text(value)
            if len(plain) > 3000:
                abort(400, 'Каждое текстовое поле должно содержать не более 3000 символов.')
            if not plain.strip():
                value = ''
        if kind == 'date' and value:
            try:
                value = dt.strptime(value, '%Y-%m-%d').date().isoformat()
            except ValueError:
                abort(400, 'Укажите дату в формате ГГГГ-ММ-ДД.')
        if kind == 'doctor':
            doctor_id = request.form.get(name, type=int)
            if value:
                if doctor_id is None or not 0 < doctor_id < 2**63:
                    abort(400, 'Выберите пользователя из списка.')
                doctor_ids.add(doctor_id)
            value = doctor_id
        values[key] = value
    if doctor_ids and Doctor.select().where(Doctor.id.in_(doctor_ids)).count() != len(doctor_ids):
        abort(400, 'Выберите пользователя из списка.')
    return values


def summary_changes(previous, values):
    changes = {}
    for key, value in values.items():
        old = previous.get(key, None if value is None else '')
        if old == value:
            continue
        if isinstance(old, dict) and isinstance(value, str) and summary_text(old) == value:
            continue
        if isinstance(value, dict) and isinstance(old, str) and summary_html(old) == value['html']:
            continue
        changes[key] = value
    return changes


def summary_prescriptions_enabled(fields):
    return any(field['key'] == PATIENT_SUMMARY_PRESCRIPTION_FIELD and field['active'] for field in fields)


@app.get('/patient/<int:pid>/summary/prescriptions')
@login_required
def print_summary_prescriptions(pid):
    patient = active_patient_or_404(pid)
    fields, _ = patient_summary_schema()
    entry = patient_summary_records(pid).first()
    prescriptions = (json.loads(entry.data).get(PATIENT_SUMMARY_PRESCRIPTION_FIELD)
                     if entry and summary_prescriptions_enabled(fields) else None)
    if not summary_text(prescriptions).strip():
        abort(404, 'Сохранённых назначений нет.')
    return render_template('patient-summary-prescriptions.html', patient=patient, prescriptions=summary_html(prescriptions))


@app.route('/patient/<int:pid>/summary', methods=['GET', 'POST'])
@login_required
def patient_summary(pid):
    patient_query = Patient.active().where(Patient.id == pid)
    summary_query = patient_summary_records(pid)
    conflict = False
    schema_conflict = False
    if request.method == 'POST':
        with patient_summary_transaction():
            patient = lock_summary_patient(patient_query)
            if patient is None:
                abort(404)
            fields, setting = patient_summary_schema()
            schema_version = setting.version if setting else 0
            active_fields = [field for field in fields if field['active']]
            values = submitted_summary_values(active_fields)
            entry = summary_query.first()
            revision = entry.version if entry else 0
            submitted_schema = request.form.get('schema_version', 0, type=int)
            submitted_revision = request.form.get('revision', type=int)
            schema_conflict = submitted_schema != schema_version
            conflict = schema_conflict or submitted_revision != revision
            if not conflict and active_fields:
                previous = json.loads(entry.data) if entry else {}
                changes = summary_changes(previous, values) if entry else values
                if entry is None or changes:
                    data = json.dumps({**previous, **changes}, ensure_ascii=False)
                    if len(data.encode()) > 60_000:
                        abort(400, 'Общие сведения превышают допустимый объём. Сократите текст.')
                    now = dt.now()
                    if entry is None:
                        entry = Record(patient=patient, title=PATIENT_SUMMARY_TITLE, sort=PATIENT_SUMMARY_SORT,
                                       contents='', html='', created=now, recorddate=now)
                    else:
                        save_patient_summary_version(entry, previous)
                    entry.data = data
                    entry.author = g.doctor
                    entry.active = False
                    entry.modified = now
                    entry.version = revision + 1
                    entry.save()
        if not conflict:
            return redirect(url_for('patient_summary', pid=pid, saved=1))
        revision, schema_version = submitted_revision, submitted_schema
    else:
        patient = patient_query.first()
        if patient is None:
            abort(404)
        fields, setting = patient_summary_schema()
        schema_version = setting.version if setting else 0
        active_fields = [field for field in fields if field['active']]
        entry = summary_query.first()
        values = json.loads(entry.data) if entry else {}
        revision = entry.version if entry else 0
    history = [(version, json.loads(version.data)) for version in
               entry.versions.where(Record_old.version < entry.version).order_by(Record_old.version.desc())] if entry else []
    doctor_keys = [field['key'] for field in fields if field['kind'] == 'doctor']
    doctors_by_id = {}
    if doctor_keys:
        saved_doctor_ids = {summary.get(key) for _, summary in history for key in doctor_keys}
        saved_doctor_ids.update(values.get(key) for key in doctor_keys)
        saved_doctor_ids.discard(None)
        doctors = (Doctor.select().where((Doctor.active == 1) | Doctor.id.in_(saved_doctor_ids))
                   .order_by(Doctor.surname, Doctor.name))
        doctors_by_id = {doctor.id: doctor for doctor in doctors}
    print_values = json.loads(entry.data) if conflict and entry else values
    saved_prescriptions = print_values.get(PATIENT_SUMMARY_PRESCRIPTION_FIELD) if entry else None
    today = dt.now().date()
    visit_presets = [(label, (today + relativedelta(months=months)).isoformat())
                     for months, label in PATIENT_SUMMARY_VISIT_PRESETS]
    return render_template('patient-summary.html', patient=patient, summary=values, entry=entry,
                           fields=fields, active_fields=active_fields, revision=revision, doctors=doctors_by_id,
                           schema_version=schema_version, schema_conflict=schema_conflict, history=history,
                           default_rows=PATIENT_SUMMARY_TEXT_ROWS, summary_html=summary_html, summary_text=summary_text,
                           show_prescriptions_print=summary_prescriptions_enabled(fields),
                           visit_presets=visit_presets, has_prescriptions=bool(summary_text(saved_prescriptions).strip()),
                           saved=request.args.get('saved') == '1', conflict=conflict), 409 if conflict else 200


def can_remove_record(record):
    if not record.active or record.sort == PATIENT_SUMMARY_SORT:
        return False
    if is_admin(app, g.doctor):
        return True
    now = dt.now()
    return record.author_id == g.doctor.id and now - tdelta(hours=6) < record.created <= now


@app.post('/record/<int:rid>/remove')
@login_required
def remove_record(rid):
    record = Record.get_or_none((Record.id == rid) & Record.visible())
    if record is None:
        abort(404)
    if not can_remove_record(record):
        abort(403)
    Record.update(active=False).where((Record.id == rid) & Record.visible()).execute()
    return redirect(url_for('records', id=record.patient_id))


@app.route('/recordprint/<rid>', methods=['GET', 'POST'])                                                     # распечатать исследование
@login_required
def recordprint(rid):
    record = Record.get_or_none((Record.id == rid) & Record.visible())
    if record is None:
        abort(404)

    config = print_config_for_user(g.doctor)
    return render_template('record-print.html', record=record, config=config)

@app.route('/recordduplicate/<rid>', methods=['GET', 'POST']) # сделать дубль исследования и открыть его в режиме редактирования
@login_required
def record_duplicate(rid):
    record = Record.get_or_none((Record.id == rid) & Record.visible())
    if record is None:
        abort(404)
    new = model_to_dict(record)
    new.pop("id")
    new['author']=g.doctor
    newrecord=dict_to_model(Record, new)
    newrecord.version=1
    newrecord.recorddate=dt.now()
    newrecord.created=dt.now()
    newrecord.modified=dt.now()
    newrecord.save()
    return redirect(url_for('record', rid=newrecord.id, m='html', n='new'))

        


@app.route('/record/<rid>', methods=['GET', 'POST'])                                                     # исследование
@login_required
def record(rid):
    if rid == '0':
        return 'Записей нет.'
    record = Record.get_or_none((Record.id == rid) & Record.visible())
    if record is None:
        abort(404)
    patient = record.patient
    if request.method == 'POST' and record.author_id != g.doctor.id:
        abort(403)
    mode=request.args.get('m', 'view')
    isnew=request.args.get('n', 'old')

# Echodata 4.0
    
    try:
        echo = json.loads(record.data)
        templateform_id = echo.get('_templateform_id', 'None') # check if it is templateform with id or old record
    except:
        templateform_id = "None"
        

    if templateform_id != 'None':             
        return redirect(url_for("filltemplateform", rid=rid, tid=templateform_id, pid=record.patient.id, n=isnew))

# ^^^ echodata 4.0
               
    if request.method == 'POST' and record.sort == 'JSON':    # модификация исследования JSON JSON
        old = model_to_dict(record)
        old.pop("patient")
        old.pop("author")
        old.pop("id")
        old['current']=record
        Record_old.create(**old)
        record.data = json.dumps(request.form, indent = 4, ensure_ascii=False)
        record.contents = json.dumps({"schema":((json.loads(record.contents))["schema"]),
                                     "value":request.form,
                                     "default": (json.loads(record.contents))["default"]},
                                     ensure_ascii=False)

        record.modified=dt.now()
        record.version += 1
        record.save(only=record.dirty_fields)
        mode = 'view'
        isnew = 'saved'
    elif request.method == 'POST' and record.sort != 'JSON':                              # модификация исследования
        contents = request.form['contents']
        title = request.form['title']
        sort = ordinary_record_sort(request.form['sort'])

        date_str = ' '.join([request.form.get('record_date', "1955-05-05"),              # echodata 4.0
                               request.form.get('record_time', "22:22")])
        recorddate = dt.strptime(date_str, "%Y-%m-%d %H:%M")                             # echodata 4.0

        if mode=='markup':
            html = markdn(contents)
            plain = contents
        elif mode=='html':
            html = clean_report_html(contents)
            plain = html2text.html2text(html)



        old = model_to_dict(record)
        old.pop("patient")
        old.pop("author")
        old.pop("id")
        old['current']=record
        if record.author==g.doctor:  # prohibits to change other's records
            Record_old.create(**old)

            record.html = html
            record.contents = plain
            record.modified=dt.now()
            record.title=title
            record.sort=sort
            record.recorddate=recorddate
            record.version += 1
            record.save(only=record.dirty_fields)
            save_record_attachment(record)
        mode = 'view'
        isnew = 'saved'

    if record.sort == 'JSON':
        jscont = json.loads(record.contents)
        return render_template('record_json.html', record=record, patient=patient, isnew=isnew, \
            mode=mode, can_remove=can_remove_record(record), date_form=date_form(record.recorddate,1,1), time_form=time_form(record.recorddate),
            view=(jscont['default'] if 'default' in jscont else 'json'),
            html=render_clinical_template(record.html, report=jscont['value'])
            )

    return render_template('record.html', record=record, patient=patient, isnew=isnew, \
        mode=mode, can_remove=can_remove_record(record), date_form=date_form(record.recorddate,1,1), time_form=time_form(record.recorddate))    # модификация/просмотр исследования занесены в темплейт (в зависимости от атрибута ?edit )

@app.route('/version/<rid>', methods=['GET', 'POST'])                                                     # исследование
@login_required
def version(rid):
    record = Record.get_or_none((Record.id == rid) & Record.visible())
    if record is None:
        abort(404)
    patient = record.patient
    versions = record.versions

    act = request.args.get('a', '')
    ver = request.args.get('v', 0)
    if (act=='update' and ver!=0):
        if (g.doctor==record.author):
            old = model_to_dict(record)
            old.pop("patient")
            old.pop("author")
            old.pop("id")
            old['current']=record
            Record_old.create(**old)
            version = Record_old.get_or_none((Record_old.id == ver) & (Record_old.current == record))
            if version is None:
                abort(404)
            record.html = version.html
            record.contents = version.contents
            record.data = version.data
            record.modified=dt.now()
            record.title=version.title
            record.sort=ordinary_record_sort(version.sort)
            record.recorddate=version.recorddate
            record.version += 1
            record.save(only=record.dirty_fields)
            return redirect(url_for('record', rid=rid))

    return render_template('versions.html', record=record, patient=patient, \
        versions=versions)             # просмотра версий



@app.route('/newpatient', methods=['GET', 'POST'])            # завести нового больного
@login_required
def newpatient():
    if request.method == 'POST':
        pat={}
        pat['name'] = request.form['name']
        pat['surname'] = request.form['surname']
        pat['fathername'] = request.form['fathername']
        try:
            pat['dob'] = dt.strptime(request.form['record_date'], '%Y-%m-%d')
        except:
            pat['dob'] = dt.strptime('01-01-1900', '%m-%d-%Y')
        try:
            pat['sex'] = request.form['sex']
        except:
            pat['sex'] = '*'
        pat['address'] = request.form['address']
        pat['phone'] = request.form['phone']
        pat['email'] = request.form['email']
        pat['comments'] = request.form['comments']
        pat['uniqueid'] = request.form['uniqueid']

        old = Patient.select().where(
            (Patient.name==pat['name']) &
            (Patient.surname==pat['surname']) &
            (Patient.fathername==pat['fathername']) &
            (Patient.dob==pat['dob']))
        if len(old)==0:
            patient=Patient.create(**pat)
            return redirect(url_for('records', id=patient.id))
        else:
            return 'Такой больной уже есть! %d' % len(old)
    return render_template("newpatient.html", date_form=date_form(dt(year=1900, day=1, month=1), 0, dt.now().year-1900))


@app.route('/editpatient/<pid>', methods=['GET', 'POST'])            # поменять данные больного
@login_required
def edit_patient(pid):
    patient = active_patient_or_404(pid)
    can_edit_name = is_admin(app, g.doctor)
    if request.method == 'POST':
        name_fields = ('name', 'surname', 'fathername')
        submitted_names = {field: request.form[field] for field in name_fields if field in request.form}
        if not can_edit_name and any(value != getattr(patient, field) for field, value in submitted_names.items()):
            abort(403, 'ФИО пациента может изменить только администратор.')
        try:
            dob = dt.strptime(request.form['record_date'], '%Y-%m-%d')
        except ValueError:
            abort(400, 'Укажите дату рождения в формате ГГГГ-ММ-ДД.')

        fields = {field: request.form[field] for field in ('address', 'phone', 'email', 'comments')}
        fields.update(dob=dob, sex=request.form.get('sex', '*'))
        if can_edit_name:
            fields.update(submitted_names)

        Patient.update(**fields).where((Patient.id == patient.id) & (Patient.status == Patient.ACTIVE)).execute()
        patient = active_patient_or_404(pid)

    return render_template("editpatient.html", patient=patient, can_edit_name=can_edit_name, date_form=date_form(patient.dob, 0))




def template_visibility_setting():
    return (Configs.select().where((Configs.author == g.doctor) & (Configs.label == 'template_visibility'))
            .order_by(Configs.id.desc()).first())


def templates_with_author(model):
    return model.select(model, Doctor).join(Doctor)


def visible_new_templates(model, group):
    query = templates_with_author(model).where(model.active)
    setting = template_visibility_setting()
    hidden_ids = json.loads(setting.data).get(group, []) if setting else []
    return query.where(model.id.not_in(hidden_ids)) if hidden_ids else query


@app.route('/newrecord/<id>', methods=['GET', 'POST'])            # выбор нового исследования
@login_required
def newrecord(id):
    templates = [item for item in visible_new_templates(Template, 'legacy') if not is_legacy_print_blank(item.sort)]
    patient = active_patient_or_404(id)

    return render_template("choosetemplate.html", id=id, templates=templates, patient=patient)

@app.route('/newform/<id>', methods=['GET', 'POST'])            # выбор нового исследования/формы (4.0)
@login_required
def newform(id):
    templates = visible_new_templates(TemplateForm, 'excel').order_by(TemplateForm.id.desc())
    patient = active_patient_or_404(id)

    return render_template("choosetemplateform.html", id=id, templates=templates, patient=patient)


@app.route('/chooseform/<id>', methods=['GET', 'POST'])            # завести нового больного
@login_required
def chooseform(id):
    templates = [item for item in visible_new_templates(Template, 'legacy') if is_legacy_print_blank(item.sort)]
    patient = active_patient_or_404(id)

    return render_template("chooseform.html", id=id, templates=templates, patient=patient)



@app.route('/templateforms', methods=['GET', 'POST'])            # шаблоны
@login_required
def templateforms():
    templateforms = templates_with_author(TemplateForm).where(TemplateForm.active)
    return render_template("templateforms.html", templateforms=templateforms,
                           can_manage_all=is_admin(app, g.doctor))


@app.route('/opentemplateform/<id>', methods=['GET', 'POST'])            # шаблоны
@login_required
def opentemplateform(id):
    try:
        templateform = TemplateForm.get((TemplateForm.id == id) & TemplateForm.active)
    except:
        return(f'No form {id}')
    echo = {}
    is_print = request.args.get("print") == "yes"
    if request.method=='POST':
        echo = {k: v for k, v in request.form.items() if k != 'csrf_token'}
    if is_print:
  #      return templateform.template_print
        return render_clinical_template(templateform.template_print, echo=echo)

    return render_clinical_template(templateform.template_html, echo=echo)





@app.route('/templates', methods=['GET', 'POST'])            # шаблоны
@login_required
def templates():
    templates = list(templates_with_author(Template).where(Template.active))
    editable_ids = {item.id for item in templates if can_edit_legacy_template(item)}
    return render_template("templates.html", templates=templates, editable_ids=editable_ids)


# 29-10-2025 4.0. new and edit templateform
@app.route('/newtemplateform/<int:id>', methods=['GET', 'POST'])
@login_required
def newtemplateform(id=0):
    template = TemplateForm.get_or_none((TemplateForm.id == id) & TemplateForm.active) if id else None
    if id and template is None:
        abort(404)
    if template is not None and template.author_id != g.doctor.id and not is_admin(app, g.doctor):
        abort(403)
    if request.method == 'POST':
        file = request.files.get('file')
        if template is None or (file and file.filename):
            validate_xlsx_upload(file)
            filename = unique_secure_filename(file.filename)
            path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            file.save(path)
            try:
                built = form_from_xlsx(path, title='', header=request.form.get('title', ''), description=request.form.get('description', ''))
                if built['check'] != 'ok':
                    raise ValueError(built['check'])
            except Exception:
                os.remove(path)
                raise
        else:
            filename, built = template.xlsx_file, None
        with db.atomic():
            if template is None:
                template = TemplateForm(created=dt.now(), author=g.doctor, version=0)
            for field in ['title', 'sort', 'description', 'comments']:
                setattr(template, field, request.form.get(field, ''))
            template.title = template.title or filename
            template.sort = ordinary_record_sort(template.sort or 'исследование')
            template.modified = dt.now()
            template.xlsx_file = filename
            template.version += 1
            if built:
                template.template_html, template.template_print = built['html'], built['printable']
            if id:
                template.save(only=template.dirty_fields)
            else:
                template.save()
        return redirect(url_for('templateforms'))
    return render_template('newtemplateform.html', templateform=template or {'title':'', 'sort':'', 'description':'', 'comments':'', 'id':''})


def is_legacy_print_blank(sort):
    return 'бланк' in sort.casefold()


def legacy_template_requires_admin(sort):
    return sort.strip().casefold() == 'json' or is_legacy_print_blank(sort)


def can_edit_legacy_template(template):
    return is_admin(app, g.doctor) or (
        template.author_id == g.doctor.id and not legacy_template_requires_admin(template.sort))


def legacy_template_fields():
    fields = {key: request.form.get(key, '') for key in ('title', 'sort', 'comments', 'contents')}
    fields['title'] = fields['title'].strip()
    fields['sort'] = ordinary_record_sort(fields['sort'].strip())
    if not fields['title'] or len(fields['title']) > 255 or len(fields['sort']) > 255:
        abort(400, 'Введите название шаблона и проверьте длину названия и типа (до 255 символов).')
    if legacy_template_requires_admin(fields['sort']) and not is_admin(app, g.doctor):
        abort(403, 'Типы JSON и «Бланк» может редактировать только администратор.')
    return fields


@app.route('/newtemplate', methods=['GET', 'POST'])            # новый шаблон
@login_required
def newtemplate():
    if request.method == 'POST':
        fields = legacy_template_fields()
        if Template.select().where(Template.title == fields['title']).exists():
            abort(409, 'Такой шаблон уже есть.')
        now = dt.now()
        Template.create(**fields, created=now, modified=now, author=g.doctor)
        return redirect(url_for('templates'))

    return render_template("newtemplate.html")


@app.route('/templatesconfig')
@login_required
def templatesconfig():
    return render_template('templates-bi.html')



@app.route('/edittemplate/<int:id>', methods=['GET', 'POST'])            # редактировать старый шаблон
@login_required
def edittemplate(id):
    template = Template.get_or_none((Template.id == id) & Template.active)
    if template is None:
        abort(404)
    if not can_edit_legacy_template(template):
        abort(403)
    if request.method == 'POST':
        fields = legacy_template_fields()
        if Template.select().where((Template.title == fields['title']) & (Template.id != id)).exists():
            abort(409, 'Такой шаблон уже есть.')
        Template_old.create(title=template.title, sort=template.sort, comments=template.comments,
            contents=template.contents, modified=template.modified, created=template.created,
            author=template.author, current=template, active=template.active, version=template.version)
        for field, value in fields.items():
            setattr(template, field, value)
        template.modified = dt.now()
        template.version += 1
        template.save(only=template.dirty_fields)
        return redirect(url_for('edittemplate', id=id))

    return render_template("edittemplate.html", template=template)


def remove_owned_template(model, template_id):
    template = model.get_or_none((model.id == template_id) & model.active)
    if template is None:
        abort(404)
    if template.author_id != g.doctor.id:
        abort(403)
    model.update(active=False).where((model.id == template_id) & model.active).execute()


@app.post('/templates/<int:template_id>/remove')
@login_required
def remove_template(template_id):
    remove_owned_template(Template, template_id)
    return redirect(url_for('templates'))


@app.post('/templateforms/<int:template_id>/remove')
@login_required
def remove_template_form(template_id):
    remove_owned_template(TemplateForm, template_id)
    return redirect(url_for('templateforms'))


@app.route('/prefilltemplateform/<tid>/<pid>/<rid>', methods=['GET', 'POST'])
@login_required
def prefilltemplateform(tid='0', pid='0', rid='0'):
    patient = active_patient_or_404(pid)
    template = TemplateForm.get_or_none((TemplateForm.id == tid) & TemplateForm.active)
    if not template:
        abort(404)
    PrefillDraft.delete().where(PrefillDraft.created < dt.now()-tdelta(hours=1)).execute()
    if request.method == 'POST':
        draft = PrefillDraft.get_or_none((PrefillDraft.token == request.form.get('draft', '')) &
                    (PrefillDraft.author == g.doctor) & (PrefillDraft.patient == patient) & (PrefillDraft.template == template))
        if draft is None or request.form.get('confirm_patient') != 'yes':
            abort(400, 'Confirm the selected study and patient')
        session['prefill_token'] = draft.token
        return redirect(url_for('filltemplateform', tid=tid, pid=pid, rid=rid))
    uid = request.args.get('UUID', '')
    if uid:
        srs = retrieve_comprehensive_srs(server_ip=get_dicom_settings()['dicom_server'], server_aet=get_dicom_settings()['dicom_aet'],
              study_instance_uid=uid, client_aet=get_dicom_settings()['dicom_client'], port=get_dicom_settings()['dicom_port'])
        if len(srs) != 1:
            abort(409, 'Expected one SR report. Select a study with one report; multiple reports require explicit reconciliation.')
        metadata = srs[0].copy()
        observations = unique_decode(metadata.pop('content')['observations'])
        conf = Configs.get_or_none(Configs.label == 'dicom_conversion_table')
        if not conf:
            abort(400, 'Upload the DICOM conversion table in settings first')
        filename = json.loads(conf.data).get('filename', '')
        if not filename:
            abort(400, 'No DICOM conversion table')
        warnings = []
        echo, values = dicom_to_echo(observations, metadata, os.path.join(app.config['UPLOAD_FOLDER'], filename),
                                    warnings=warnings)
        draft = PrefillDraft.create(token=uuid4().hex, author=g.doctor, patient=patient, template=template,
                                   payload=json.dumps(echo))
        return render_template('confirm_dicom.html', draft=draft, patient=patient, metadata=metadata,
                               values=values, warnings=warnings)
    studies = get_studies(get_dicom_settings()['dicom_server'], get_dicom_settings()['dicom_aet'], get_dicom_settings()['dicom_client'], port=get_dicom_settings()['dicom_port'])
    return render_template('dicom_studies_select.html', studies=studies or [])


@app.route('/templateform_raw/<tid>', methods=['GET', 'POST'])
def templateform_raw(tid='0'):
    try:
        templateform = TemplateForm.get(id=tid)
    except:
        return(f'No form {tid}')
    return(html_escape(templateform.template_html))
#$#$#$#$#$


@app.route('/filltemplateform/<tid>/<pid>/<rid>', methods=['GET', 'POST'])            # заполнить шаблон на исследование (tid -- номер шаблона, pid -- номер пациента)
@login_required
def filltemplateform(tid='0', pid='0', rid='0'):
    try:
        templateform = TemplateForm.get(id=tid)
    except:
        return(f'No form {tid}')
    if rid == '0' and not templateform.active:
        abort(404)
    patient = active_patient_or_404(pid)

    echo = {}
    token = session.pop('prefill_token', None)
    if token:
        draft = PrefillDraft.get_or_none((PrefillDraft.token == token) & (PrefillDraft.author == g.doctor) &
                (PrefillDraft.patient == patient) & (PrefillDraft.template == templateform) &
                (PrefillDraft.created > dt.now()-tdelta(hours=1)))
        if draft is None:
            abort(409, 'The prefill selection expired or belongs to a different patient/form')
        echo = json.loads(draft.payload)
        draft.delete_instance()
    selected_record = None
    if rid != '0':
        selected_record = Record.get_or_none((Record.id == rid) & Record.visible())
        if selected_record is None or selected_record.patient_id != patient.id:
            abort(404)
        if request.method == 'POST' and selected_record.author_id != g.doctor.id:
            abort(403)

    n = request.args.get("n", "new")
    is_old = n == "old"

    rec = None
    if request.method=='POST':
        echo = {k: v for k, v in request.form.items() if k != 'csrf_token'}
        echo['_templateform_id']=tid
        if rid=='0':
            
            rec = Record.create(patient=patient, 
                                title=echo.get('_title', templateform.title), 
                                sort=ordinary_record_sort(echo.get('_sort', templateform.sort)),
                                html = "",
                                data = json.dumps(echo),
                                recorddate = dt.strptime(f"{echo['_date']} {echo['_time']}", "%Y-%m-%d %H:%M"),                      
                                contents = "",
                                created=dt.now(), modified=dt.now(), author=g.doctor)
            rec.html = render_clinical_template(templateform.template_print, echo=echo,
                                          patient=patient, 
                                          record=rec
                                         )
            rec.contents= html2text.html2text(rec.html)
            rec.save()
        if rid!='0':
            rec = selected_record

            old = model_to_dict(rec)
            old.pop("patient")
            old.pop("author")
            old.pop("id")
            old['current']=rec
            if rec.author==g.doctor:  # prohibits to change other's records
                Record_old.create(**old)
                html = render_clinical_template(templateform.template_print, echo=echo, patient=patient,
                                              record=rec)

                rec.html=html
                rec.data = json.dumps(echo)
                rec.contents = html2text.html2text(html)
                rec.title = echo['_title']
                rec.sort = ordinary_record_sort(echo['_sort'])
                rec.recorddate = dt.strptime(f"{echo['_date']} {echo['_time']}", "%Y-%m-%d %H:%M")
                rec.modified = dt.now()
                rec.version+=1
                rec.save(only=rec.dirty_fields)
        return redirect(url_for("filltemplateform", rid=rec.id, pid=pid, tid=tid, n= n))
    else: # request not post
        if selected_record is not None:
            rec = selected_record
            echo = {**json.loads(rec.data), **echo}
        else:
            rec={'recorddate': dt.now(),
                 'title': templateform.title, 
                 'sort': templateform.sort,
                 'id': 0}
    if is_old:
        config = print_config_for_user(g.doctor)
        return render_template("record_form_print.html", record=rec, config=config,
                               can_remove=selected_record is not None and can_remove_record(selected_record))
    echo['_SIGNATURE'] = g.doctor.signature
#    return html_escape(templateform.template_html)
    return render_clinical_template(templateform.template_html, echo=echo, patient=patient, record=rec,
                                    can_remove=selected_record is not None and can_remove_record(selected_record))
    

@app.route('/filltemplate/<tid>/<pid>', methods=['GET', 'POST'])            # заполнить шаблон на исследование (tid -- номер шаблона, pid -- номер пациента)
@login_required
def filltemplate(tid=0, pid=0):
    template = Template.get_or_none((Template.id == tid) & Template.active)
    if template is None:
        abort(404)
    ordinary_record_sort(template.sort)
    patient = active_patient_or_404(pid)
    if template.contents.strip() == '$RTE':
        if request.method == 'POST':
            try:
                recorddate = dt.strptime(request.form['record_date'] + ' ' + request.form['record_time'],
                                         '%Y-%m-%d %H:%M')
            except (ValueError, TypeError):
                abort(400, 'Некорректная дата консультации')
            content = clean_report_html(request.form.get('contents', ''))
            rec = Record.create(patient=patient, title=template.title, sort=template.sort,
                html=content, contents=html2text.html2text(content), data='{}',
                recorddate=recorddate, created=dt.now(), modified=dt.now(), author=g.doctor)
            save_record_attachment(rec)
            return redirect(url_for('record', rid=rec.id, m='view', n='new'))
        return render_template('filltemplate.html', richtext=True, patient=patient, template=template,
            date_form=date_form(dt.now(), 1, 1), time_form=time_form(dt.now()))
    if request.method == 'POST' and template.sort=='JSON':       # новая запись JSON JSON (POST)
        record={}

        record['data'] = json.dumps(request.form, indent = 4, ensure_ascii=False)
        record['contents'] = json.dumps({"schema":((json.loads(template.contents))["schema"]),
                                     "value":request.form,
                                     "default": (json.loads(template.contents))["default"]}, ensure_ascii=False)
        record['html'] = (json.loads(template.contents))["html"]
        rec = Record.create(patient=patient, title=template.title,  sort=template.sort,\
            **record, recorddate=dt.now(), created=dt.now(), modified=dt.now(), author=g.doctor)
        return redirect(url_for('record', rid=rec.id, m='view', n='new'))
    if template.sort == 'JSON':
        return render_template("filltemplate_json.html", patient=patient, template=template,
                               date_form=date_form(dt.now(), 1, 1), time_form=time_form(dt.now()))
    field_sources = {}
    form = template_to_form(template.contents, patient, field_sources=field_sources)
    has_rich_fields = '$RTE' in field_sources.values()
    if request.method == 'POST':
        payload = legacy_template_submission(request.form, field_sources)
        record = templatedata_to_record(json.dumps(payload), field_sources=field_sources)
        observations = record.pop('datarecords')
        rec = Record.create(patient=patient, title=template.title,  sort=template.sort,\
            **record, created=dt.now(), modified=dt.now(), author=g.doctor)
        for datarec in observations:
            Datarecord.create(author=g.doctor, patient=patient, record=rec,
                              **datarec, created=dt.now(), modified=dt.now())
        if has_rich_fields:
            save_record_attachment(rec)
        return redirect(url_for('record', rid=rec.id, m='view', n='new'))
    return render_template("filltemplate.html", form=form, has_rich_fields=has_rich_fields,
                           patient=patient, template=template, date_form=date_form(dt.now(), 1, 1),
                           time_form=time_form(dt.now()))



@app.route('/fillform/<tid>/<pid>', methods=['GET', 'POST'])            # заполнить одноразовый бланк
@login_required
def fillform(tid=0, pid=0):
    template = Template.get_or_none((Template.id == tid) & Template.active)
    if template is None or not is_legacy_print_blank(template.sort):
        abort(404)
    patient = active_patient_or_404(pid)
    return render_clinical_template(template.contents, patient=patient, datetime=dt.now())



def yn(data, s, default=''):                 # get data from dict without errors ('' in case of no data)
    if s in data: return data[s]
    return default

def template_to_form(template, patient=patient, datajson='{}', *, field_sources=None):
    form = []
    fields= []
    datafields = []
    catchdata=0
    if datajson=='': datajson='{}'
    data = json.loads(datajson)

    f_hidden='<input type="hidden" name="{name}" value="{value}">{visible}'
    f_radio ='&nbsp;<label><input type="radio" {checked} name="{name}" value="{value}" ondblclick="this.checked=false">&nbsp;{visible}</label>'
    f_checkbox ='&nbsp;<label><input type="checkbox" {checked} name="{name}" value="{value}">&nbsp;{visible}</label>'
    f_option = '<option value="{value}" {selected}>{visible}</option>'
    f_text = '&nbsp;<input type="text" name="{name}" value="{value}" size={size}>'
    f_textarea = '<br><textarea name="{name}" rows={rows} style="width:100%">{value}</textarea>'
    f_nondisplayed="""<h4 onclick="showhide('{id}')" style="color:blue;"><span id="{id}s">&#9205;</span> {title}</h4><span id="{id}" style="border-left-style: solid;border-left-color:blue;padding-left:1em;display:none;">"""

    last = 'b'  # первая буква последней строки
    i = 0
    k = 0
    upload = 0
    titles=1
    catchdata=0
    lines = template.split('\n')
    for linea in lines:
        k=i
        line = linea+' '
        if line[0]==' ' : line='_'
        line=line.strip()
        if line=='': line='_'


        if last=='\\' and line[0]!='\\':
            form.append('</select>')    # закрыть набор select если предыдущая строка была опцией, а дальшей нет


        if line[0]=='p':
            form.append(f_hidden.format(name='item'+str(i), value='p'*len(line), visible='<br>'*len(line)))
        elif line[0]=='_':
            form.append('<br>'*len(line))
        elif line[0] == '@':                                                                # поля данных
            string=''
            if line[1:]=='patientname': string = patient.name
            elif line[1:]=='patientsurname': string = patient.surname
            elif line[1:]=='patientfathername': string = patient.fathername
            elif line[1:]=='patientage': string = format_datetime(patient.dob, 'age')
            elif line[1:]=='signature': string = g.doctor.signature
            elif line[1:]=='date': string = format_datetime(dt.now(), 'datefull')
            elif line[1:]=='time': string = format_datetime(dt.now(), 'timefull')
            form.append(f_hidden.format(value=html_escape('='+string), name='item'+str(i),
                                        visible=safe_html(string.replace('\n', '<br>'))))
        elif line[0] in '][':            # открытие или закрытие группы
            form.append(f_hidden.format(value=line[0], name='item'+str(i), visible=safe_html(line[1:])))
        elif line[0] in '>=':            # константы
            label = legacy_bold_label(line[1:])
            visible = '<hr>' if line == '>___' else legacy_bold_html(label) if label else safe_html(line[1:])
            form.append(('<br>' if line[0]=='>' else '')+f_hidden.format(
                value=html_escape(line), name='item'+str(i), visible=visible))
        elif line[0]=='+':
            form.append(f_checkbox.format(name='item'+str(i), value=html_escape(line), visible=safe_html(line[1:]),
                        checked=('checked' if yn(data, 'item'+str(i))==line else '')))
        elif line[0]=='-':
            if last == '-': i -= 1
            form.append(f_radio.format(name='item'+str(i), value=html_escape(line), visible=safe_html(line[1:]),
                        checked=('checked' if yn(data, 'item'+str(i))==line else '')))
        elif line[0]=='#':
            form.append(f_text.format(name='item'+str(i), value=html_escape(yn(data, 'item'+str(i))), size=len(line.split('#'))))
        elif line == '$RTE':
            value = clean_report_html(yn(data, 'item'+str(i)))
            form.append(f'<br><textarea id="item{i}" name="item{i}" rows="9" style="width:100%" '
                        f'data-legacy-rich aria-label="Форматированный текст">{html_escape(value)}</textarea>')
        elif line[0]=='$':
            try:
                form.append(f_textarea.format(name = 'item'+str(i), rows=int(line[1]), value=html_escape(yn(data, 'item'+str(i)))))
            except:
                form.append(f_textarea.format(name = 'item'+str(i), rows=1, value=html_escape(yn(data, 'item'+str(i)))))
        elif line[0]=='\\':
            if last!='\\':
                form.append(f'<select name="item{i}">')
            else:
                i -= 1
            form.append(f_option.format(value=html_escape(line), visible=html_escape(line[1:]),
                                        selected='selected' if yn(data, 'item'+str(i)) == line else ''))
        elif line[0]=='{':
            heading = LegacyTemplateHeading.parse(line)
            form.append(f_hidden.format(value=html_escape(line), name='item'+str(i),
                visible=heading.to_html(anchor=titles)))
            titles+=1
        elif line[0] in ' \r':
            form.append('<br>')
        elif line[0] == '!' and catchdata==0:
            form.append(f_hidden.format(value=html_escape(line), name='data'+str(i), visible=''))
            datafields.append('data'+str(i))
            catchdata=1
        elif line[0] == '(':
            form.append(f_nondisplayed.format(id='disp'+str(i), title=safe_html(line[1:])))
        elif line[0] == ')':
            form.append('</span>')


        if line[0] in '{p\\@][>=+-#$>=':
            if k == i:
                field = 'item' + str(i)
                fields.append(field)
                if field_sources is not None:
                    field_sources[field] = line
            catchdata=0
            i+=1
            last = line[0]

    if last == '\\':
        form.append('</select>')
    form.append(f_hidden.format(name='fields', value='|'.join(fields), visible=''))
    form.append(f_hidden.format(name='datafields', value='|'.join(datafields), visible=''))
    form.append(f_hidden.format(name='patient_id', value=patient.id, visible=''))

    return '\n'.join(form)


def legacy_template_submission(form, field_sources):
    payload = {key: value for key, value in form.items() if key != 'csrf_token'}
    for field, source in field_sources.items():
        if source == '@signature':
            payload[field] = '=' + g.doctor.signature
        elif source == '$RTE':
            payload[field] = clean_report_html(payload.get(field, ''))
    return payload


def legacy_bold_label(value):
    match = re.fullmatch(r"\*\*\s*(.+?)\s*\*\*\s*(:?)", value.strip())
    return match.groups() if match else None


def legacy_bold_html(label):
    title, suffix = label
    return f'<strong>{html_escape(title)}</strong>{suffix}'


class LegacyRenderedBlock(NamedTuple):
    text: str
    html: str


class LegacyTemplateHeading(NamedTuple):
    title: str
    size: str = ''

    @classmethod
    def parse(cls, line):
        size, separator, title = line[1:].partition('}')
        if separator and size in ('small', 'large'):
            return cls(title.strip(), size)
        return cls(line[1:])

    def to_html(self, anchor=None):
        label = html_escape(self.title)
        if anchor is not None:
            label = f'<a name="tit{anchor}">{label}</a>'
        size_class = f' class="status-heading-{self.size}"' if self.size else ''
        return f'<h3{size_class}>{label}</h3>'


def format_legacy_record_text(fragments):
    text = ''.join(fragment if fragment == '\n' else fragment + ' ' for fragment in fragments)
    text = text.strip().replace('\r', '').replace(' \n', '\n').replace('\n ', '\n')
    text = text.replace(',\n', '.\n').replace('\n.', '\n').replace(',.', '.').replace('..', '.')
    return text.replace(' ,', ',').replace(':,', ':').replace(':.', ':')


def legacy_record_fragments(data, fields, sources):
    sections = [[]]
    has_value = [False]

    def close_group():
        section = sections.pop()
        if has_value.pop():
            sections[-1].extend(section)
            has_value[-1] = True

    for field in fields:
        value = yn(data, field).strip()
        source = sources.get(field, '')
        if not value:
            continue
        if source == '$RTE' or source == '@signature':
            if source == '@signature':
                value = value.removeprefix('=').replace('\n', '<br>')
            html = clean_report_html(value)
            plain = html2text.html2text(html).strip()
            if plain:
                sections[-1].append(LegacyRenderedBlock(plain, f'<div>{html}</div>'))
                has_value[-1] = True
        elif source.startswith(('#', '$')):
            sections[-1].append(value)
            has_value[-1] = True
        elif value[0] == '[':
            sections.append([])
            has_value.append(False)
        elif value[0] == ']':
            if len(sections) > 1:
                close_group()
        elif value[0] == '{':
            sections[-1].append(LegacyTemplateHeading.parse(value))
        elif value[0] in '>=@':
            label = legacy_bold_label(value[1:])
            if value[0] == '>' and label:
                title, suffix = label
                sections[-1].append(LegacyRenderedBlock(f'**{title}**{suffix}', f'<p>{legacy_bold_html(label)}</p>'))
            elif value == '>___':
                sections[-1].append(LegacyRenderedBlock('___', '<hr>'))
            else:
                sections[-1].append(('\n' if value[0] == '>' else '') + value[1:])
        elif value[0] == 'p':
            sections[-1].append('<p><br></p>' * len(value))
        else:
            text = value[1:] if value[0] in '+-\\' else value
            if text:
                sections[-1].append(text)
                has_value[-1] = True
    while len(sections) > 1:
        close_group()
    return sections[0]


def render_legacy_record_fragments(fragments):
    plain = []
    report = []
    pending = []

    def render_text():
        if not pending:
            return
        lines = format_legacy_record_text(pending).split('\n')
        markdown_lines = []
        previous_list = False
        for line in lines:
            is_list = bool(re.match(r'^(?:\d+\.|[-+*])\s+', line))
            if is_list != previous_list and markdown_lines and markdown_lines[-1].strip() and line.strip():
                markdown_lines.append('')
            markdown_lines.append(line)
            previous_list = is_list
        for i in range(len(markdown_lines) - 1):
            if markdown_lines[i] and markdown_lines[i + 1]:
                markdown_lines[i] += '  '
        report.append(markdn('\n'.join(markdown_lines)))
        pending.clear()

    for fragment in fragments:
        if isinstance(fragment, LegacyTemplateHeading):
            fragment = LegacyRenderedBlock(fragment.title, fragment.to_html())
        if isinstance(fragment, LegacyRenderedBlock):
            render_text()
            plain.append(f'\n\n{fragment.text}\n')
            report.append(fragment.html)
        else:
            plain.append(fragment)
            pending.append(fragment)
    render_text()
    return format_legacy_record_text(plain), '\n'.join(report)


def templatedata_to_record(datastring, *, field_sources=None):  # text, date, datarecords
    try:
        data = json.loads(datastring)
    except:
        return ''
    fields = data['fields']
    datafields = data['datafields']

    fragments = legacy_record_fragments(data, fields.split('|'), field_sources or {})
    contents, report_html = render_legacy_record_fragments(fragments)
    data_results = [
        [yn(data, field).strip(), yn(data, field.replace('data', 'item')).strip()]
        for field in datafields.split('|')
    ]

    year = int(yn(data, 'year', dt.now().year))
    month = int(yn(data, 'month', dt.now().month))
    day = int(yn(data, 'day', dt.now().day))
    hour = int(yn(data, 'hour', dt.now().hour))
    minute = int(yn(data, 'minute', dt.now().minute))
    if 'record_date' in data or 'record_time' in data:
        date = dt.strptime(data.get('record_date', '') + ' ' + data.get('record_time', ''), '%Y-%m-%d %H:%M')
    else:
        date = dt(year=year, month=month, day=day, hour=hour, minute=minute)

    record = {}
    record['contents'] = contents
    record['recorddate'] = date
    record['data']=str(data_results)
    record['html'] = report_html


    datarecords=[]

    for datarec in data_results:                   # внесение данных
        descriptor=datarec[0].split('|')
        if len(descriptor)>5 and datarec[1]!='':
            try:
                value = float(datarec[1].replace(',', '.'))
                low = float(descriptor[1].replace(',', '.'))
                high = float(descriptor[2].replace(',', '.'))
                text='-x-'
            except:
                value = low = high = 0
                text = datarec[1]
            try:
                low = float(descriptor[1].replace(',', '.'))
                high = float(descriptor[2].replace(',', '.'))
            except:
                low=high=0
            try:
                datarecords.append({
                    'name': descriptor[0],
                    'value': value,
                    'text': text,
                    'low': low,
                    'high': high,
                    'units': descriptor[3],
                    'sample': descriptor[4],
                    'test': descriptor[5],
                    'date': date})
            except:
                return render_template('print.html', text='Ошибка при анализе данных: '+str(data))
    record['datarecords']=datarecords

    return record

@app.route('/userconfig/', methods=['GET', 'POST'])            # настройки пользователя
@login_required
def userconfig():
    return render_template("userconfig-bi.html")



@app.route('/users')
@admin_required
def users():
    users = Doctor.select()
    return render_template('users.html', users=users)


@app.route('/users/new', methods=['GET', 'POST'])
@admin_required
def newuser():
    values, error = {}, ''
    if request.method == 'POST':
        fields = ['email', 'name', 'surname', 'profession', 'specialty', 'ward', 'phone', 'role']
        values = {key: request.form.get(key, '').strip() for key in fields}
        password = request.form.get('password', '')
        try:
            if password != request.form.get('password1', ''):
                raise ValueError('Пароли не совпадают.')
            if not 12 <= len(password) <= 1024:
                raise ValueError('Пароль должен содержать от 12 до 1024 символов.')
            if any(len(value) > 255 for value in values.values()) or not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', values['email']):
                raise ValueError('Проверьте адрес электронной почты и длину полей (до 255 символов).')
            if values['role'] not in ('physician', 'nurse', 'admin'):
                raise ValueError('Выберите роль пользователя.')
            email = values['email'].lower()
            if values['role'] != 'admin' and email in app.config['admins']:
                raise ValueError('Этот адрес зарезервирован для администратора.')
            if Doctor.select().where(fn.LOWER(Doctor.email) == email).exists():
                raise ValueError('Пользователь с таким адресом уже существует.')
            from manage import create_user
            with db.atomic():
                user = create_user(__import__(__name__), email, password, values['role'] == 'admin')
                for key in ['name', 'surname', 'profession', 'specialty', 'ward', 'phone']:
                    setattr(user, key, values[key])
                user.privileges = values['role']
                user.save()
        except ValueError as exc:
            error = str(exc)
        else:
            return redirect(url_for('users'))
    return render_template('newuser.html', values=values, error=error), 400 if error else 200




@app.route('/login', methods=['GET', 'POST'])                                   # LOGIN Залогиниться
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip().lower()
        password = request.form.get('password', '')
        doc = Doctor.select().where(fn.LOWER(Doctor.email) == username).first()
        if doc and doc.active and check_password(doc.passwordhash, password):
            if not doc.passwordhash.startswith('scrypt:'):
                doc.passwordhash = hash_password(password)
                doc.save(only=[Doctor.passwordhash])
            session.clear()
            newsession = Session.create(whose=doc, beginning=dt.now(), end=dt.now()+tdelta(hours=1), ip=request.remote_addr or '')
            session.update(username=doc.email, stored=newsession.id)
            session.permanent = True
            return redirect(safe_next(request.form.get('nexturl', '/index')))
        return render_template('login.html', error='Неверный адрес или пароль.', nexturl=safe_next(request.form.get('nexturl', '/index')), email=username), 401
    return render_template('login.html', error=request.args.get('error', ''),
                           nexturl=safe_next(request.args.get('nexturl', '/index')),
                           email=request.args.get('email', ''), message=request.args.get('message', ''))


@app.route('/logout', methods=['GET', 'POST'])
def logout():
    Session.update(status=False, end=dt.now()).where(Session.id == session.get('stored', 0)).execute()
    session.clear()
    g.doctor = None
    return redirect(url_for('login'))




@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if not app.config['ALLOW_SIGNUP'] or not app.config['code_word']:
        return render_template('message.html', text='Регистрация закрыта. Обратитесь к администратору.'), 403
    if request.method == 'POST':
        data = request.form
        if not __import__('hmac').compare_digest(data.get('code', ''), app.config['code_word']):
            abort(403, 'Invalid invitation code')
        password = data.get('password', '')
        if len(password) < 12 or len(password) > 1024 or password != data.get('password1'):
            abort(400, 'Passwords must match and contain at least 12 characters')
        email = data.get('email', '').strip().lower()
        if not email or '@' not in email or Doctor.select().where(fn.LOWER(Doctor.email) == email).exists():
            abort(400, 'Invalid or existing email')
        fields = {k: data.get(k, '').strip() for k in ['name', 'surname', 'profession', 'specialty', 'signature', 'ward', 'phone']}
        # An invitation cannot grant administration; use admin account creation or the CLI.
        if email in app.config['admins']:
            abort(403, 'Administrator accounts must be created through the CLI')
        Doctor.create(**fields, email=email, active=1, privileges='physician', passwordhash=hash_password(password))
        return redirect(url_for('login', email=email))
    return render_template('signup.html')


@app.route('/useredit', methods=['GET', 'POST'])
@login_required
def useredit():
    doc=g.doctor
    active_wards = list(Ward.select().where(Ward.active).order_by(Ward.title, Ward.id))
    active_ward_ids = {str(item.id) for item in active_wards}
    preference = default_ward_setting(doc)
    default_ward_id = preference.data if preference is not None else ''
    if request.method == 'POST' and 'default_ward' in request.form:
        ward_id = request.form['default_ward']
        if ward_id and ward_id not in active_ward_ids:
            abort(400, 'Выберите действующее отделение.')
        if ward_id != default_ward_id:
            if preference is None:
                preference = Configs(author=doc, label='default_ward', version=0)
            preference.data = ward_id
            preference.date = dt.now()
            preference.version += 1
            preference.save()
        return redirect(url_for('useredit', ward_saved=1, _anchor='default-ward'))
    if request.method == 'POST':
        data=request.form.to_dict()
        if check_password(doc.passwordhash, data['oldpassword']):
            validate_email_change(doc, data.get('email', ''))
            doc.name=data['name'].strip()
            doc.surname=data['surname'].strip()
            doc.email=data['email'].strip().lower()
            doc.phone=data['phone'].strip()
            doc.profession=data['profession']
            doc.specialty=data['specialty']
            doc.signature=data['signature']
            doc.ward=data['ward']
            if data['password'] and (data['password'] != data['password1'] or not 12 <= len(data['password']) <= 1024):
                abort(400, 'Passwords must match and contain at least 12 characters')
            if data['password']==data['password1'] and data['password']!='':
                doc.passwordhash = hash_password(data['password'])
            doc.save()
            session['username'] = doc.email
    return render_template('useredit.html', doc=doc, active_wards=active_wards,
                           default_ward_id=default_ward_id if default_ward_id in active_ward_ids else '',
                           ward_saved=request.args.get('ward_saved') == '1')

@app.route('/userprint', methods=['GET', 'POST'])
@login_required
def userprint():
    clinic = clinic_print_config()
    config, use_private = private_print_config(g.doctor, clinic)
    if request.method == 'POST':
        config = {field: request.form.get(field, '').strip() for field in PRINT_FIELDS}
        config['enabled'] = request.form.get('use_private') == 'on'
        settings = Configs.get_or_none((Configs.author == g.doctor) & (Configs.label == 'private_print'))
        if settings is None:
            settings = Configs(author=g.doctor, label='private_print', version=0)
        settings.data = json.dumps(config, ensure_ascii=False)
        settings.date = dt.now()
        settings.version += 1
        settings.save()
        return redirect(url_for('userprint', saved=1))
    return render_template('userprint.html', config=config,
                           use_private=use_private, clinic_config=clinic,
                           saved=request.args.get('saved') == '1')




'''    author = ForeignKeyField(Doctor, backref='config')
    head = TextField()
    footer = TextField()
    hospital = CharField()
    ward = CharField()
    templates = TextField()
    default = BooleanField(default=False)'''


@app.route('/usertemplates', methods=['GET', 'POST'])
@login_required
def usertemplates():
    setting = template_visibility_setting()
    hidden = json.loads(setting.data) if setting else {}
    groups = [
        ('legacy', 'Шаблоны (старые)', list(templates_with_author(Template).where(Template.active).order_by(Template.title))),
        ('excel', 'Формы (новые)', list(templates_with_author(TemplateForm).where(TemplateForm.active).order_by(TemplateForm.title))),
    ]
    if request.method == 'POST':
        for key, _, forms in groups:
            allowed = {str(form.id): form.id for form in forms}
            listed = {allowed[value] for value in request.form.getlist(key + '_listed') if value in allowed}
            checked = {allowed[value] for value in request.form.getlist(key) if value in allowed}
            hidden[key] = sorted((set(hidden.get(key, [])) - listed) | (listed - checked))
        if setting is None:
            setting = Configs(author=g.doctor, label='template_visibility', version=0)
        setting.data = json.dumps(hidden)
        setting.date = dt.now()
        setting.version += 1
        setting.save()
        return redirect(url_for('usertemplates', saved=1))
    return render_template('usertemplates.html', groups=groups, hidden=hidden, saved=request.args.get('saved') == '1')




@app.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    if request.method == 'POST':
        username = request.form['email'].strip().lower()
        password = request.form['password']
        password1 = request.form['password1']
        signature = request.form['signature']
        specialty = request.form['specialty']
        phone = request.form['phone']
        name = request.form['name']
        surname = request.form['surname']

        doc = g.doctor
        validate_email_change(doc, username)
        if password==password1 and 12 <= len(password) <= 1024:
            doc.passwordhash = hash_password(password)
        else:
            if password=='':
                pass
            else:
                return render_template('message.html', text='Пароли не совпадают (or too short).')
        if doc.email!=username:
            if (Doctor.select().where(fn.LOWER(Doctor.email)==username.strip().lower()).exists()):
                return render_template('message.html', text='Email belongs to other user.')
            
        doc.email = username
        doc.name = name
        doc.surname = surname
        doc.specialty = specialty
        doc.phone = phone
        doc.signature = signature
        doc.save()
        if session['username']!=doc.email:
            session['username']=doc.email
        return redirect(url_for('index'))
    else:
        return render_template("profile.html", doc = g.doctor)


@app.route('/patients_list', methods=['GET', 'POST'])
@login_required
def patients_list():
    return patients()








@app.route('/lostpassword', methods=['GET', 'POST'])
def lostpassword():
    # The legacy link-login flow bypassed expiry/revocation and logged bearer tokens.
    # Recovery is deliberately administrator-mediated until a dedicated reset flow is implemented.
    return render_template('message.html', text='Для сброса пароля обратитесь к администратору. Администратор может использовать manage.py reset-password.')



def allowed_file(filename):
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def save_record_attachment(record):
    file = request.files.get('file')
    if file is None or not file.filename:
        return
    if not allowed_file(file.filename):
        abort(400, 'Этот тип файла не поддерживается.')
    filename = unique_secure_filename(file.filename, record.id)
    path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    try:
        file.save(path)
        return Attachment.create(extension=filename.rsplit('.', 1)[-1], filename=filename, record=record)
    except Exception:
        if os.path.exists(path):
            os.remove(path)
        raise

@app.route('/upload', methods=['GET', 'POST'])
@admin_required
def upload_file():
    if request.method == 'POST':
        # check if the post request has the file part
        if 'file' not in request.files:
            flash('No file part')
            return redirect(request.url)
        file = request.files['file']
        # if user does not select file, browser also
        # submit a empty part without filename
        if file.filename == '':
            flash('No selected file')
            return redirect(request.url)
        if file and allowed_file(file.filename):
            filename = unique_secure_filename(file.filename)
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
            return redirect(url_for('uploaded_file',
                                    filename=filename))
    return '''
    <!doctype html>
    <title>Upload new File</title>
    <h1>Upload new File</h1>
    <form method=post enctype=multipart/form-data>
      <p><input type=file name=file>
         <input type=submit value=Upload>
    </form>
    '''

@app.route('/uploads/<filename>')
@login_required
def uploaded_file(filename):
    if Attachment.select().join(Record).where((Attachment.filename == filename) & ~Record.visible()).exists():
        abort(404)
    # '{}-{}-{}-{}'.format(rid, code, format_datetime(dt.now(), 'file'), secure_filename(filename))
    mode=request.args.get('m', '')
    if mode=='attach':
        splitfilename=filename.split('-')
        if len(splitfilename)>4: newfilename='-'.join(splitfilename[4:])
        else: newfilename=filename
        return send_from_directory(app.config['UPLOAD_FOLDER'],\
            filename, as_attachment=True, download_name=newfilename)
    else:
        return send_from_directory(app.config['UPLOAD_FOLDER'], filename)


@app.route('/loadattachment/<aid>')
@login_required
def load_attachment(aid):
    # '{}-{}-{}-{}'.format(rid, code, format_datetime(dt.now(), 'file'), secure_filename(filename))
    att = Attachment.select().join(Record).where((Attachment.id == aid) & Record.visible()).first()
    if att is None:
        abort(404)
    mode=request.args.get('m', '')
    if mode=='attach':
        filename=oldfilename(att.filename)
        return send_from_directory(app.config['UPLOAD_FOLDER'],\
            att.filename, as_attachment=True, download_name=filename)
    else:
        return send_from_directory(app.config['UPLOAD_FOLDER'], att.filename)


@app.route('/deleteattachment/<aid>', methods=['GET', 'POST'])
@login_required
def delete_attachment(aid):
    att = Attachment.select().join(Record).where((Attachment.id == aid) & Record.visible()).first()
    if att is None:
        abort(404)
    record=att.record
    if g.doctor.id==record.author.id:
        att.delete_instance()

    return redirect(url_for('record', rid=record.id, m='view'))


#@app.route('/')
#def hello_world():
#    return 'Hello from Flask!'



@app.route('/test/')
@admin_required
def test():
    users = Doctor.select()
    i=0
    for user in users:
        i+=1
        add_user_to_group(user, Group.get(Group.name=='Общая'))
    return '%s users added!' % i


#def email_to_group(group=None):
#    if group!=None:
#        members = [m.member for m in group.members]



@app.route('/internalrequest/<text>')
@login_required
def internalrequest(text):
    return('Проверка. Полученный текст |{}|.'.format(text)+' Запрос отправлен: {}.'.format(g.doctor.surname))
    return('Запрос пустой')


@app.route('/plainprint/<text>')
@login_required
def plainprint(text):
    return(render_template('print.html', text=text))


def send_email(txt, html, address, subj='Письмо от Эходаты'):
    msg = Message(subject=subj, recipients=[address])
    msg.body, msg.html = txt, html
    mail.send(msg)
    return 'Sent'

allowed_tags =list(bleach.ALLOWED_TAGS) + ['p', 'h1', 'h2', 'ul', 'li', 'img']
bleach.ALLOWED_ATTRIBUTES['img']=['src', 'alt', 'height', 'width']

def sanitize_html(text):
    return clean_report_html(text)

app.jinja_env.filters['html'] = sanitize_html



def date_form(cur, months_before_after=30, dummy=1):                              # echodata 4.0
    input = f"""  <input id="record_date"
         name="record_date"
         type="date"
         value ="{str(cur).split(' ')[0]}"
         {'''min="{str(cur - tdelta(30*months_before_after)).split(' ')[0]}"
         max="{str(cur + tdelta(30*months_before_after)).split(' ')[0]}"''' if months_before_after!=0 else ''}
         required>"""
    return(input)

def time_form(cur):                              # echodata 4.0
    input = f"""  <input id="record_time"
         name="record_time"
         type="time"
         value ="{cur.strftime("%H:%M")}"
         required>"""
    return(input)


def date_form_old(cur, years_before, years_after):      # форма для даты, формат timedate или {'year':1978, 'month':7, 'day':18}

    
    form=['<select name="day">']
    for d in range(1,32):
        form.append('<option value="{0:02d}"{1}>{0}</option>'.format(d, ' selected="selected"' if d==cur.day else ''))
    form.append('</select>')

    months=['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа',\
           'сентября','октября','ноября','декабря']
    form.append('<select name="month">')
    for m in range(1,13):
        form.append('<option value="{0:02d}"{2}>{1}</option>'.format(m, months[m-1], ' selected="selected"' if m==cur.month else ''))
    form.append('</select>')

    form.append('<select name="year">')
    for y in range(cur.year-years_before, cur.year+years_after+1):
        form.append('<option value="{0}" {1}>{0}</option>'.format(y, ' selected="selected"' if y==cur.year else ''))
    form.append('</select>')

    return(' '.join(form))


def time_form_old(cur):      # форма для даты, формат timedate или {'hour':10, 'minute':10}
    form=['<select name="hour">']
    for h in range(0,24):
        form.append('<option value="{0:02d}"{1}>{0:02d}</option>'.format(h, ' selected="selected"' if h==cur.hour else ''))
    form.append('</select>:')

    form.append('<select name="minute">')
    for m in range(60):
        form.append('<option value="{0:02d}"{1}>{0:02d}</option>'.format(m, ' selected="selected"' if m==cur.minute else ''))
    form.append('</select>')
    return(' '.join(form))

def translit(s, to=1):
    translation={'а':'a', 'б':'b', 'в':'v', 'г':'g', 'д':'d', 'е':'e','ё':'e','ж':'zh','з':'z','и':'i',
                 'й':'j','к':'k','л':'l','м':'m','н':'n','о':'o','п':'p','р':'r','с':'s','т':'t','у':'u',
                 'ф':'f','х':'h','ц':'c','ч':'ch','ь':"'",'ъ':"'",'ы':'y','э':'e','ю':'yu','я':'ya'}
    return s.translate(''.maketrans(translation))

def unique_secure_filename(filename, rid=0):    # создает уникальное и безопасное имя файла на основе исходного (добавляет спереди дату/время/случайные символы)
    letters='abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ'
    code=randomchoice(letters)+randomchoice(letters)+randomchoice(letters)+randomchoice(letters)
    return secure_filename('{}-{}-{}-{}'.format(rid, code, format_datetime(dt.now(), 'file'), translit(filename.lower())))

def oldfilename(filename, mode='full'):  # returns filename without prefix, works as shortening filter for jinja
    splitfilename=filename.split('-')
    if re.fullmatch(r'[0-9a-f]{16}', splitfilename[0]): old = '-'.join(splitfilename[1:])
    elif len(splitfilename)>4: old = '-'.join(splitfilename[4:])
    else: old = filename
    if mode=='short':
        if len(old)>25:
            return old[0:20]+'...'+old[-5:]
    return old


def format_datetime(value, format='medium', relative=''):  # фильтр для формата даты-времени в шаблонах |datetime('date')
    if relative=='':
        relative=dt.now()
    if format == 'full':
        format="d MMMM y ' г., ' HH:mm"
    if format == 'datefull':
        format="d MMMM y ' г.'"
    if format == 'timefull':
        format="HH:mm"
    elif format == 'medium':
        format="dd/MM/y HH:mm"
    elif format == 'date':
        format="dd.MM.y"
    elif format == 'file':
        format="ddMMyy-HHmm"
    elif format == 'days':
        return value.days
    elif format == 'age':
        age = relativedelta(relative, value)
        ageyears = '{} {}'.format(age.years, ['лет', 'год', 'года', 'года', 'года', 'лет', 'лет', 'лет', 'лет', 'лет'][age.years%10])
        if age.years%100 in range(11,20): ageyears = '{} лет'.format(age.years)
        agemonths = '{} месяц{}'.format(age.months, ['ев', '', 'а', 'а','а','ев','ев','ев','ев','ев','ев','ев'][age.months])
        agedays = '{} д{}'.format(age.days, ['ней', 'ень', 'ня', 'ня', 'ня', 'ней', 'ней','ней','ней','ней'][age.days%10])
        if age.days in range(11,20): agedays = '{} дней'.format(age.years)
        if age.years>1:
            return ageyears
        elif age.years>0:
            return '{} {}'.format(ageyears, agemonths)
        else:
            return '{} {}'.format(agemonths, agedays)
    return babel.dates.format_datetime(value, format, locale='ru')

def markdn(text):
    return clean_report_html(markdown.markdown(text.replace('  \r', '<br>  \r')))

def markup(html):
    h=html2text.HTML2Text()
    return(h.handle(html))

def numofpatients(wid):
    wrd=Ward.get((Ward.id==wid) & (Ward.active))
    return Status.for_active_patients().where((Status.ward==wrd) & (Status.status=='admitted')).count()

def beddays(from_d, to_d=dt(1978,7,18)):
    if to_d==dt(1978,7,18): to_d=dt.now()
    return (dt(to_d.year, to_d.month, to_d.day) - dt(from_d.year, from_d.month, from_d.day)).days

@app.route('/insertrecord', methods=['GET', 'POST'])
def insertrecord():
    if request.method != 'POST':
        abort(405)
    content = request.get_json(silent=True) or {}
    doc = Doctor.select().where(Doctor.email == content.get('username', '')).first()
    if not doc or not doc.active or not check_password(doc.passwordhash, content.get('password', '')):
        abort(401)
    try:
        patient = Patient.active().where(Patient.id == content['patient_id']).get()
        recorddate = dt.fromisoformat(content['recorddate'])
        fields = {key: str(content.get(key, '')) for key in ['title', 'sort', 'contents', 'data', 'html']}
        fields['sort'] = ordinary_record_sort(fields['sort'])
        fields['html'] = clean_report_html(fields['html'])
    except (KeyError, ValueError, Patient.DoesNotExist):
        abort(400, 'Invalid patient or record date')
    with db.atomic():
        if Record.select().where((Record.patient == patient) & (Record.author == doc) &
                                 (Record.recorddate == recorddate) & (Record.sort != PATIENT_SUMMARY_SORT)).exists():
            abort(409, 'A record already exists for this patient, author and date; no records were deleted')
        Record.create(**fields, patient=patient, recorddate=recorddate, created=dt.now(), modified=dt.now(), author=doc)
    return str(patient.id), 201


@app.route('/echoview', methods=['GET', 'POST'])
def echodata_from_echoview():
    if request.method == 'POST':
        content = request.get_json(silent=True) or {}
        username = content.get('username', '')
        password = content.get('password', '')

        docs = Doctor.select().where(Doctor.email==username)
        if docs.count()!=0:
            doc=docs.get()
            if doc.active and check_password(doc.passwordhash, password):
              auth=1
            else:
              abort(401)
        if docs.count() == 0:
            abort(401)
    else: return('Not post request')
    fio, dob = content['name'], content['dob']
    ns=signletter(fio)
    if len(ns.split(' '))>3:
        surname=' '.join(ns.split(' ')[0:2]).replace(' ', '.*')
        name=ns.split(' ')[2]
        fathername=ns.split(' ')[3]
    else:
        surname=(ns+' xxx xxx').split(' ')[0]
        name=(ns+' xxx xxx').split(' ')[1]
        fathername=(ns+' xxx xxx').split(' ')[2]

    pts = Patient.active().where((Patient.surname.iregexp(surname)) &
                                     (Patient.name.iregexp(name)) &
                                     (Patient.fathername.iregexp(fathername)))
    triple=len(pts)
    if (len(pts)==0):
        pts = Patient.active().where(((Patient.surname.iregexp(surname)) &
                                     (Patient.name.iregexp(name)) |
                                         ((Patient.surname.iregexp(surname)) &
                                     (Patient.fathername.iregexp(fathername))) |
                                         ((Patient.name.iregexp(name)) &
                                     (Patient.fathername.iregexp(fathername)))))
    if (len(pts)>1):                 # if more than one match, select by DOB
        pts1 = Patient.active().where((Patient.dob==dt.strptime(dob, '%Y-%m-%d')))
        pts0=[p for p in pts if p in pts1]
        pts=pts0

    if (len(pts)==0):                 # check for latin names
        pts=Patient.active().where(((Patient.name==(fio+' xxx xxx').split(' ')[1]) &
                                    (Patient.surname==fio.split(' ')[0])))

    fios=[[' '.join([pt.surname, pt.name, pt.fathername]), pt.dob, pt.id] for pt in pts]
    fios_dict={'n':len(fios)}
    i=0
    for f in fios:
        i+=1
        fios_dict[str(i)]={'fio':f[0], 'dob':str(f[1]), 'id':f[2]}
    return json.dumps(fios_dict)



app.jinja_env.filters['relativedelta'] = relativedelta

app.jinja_env.filters['beddays'] = beddays # число койко-дней (по датам, а не по времени)

app.jinja_env.filters['numofpatients'] = numofpatients

app.jinja_env.filters['datetime'] = format_datetime
# Use:
# {{ car.date_of_manufacture|datetime }}
# {{ car.date_of_manufacture|datetime('full') }}

app.jinja_env.filters['markup'] = markup

app.jinja_env.filters['oldfilename'] = oldfilename

app.jinja_env.filters['translate'] = translate

app.jinja_env.filters['dicom_translate'] = dicom_translate





@app.route('/healthz')
def healthz():
    try:
        Doctor.select(Doctor.id).limit(1).execute()
        return jsonify(status='ok')
    except DatabaseError:
        return jsonify(status='unavailable'), 503

@app.errorhandler(MappingError)
def mapping_error(error):
    return render_template('message.html', text=str(error)), 422

csrf, limiter = install_security(app, db, Doctor, Session)
app.jinja_env.filters['report_html'] = safe_html
app.jinja_env.filters['js_html'] = js_html

@app.errorhandler(DicomError)
def dicom_error(error):
    return render_template('message.html', text=str(error)), 502

@app.errorhandler(ValueError)
def invalid_input(error):
    return render_template('message.html', text='Invalid input: ' + str(error)), 400

# A failed save must not leave an incomplete report or a detached history entry.
for _name in ['record', 'filltemplateform', 'version', 'filltemplate', 'edittemplate', 'record_duplicate', 'status']:
    app.view_functions[_name] = db.atomic()(app.view_functions[_name])

def validate_email_change(doctor, email):
    email = email.strip().lower()
    if '@' not in email:
        abort(400, 'Invalid email')
    if email != doctor.email.lower():
        if email in app.config['admins']:
            abort(403, 'An administrator email cannot be claimed through profile editing')
        if Doctor.select().where((fn.LOWER(Doctor.email) == email) & (Doctor.id != doctor.id)).exists():
            abort(409, 'Email is already registered')
