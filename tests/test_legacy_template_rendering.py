import re
from html import unescape

from conftest import e, login


def legacy_form(client, patient, source):
    now = e.dt.now()
    doctor = e.Doctor.get(email='doctor@example.test')
    doctor.signature = 'Подпись врача\nВторая строка'
    doctor.save()
    template = e.Template.create(title='Тестовый шаблон', sort='дневник', contents=source,
                                 comments='', created=now, modified=now, author=doctor)
    token = login(client)
    url = f'/filltemplate/{template.id}/{patient.id}'
    page = client.get(url)
    assert page.status_code == 200
    hidden = {name: unescape(value) for name, value in
              re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)">', page.text)}
    hidden.update(csrf_token=token, record_date='2026-12-02', record_time='11:00')
    return url, page.text, hidden


def test_rich_text_field_can_be_combined_with_template_signature(client, patient):
    url, html, data = legacy_form(client, patient, '$RTE\n\n>___\n>\n@signature')
    assert 'data-legacy-rich' in html and 'Подпись врача<br>Вторая строка' in html
    response = client.post(url, data={**data, 'item0': '<p><strong>Текст</strong></p>',
                                     'item3': '=Другая подпись'})
    assert response.status_code == 302
    record = e.Record.get(patient=patient)
    assert '<strong>Текст</strong>' in record.html
    assert record.html.index('<hr>') < record.html.index('Подпись врача')
    assert 'Подпись врача<br>Вторая строка' in record.html
    assert 'Другая подпись' not in record.html
    printed = client.get(f'/recordprint/{record.id}')
    assert '<strong>Текст</strong>' in printed.text and 'Подпись врача' in printed.text


def test_diary_labels_nested_groups_and_numbered_list(client, patient):
    source = ('>**Диагноз**:\n$3\n>**Медикаментозная терапия: **\n$2\n'
              '[\n>**Анализы/исследования: **\n[\n>Блок с данными\n#\n]\n'
              '[\n>Пустой блок\n#\n]\n$2\n]\n'
              '[\n>**Прогресс и план:  **\n>\n$4\n]\n'
              '[\n>**Назначения: **\n>\n$4\n]\n'
              '[\n>Подпись\n>\n$1\n]')
    url, html, data = legacy_form(client, patient, source)
    assert '<strong>Медикаментозная терапия:</strong>' in html
    data.update(item1='Первый текст', item3='Лекарства', item8='95',
                item14='Комментарий после вложенных блоков', item19='[Текст плана]',
                item24='режим палатный\n1. Первое назначение\n2. Второе назначение\nконтроль завтра',
                item29='Подпись из поля')
    response = client.post(url, data=data)
    assert response.status_code == 302
    result = e.Record.get(patient=patient).html
    for label in ('Диагноз', 'Медикаментозная терапия:', 'Анализы/исследования:', 'Прогресс и план:', 'Назначения:'):
        assert f'<strong>{label}</strong>' in result
    assert '**' not in result and 'Пустой блок' not in result
    assert '<ol>' in result and '<li>Второе назначение</li>' in result
    assert result.index('95') < result.index('Комментарий после вложенных блоков') < result.index('[Текст плана]')
