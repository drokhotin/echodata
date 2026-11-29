from io import BytesIO

from openpyxl import Workbook

from conftest import e, login


def form_workbook():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(['code', 'type', 'parameter', 'choices'])
    sheet.append(['', 'begin_tab', "Выбор <формы> {{ 6 * 7 }}"])
    sheet.append(['TYPE', 'select_one', 'Вариант', "O'Brien | <b>Вариант</b> {{ 6 * 7 }}"])
    sheet.append(['', 'end_tab', ''])
    upload = BytesIO()
    workbook.save(upload)
    upload.seek(0)
    return upload


def test_users_can_create_and_edit_their_own_excel_forms(client, patient):
    owner = e.Doctor.get(email='doctor@example.test')
    admin = e.Doctor.get(email='admin@example.test')
    outsider = e.Doctor.create(
        email='other@example.test', passwordhash=owner.passwordhash, name='Other', surname='',
        profession='', specialty='', signature='', ward='', phone='', privileges='physician')
    assert client.get('/newtemplateform/0').status_code == 302
    token = login(client)
    assert client.get('/newtemplateform/0').status_code == 200
    form_data = {'csrf_token': token, 'title': 'Моя форма', 'sort': 'исследование'}
    response = client.post('/newtemplateform/0', data={**form_data, 'file': (form_workbook(), 'form.xlsx')})
    assert response.status_code == 302
    template = e.TemplateForm.get(title='Моя форма')
    assert template.author_id == owner.id
    edit_url = f'/newtemplateform/{template.id}'
    assert edit_url in client.get('/templateforms').text
    assert client.get(edit_url).status_code == 200
    assert client.post(edit_url, data={**form_data, 'title': 'Изменённая форма'}).status_code == 302
    template = e.TemplateForm.get_by_id(template.id)
    assert template.title == 'Изменённая форма' and template.version == 2

    other_client = e.app.test_client()
    other_token = login(other_client, outsider.email)
    listing = other_client.get('/templateforms').text
    assert template.title in listing and edit_url not in listing
    assert other_client.get(edit_url).status_code == 403
    assert other_client.post(edit_url, data={**form_data, 'csrf_token': other_token}).status_code == 403
    admin_client = e.app.test_client()
    login(admin_client, admin.email)
    assert admin_client.get(edit_url).status_code == 200

    opened = other_client.get(f'/filltemplateform/{template.id}/{patient.id}/0')
    assert opened.status_code == 200
    assert '&lt;b&gt;Вариант&lt;/b&gt; &#123;&#123; 6 * 7 &#125;&#125;' in opened.text
    printed = other_client.post(f'/opentemplateform/{template.id}?print=yes',
                                data={'csrf_token': other_token, 'TYPE': "O'Brien"})
    assert printed.status_code == 200
    assert '&lt;b&gt;Вариант&lt;/b&gt; {{ 6 * 7 }}' in printed.text


def test_users_can_create_and_edit_only_their_own_standard_legacy_templates(client, patient):
    admin = e.Doctor.get(email='admin@example.test')
    now = e.dt.now()
    shared = e.Template.create(title='Shared', sort='консультация', contents='$RTE',
                               comments='', created=now, modified=now, author=admin)
    token = login(client)
    form_data = {'csrf_token': token, 'title': 'Own', 'sort': 'консультация',
                 'contents': '+Текст "<пример>"\n$4', 'comments': ''}
    for reserved in ('JSON', 'Бланк'):
        assert client.post('/newtemplate', data={**form_data, 'sort': reserved}).status_code == 403
    assert client.post('/newtemplate', data=form_data).status_code == 302
    own = e.Template.get(title='Own')
    assert own.author.email == 'doctor@example.test'
    own_url, shared_url = f'/edittemplate/{own.id}', f'/edittemplate/{shared.id}'
    assert own_url in client.get('/templates').text
    assert shared_url not in client.get('/templates').text
    assert client.get(shared_url).status_code == 403
    assert client.post(shared_url, data=form_data).status_code == 403
    assert client.post(own_url, data={**form_data, 'title':'Renamed', 'id':shared.id}).status_code == 302
    assert e.Template.get_by_id(own.id).title == 'Renamed'
    assert e.Template.get_by_id(shared.id).title == 'Shared'
    form = client.get(f'/filltemplate/{own.id}/{patient.id}')
    assert 'value="+Текст &quot;&lt;пример&gt;&quot;"' in form.text
    assert client.get(f'/fillform/{own.id}/{patient.id}').status_code == 404
    response = client.post(f'/filltemplate/{own.id}/{patient.id}', data={
        'csrf_token': token, 'fields': 'item1', 'datafields': '', 'item1': 'Текст записи',
        'record_date': '2026-11-29', 'record_time': '10:30',
    })
    assert response.status_code == 302
    assert e.Record.get(patient=patient, title='Renamed').contents == 'Текст записи'


def test_user_can_hide_legacy_templates_and_excel_forms_from_own_pickers(client, patient):
    admin = e.Doctor.get(email='admin@example.test')
    admin.name, admin.surname = 'Анна', 'Петрова'
    admin.save()
    now = e.dt.now()
    legacy = e.Template.create(title='Legacy preference test', sort='консультация', contents='$RTE',
                               comments='', created=now, modified=now, author=admin)
    form = e.TemplateForm.create(title='Excel preference test', sort='исследование', description='',
                                template_html='', template_print='', xlsx_file='', comments='',
                                created=now, modified=now, author=admin)
    active_choices = [(f'/newrecord/{patient.id}', legacy.title), (f'/newform/{patient.id}', form.title)]
    token = login(client)
    preferences = client.get('/usertemplates')
    assert preferences.status_code == 200
    assert preferences.text.count('Автор: Петрова Анна') == 2
    for url, title in active_choices:
        page = client.get(url).text
        assert title in page and 'Петрова Анна' in page
    fields = {'csrf_token':token, 'legacy_listed':legacy.id, 'excel_listed':form.id}
    assert client.post('/usertemplates', data=fields).status_code == 302
    other = e.app.test_client()
    login(other, admin.email)
    for url, title in active_choices:
        assert title not in client.get(url).text
        assert title in other.get(url).text
    assert client.post('/usertemplates', data={**fields, 'legacy':legacy.id, 'excel':form.id}).status_code == 302
    for url, title in active_choices:
        assert title in client.get(url).text
