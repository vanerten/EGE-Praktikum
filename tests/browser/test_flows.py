import os
import re
import sqlite3
import time
import datetime
import httpx

import pytest

if os.environ.get('EGE_BROWSER_TESTS') != '1':
    pytest.skip('Включите EGE_BROWSER_TESTS=1', allow_module_level=True)

from playwright.sync_api import expect

from conftest import TEACHER_PASSWORD, login_student, start_training

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(
        os.environ.get('EGE_BROWSER_TESTS') != '1', reason='Включите EGE_BROWSER_TESTS=1'
    ),
]


def test_teacher_edits_table_reference(page, browser_context, browser_server):
    assert browser_context.request.post(
        browser_server + '/api/login', data={'login': 'teacher', 'password': TEACHER_PASSWORD}
    ).ok
    page.reload()
    page.get_by_role('button', name='Проверить перед уроком').click()
    preflight = page.get_by_role('dialog', name='Проверить перед уроком')
    expect(preflight).to_contain_text('Последняя резервная копия')
    preflight.get_by_role('button', name='Проверить задания и вложения').click()
    expect(preflight).to_contain_text('Заданий:')
    preflight.get_by_role('button', name='Закрыть').click()
    page.get_by_role('tab', name='Варианты', exact=True).click()
    page.get_by_text('Добавить задание', exact=True).click()
    form = page.locator('#task')
    form.locator('[name=pool]').fill('2')
    form.locator('[name=title]').fill('Эталон из двух ячеек')
    form.locator('[name=body]').fill('Заполните таблицу.')
    form.locator('[name=answer_rows]').fill('1')
    form.locator('[name=answer_cols]').fill('2')
    cells = form.locator('[data-reference-grid] input')
    expect(cells).to_have_count(2)
    cells.nth(0).evaluate(
        """cell => {
            const clipboardData=new DataTransfer();
            clipboardData.setData('text/plain','12\t34');
            cell.dispatchEvent(new ClipboardEvent('paste',{bubbles:true,clipboardData}));
        }"""
    )
    expect(cells.nth(1)).to_have_value('34')
    form.get_by_role('button', name='Добавить', exact=True).click()
    expect(page.locator('#message')).to_contain_text('Задание')
    task = next(
        task
        for task in browser_context.request.get(browser_server + '/api/admin').json()['tasks']
        if task['title'] == 'Эталон из двух ячеек'
    )
    assert task['expected'].split() == ['12', '34']
    headers = {'X-Requested-With': 'EGE'}
    try:
        assert (
            browser_context.request.put(
                f'{browser_server}/api/admin/tasks/{task["id"]}/expected',
                data={'expected': '12 34 56'},
                headers=headers,
            ).status
            == 400
        )
        assert browser_context.request.put(
            f'{browser_server}/api/admin/tasks/{task["id"]}/expected',
            data={'expected': '12 34'},
            headers=headers,
        ).ok
        page.reload()
        page.get_by_role('tab', name='Варианты', exact=True).click()
        pool = page.locator('[data-bank-pool="2"]')
        pool.locator(':scope > summary').click()
        entry = pool.locator('.task-entry').filter(has_text=task['title'])
        entry.locator(':scope > summary').click()
        entry.get_by_role('button', name='Редактировать задание', exact=True).click()
        editor = entry.locator('form')
        cells = editor.locator('[data-reference-grid] input')
        expect(cells.nth(0)).to_have_value('12')
        expect(cells.nth(1)).to_have_value('34')
        expect(editor.locator('[name=expected]')).to_be_hidden()
        cells.nth(1).fill('56')
        editor.get_by_role('button', name='Сохранить изменения').click()
        expect(page.locator('#message')).to_contain_text('Изменения задания сохранены')
        updated = next(
            item
            for item in browser_context.request.get(browser_server + '/api/admin').json()['tasks']
            if item['id'] == task['id']
        )
        assert updated['expected'].split() == ['12', '56']
    finally:
        assert browser_context.request.delete(
            f'{browser_server}/api/admin/tasks/{task["id"]}', headers=headers
        ).ok


def test_student_registration_with_class(page, browser_context, browser_server):
    form = page.locator('#student-register')
    form.get_by_label('Фамилия').fill('РегистрацияКласс')
    form.get_by_label('Имя').fill('Анна')
    form.get_by_label('Номер класса').fill('10')
    letters = form.get_by_label('Буква класса')
    assert letters.locator('option').all_text_contents() == [
        'Выберите букву',
        'А',
        'Б',
        'В',
        'Г',
        'Д',
    ]
    letters.select_option('Д')
    form.get_by_role('button', name='Зарегистрироваться').click()
    expect(page.locator('#registration-result')).to_contain_text('Регистрация завершена')
    expect(form).to_be_hidden()
    page.get_by_role('button', name='Перейти к моим работам').click()
    expect(page.locator('.student-account')).to_contain_text('РегистрацияКласс')

    assert browser_context.request.post(
        browser_server + '/api/login', data={'login': 'teacher', 'password': TEACHER_PASSWORD}
    ).ok
    result = browser_context.request.get(
        browser_server + '/api/admin/lists/students', params={'class_name': '10Д'}
    ).json()
    assert any(s['last_name'] == 'РегистрацияКласс' for s in result['students'])


def test_teacher_can_show_and_copy_classroom_address(page, browser_context, browser_server):
    assert browser_context.request.post(
        browser_server + '/api/login', data={'login': 'teacher', 'password': TEACHER_PASSWORD}
    ).ok
    port = int(browser_server.rsplit(':', 1)[1])
    assert (
        browser_context.request.get(browser_server + '/api/admin/connection').json()['port'] == port
    )
    page.route(
        '**/api/admin/connection',
        lambda route: route.fulfill(json={'port': port, 'addresses': ['10.0.0.7', '192.168.1.25']}),
    )
    browser_context.grant_permissions(['clipboard-read', 'clipboard-write'])
    page.reload()
    page.get_by_role('button', name='Подключение класса').click()
    dialog = page.get_by_role('dialog', name='Подключение класса')
    dialog.get_by_label('Адрес компьютера учителя').select_option(label='192.168.1.25')
    field = dialog.get_by_label('Ссылка для учеников')
    url = f'http://192.168.1.25:{port}'
    expect(field).to_have_value(url)
    dialog.get_by_role('button', name='Скопировать адрес').click()
    expect(dialog.locator('#classroom-copy-status')).to_have_text('Адрес скопирован.')
    assert page.evaluate('navigator.clipboard.readText()') == url

    dialog.get_by_role('button', name='Показать на проекторе').click()
    expect(dialog.locator('.classroom-projected-url')).to_have_text(url)
    expect(field).to_be_hidden()
    dialog.get_by_role('button', name='Вернуться к выбору адреса').click()
    expect(field).to_have_value(url)

    page.evaluate("""() => {
        Object.defineProperty(navigator, 'clipboard', {value: undefined});
        document.execCommand = () => false;
    }""")
    dialog.get_by_role('button', name='Скопировать адрес').click()
    expect(dialog.locator('#classroom-copy-status')).to_contain_text('Ctrl+C')
    expect(field).to_be_focused()
    assert field.evaluate('el => el.value.slice(el.selectionStart, el.selectionEnd)') == url


def test_compact_exam_keeps_answer_and_task_navigation_accessible(page, student_account):
    page.set_viewport_size({'width': 418, 'height': 760})
    login_student(page, student_account)
    page.get_by_role('button', name='Начать случайный вариант').click()
    answer = page.locator('#answer')
    expect(answer).to_be_visible()
    assert answer.bounding_box()['y'] < 760
    toggle = page.locator('#toggle-exam-pools')
    expect(page.locator('#exam-pools')).to_be_hidden()
    toggle.click()
    expect(toggle).to_have_attribute('aria-expanded', 'true')
    expect(page.locator('[data-pool="1"]')).to_have_attribute('aria-current', 'true')
    page.locator('[data-pool="2"]').click()
    expect(page.locator('#exam-pools')).to_be_hidden()
    expect(toggle).to_contain_text('№2')


def test_teacher_filters_works_by_class_and_subgroup(
    page, browser_context, browser_server, student_account
):
    login_student(page, student_account)
    uid = browser_context.request.get(browser_server + '/api/me').json()['id']
    page.get_by_role('button', name='Начать случайный вариант').click()
    expect(page.locator('#answer')).to_be_visible()
    assert browser_context.request.post(
        browser_server + '/api/login', data={'login': 'teacher', 'password': TEACHER_PASSWORD}
    ).ok
    assert browser_context.request.put(
        f'{browser_server}/api/admin/lists/students/{uid}/placement',
        data={'class_name': '11В', 'subgroup': 'Фильтр работ'},
        headers={'X-Requested-With': 'EGE'},
    ).ok
    page.reload()
    works = page.locator('#admin-panel-works')
    filters = works.locator('.list-filters')
    row = works.locator('[data-exam-row]').filter(has_text=student_account['last_name'])
    expect(row).to_be_visible()
    filters.get_by_label('Класс', exact=True).select_option(label='11В')
    filters.get_by_label('Подгруппа', exact=True).select_option(label='Фильтр работ')
    expect(works.locator('[data-exam-row]')).to_have_count(1)
    expect(row).to_be_visible()
    filters.get_by_label('Подгруппа', exact=True).select_option(label='Без подгруппы')
    expect(row).to_have_count(0)
    filters.get_by_role('button', name='Сбросить').click()
    expect(filters.get_by_label('Класс', exact=True)).to_have_value('*')
    expect(row).to_be_visible()


def test_manual_review_can_continue_to_next_work(
    page, browser_context, browser_server, browser_data
):
    assert browser_context.request.post(
        browser_server + '/api/register',
        data={
            'first_name': 'Ученица',
            'last_name': 'ОчередьПроверки',
            'class_number': 7,
            'class_letter': 'В',
        },
    ).ok
    assert browser_context.request.post(
        browser_server + '/api/login', data={'login': 'teacher', 'password': TEACHER_PASSWORD}
    ).ok
    pupil = browser_context.request.get(
        browser_server + '/api/admin/lists/students?q=ОчередьПроверки'
    ).json()['students'][0]
    now = time.time()
    ids = []
    with sqlite3.connect(browser_data / 'data/exam.db') as con:
        task = con.execute('SELECT id FROM tasks WHERE pool=26 ORDER BY id LIMIT 1').fetchone()[0]
        for offset in (100, 200):
            exam_id = con.execute(
                'INSERT INTO exams(user_id,started,deadline,finished) VALUES(?,?,?,?)',
                (pupil['id'], now - offset, now, now - 10),
            ).lastrowid
            ids.append(exam_id)
            con.execute(
                'INSERT INTO answers(exam_id,pool,task_id,text) VALUES(?,26,?,?)',
                (exam_id, task, 'Ответ для проверки'),
            )
    page.reload()
    panel = page.locator('#admin-panel-works')
    panel.get_by_label('Класс', exact=True).select_option(label='7В')
    panel.get_by_label('Требуют ручной проверки').check()
    expect(panel.locator('[data-exam-row]')).to_have_count(2)
    panel.locator(f'[data-result="{ids[0]}"]').click()
    results = panel.locator('#results')
    expect(results.get_by_role('heading', name=f'Работа №{ids[0]}')).to_be_visible()
    score = results.locator('[name=score]')
    expect(score).to_be_focused()
    score.fill('0')
    results.get_by_role('button', name='Сохранить ручной балл').click()
    next_answer = results.get_by_role('button', name='Следующий непроверенный ответ')
    expect(next_answer).to_be_focused()
    next_answer.click()
    expect(results.get_by_role('heading', name=f'Работа №{ids[1]}')).to_be_visible()
    expect(panel.locator('[data-exam-row]')).to_have_count(1)
    score.fill('1')
    results.get_by_role('button', name='Сохранить ручной балл').click()
    expect(next_answer).to_be_focused()
    next_answer.click()
    expect(panel.locator('[data-exam-row]')).to_have_count(0)
    expect(page.locator('#message')).to_contain_text('все работы проверены')
    expect(panel.get_by_label('Класс', exact=True)).to_have_value('=7В')


def test_probnik_can_select_a_registered_class(page, browser_context, browser_server):
    for number, name in ((7, 'ПроверкаКлассаСемь'), (9, 'ПроверкаКлассаДевять')):
        assert browser_context.request.post(
            browser_server + '/api/register',
            data={
                'first_name': 'Ученица',
                'last_name': name,
                'class_number': number,
                'class_letter': 'Г',
            },
        ).ok
    assert browser_context.request.post(
        browser_server + '/api/login', data={'login': 'teacher', 'password': TEACHER_PASSWORD}
    ).ok
    page.reload()
    page.get_by_role('button', name='Провести пробник').click()
    form = page.locator('#create-exam-session')
    expect(form.locator('[name=title]')).to_be_focused()
    form.locator('#session-class').select_option('7Г')
    expect(form.get_by_text('ПроверкаКлассаДевять Ученица', exact=False)).to_be_hidden()
    form.get_by_role('button', name='Выбрать класс').click()
    expect(form.locator('#session-selection-count')).to_have_text('Выбрано: 1')
    expect(form.get_by_label('ПроверкаКлассаСемь Ученица · 7Г')).to_be_checked()
    form.get_by_role('button', name='Проверить готовность').click()
    expect(page.get_by_role('dialog', name='Проверка готовности')).to_be_visible()


def test_student_can_open_solution_explanation(page, browser_server, student_account):
    explanation = 'Сначала проверьте границы диапазона.'
    with httpx.Client(base_url=browser_server, trust_env=False) as teacher:
        teacher.post('/api/login', json={'login': 'teacher', 'password': TEACHER_PASSWORD})
        task = next(t for t in teacher.get('/api/admin').json()['tasks'] if t['pool'] == 13)
        headers = {'X-Requested-With': 'EGE'}
        assert teacher.put(
            f'/api/admin/tasks/{task["id"]}/explanation',
            json={'solution_explanation': explanation},
            headers=headers,
        ).is_success
        variant = teacher.post(
            '/api/admin/practice',
            json={'title': 'Пояснение', 'task_ids': [task['id']], 'show_explanations': True},
            headers=headers,
        ).json()
        try:
            login_student(page, student_account)
            form = page.locator('#fixed-code-start')
            form.locator('[name=variant_code]').fill(variant['variant_code'])
            form.get_by_role('button', name='Открыть вариант по коду').click()
            tip = page.locator('.task-explanation')
            expect(tip.get_by_text(explanation, exact=True)).to_be_hidden()
            tip.get_by_text('Как решить задание', exact=True).click()
            expect(tip.get_by_text(explanation, exact=True)).to_be_visible()
        finally:
            teacher.put(
                f'/api/admin/tasks/{task["id"]}/explanation',
                json={'solution_explanation': ''},
                headers=headers,
            )


def test_practice_repeated_pool_picker_and_student_answers(
    page, browser_context, browser_server, student_account
):
    headers = {'X-Requested-With': 'EGE'}
    assert browser_context.request.post(
        browser_server + '/api/login',
        data={
            'login': 'teacher',
            'password': TEACHER_PASSWORD,
        },
    ).ok
    ids = []
    for suffix, expected in [('A', '10'), ('B', '20')]:
        response = browser_context.request.post(
            browser_server + '/api/admin/tasks',
            data={
                'pool': 13,
                'title': 'Повторный IP ' + suffix,
                'body': 'Вычислите ' + expected,
                'kind': 'number',
                'expected': expected,
            },
            headers=headers,
        )
        assert response.ok, response.text()
        ids.append(response.json()['id'])
    page.reload()
    page.get_by_role('tab', name='Варианты', exact=True).click()
    page.get_by_text('Выдать выбранные задания для подготовки', exact=True).click()
    form = page.locator('#create-practice')
    form.locator('[name=title]').fill('Повторный пул — браузер')
    form.get_by_label('Без ограничения времени', exact=True).check()
    expect(form.locator('[name=duration]')).to_be_disabled()
    select = form.locator('[name=task_13]')
    select.focus()
    tools = select.locator('..').locator(
        'xpath=following-sibling::div[contains(@class,"task-picker")][1]'
    )
    tools.locator('input[type=search]').fill('Повторный IP')
    tools.get_by_role('button', name='Найти', exact=True).click()
    for tid in ids:
        expect(select.locator(f'option[value="{tid}"]')).to_have_count(1)
        select.select_option(str(tid))
        form.get_by_role('button', name='Добавить из пула 13', exact=True).click()
    expect(form.locator('[data-practice-selected] li')).to_have_count(2)
    form.get_by_role('button', name=f'Убрать №{ids[1]}', exact=True).click()
    expect(form.locator('[data-practice-selected] li')).to_have_count(1)
    form.get_by_role('button', name='Добавить из пула 13', exact=True).click()
    form.get_by_role('button', name='Создать подборку и получить код', exact=True).click()
    expect(page.locator('#message')).to_contain_text('Подборка создана')
    variants = browser_context.request.get(browser_server + '/api/admin/fixed-variants').json()[
        'variants'
    ]
    variant = next(v for v in variants if v['title'] == 'Подготовка: Повторный пул — браузер')
    assert variant['duration'] == 0
    card = (
        page.locator('details')
        .filter(has=page.locator(f'[data-edit-variant="{variant["id"]}"]'))
        .last
    )
    card.locator(':scope > summary').click()
    card.locator('[data-edit-variant]').click()
    dialog = page.locator('#content-dialog')
    expect(dialog.locator('[data-practice-selected] li')).to_have_count(2)
    expect(dialog.get_by_label('Без ограничения времени', exact=True)).to_be_checked()
    dialog.get_by_role('button', name='Сохранить подборку', exact=True).click()
    expect(dialog).not_to_be_visible()
    # Убрать временные условия из банка следующих сценариев; выданный состав сохранится.
    for tid in ids:
        assert browser_context.request.delete(
            browser_server + f'/api/admin/tasks/{tid}', headers=headers
        ).ok
    browser_context.clear_cookies()
    page.goto(browser_server)
    login_student(page, student_account)
    page.locator('#fixed-code-start [name=variant_code]').fill(variant['variant_code'])
    page.get_by_role('button', name='Открыть вариант по коду', exact=True).click()
    expect(page.locator('[data-pool]')).to_have_count(2)
    expect(page.locator('#time')).to_have_text('Без ограничения времени')
    expect(page.locator('[data-pool="40"]')).to_have_text('13 · 2')
    page.locator('#answer').fill('10')
    expect(page.locator('#saved')).to_have_text('Сохранено')
    page.locator('[data-pool="40"]').click()
    page.locator('#answer').fill('20')
    expect(page.locator('#saved')).to_have_text('Сохранено')
    page.locator('[data-pool="13"]').click()
    expect(page.locator('#answer')).to_have_value('10')
    page.reload()
    page.get_by_role('button', name='Продолжить', exact=True).click()
    page.locator('[data-pool="40"]').click()
    expect(page.locator('#answer')).to_have_value('20')
    page.get_by_role('button', name='Завершить экзамен', exact=True).click()
    page.locator('#confirm-finish').click()
    page.get_by_role('button', name='Проверить всё', exact=True).click()
    expect(page.locator('[data-pool="13"]')).to_have_class(re.compile(r'\bcorrect\b'))
    expect(page.locator('[data-pool="40"]')).to_have_class(re.compile(r'\bcorrect\b'))


def set_test_visibility(page, hidden):
    # Headless Chrome reports both tabs visible. Emulate only this browser signal
    # in the isolated fixture, not in application code or the working user session.
    page.evaluate(
        """hidden => {
        Object.defineProperty(document, 'hidden', {configurable:true, value:hidden});
        document.dispatchEvent(new Event('visibilitychange'));
    }""",
        hidden,
    )


def test_python_editing_shortcuts_and_autosave(page, student_account):
    login_student(page, student_account)
    start_training(page)
    page.locator('#open-python').click()
    code = page.locator('#python-code')
    code.fill('if True:')
    code.press('End')
    code.press('Enter')
    expect(code).to_have_value('if True:\n    ')
    code.press_sequentially('print(42)')
    expect(code).to_have_value('if True:\n    print(42)')
    code.press('Control+a')
    code.press('Control+/')
    expect(code).to_have_value('# if True:\n    # print(42)')
    code.press('Control+/')
    expect(code).to_have_value('if True:\n    print(42)')
    code.press('Control+Enter')
    expect(page.locator('#program-output')).to_have_text('42\n')
    expect(page.locator('#saved')).to_have_text('Сохранено')
    page.locator('#close-python').click()
    page.reload()
    page.get_by_role('button', name='Продолжить', exact=True).click()
    page.locator('#open-python').click()
    expect(page.locator('#python-code')).to_have_value('if True:\n    print(42)')
    page.locator('#close-python').click()
    page.get_by_role('button', name='Завершить тренировку', exact=True).click()
    page.locator('#confirm-finish').click()
    page.locator('#open-python').click()
    expect(page.locator('#python-code')).to_be_disabled()


def test_exam_finish_review(page, student_account):
    login_student(page, student_account)
    page.get_by_role('button', name='Начать случайный вариант', exact=True).click()
    answer = page.locator('#answer')
    answer.fill('2')
    expect(page.locator('#saved')).to_have_text('Сохранено')
    expect(page.locator('[data-pool="1"]')).to_have_class(re.compile(r'\banswered\b'))
    page.locator('[data-pool="2"]').click()
    page.locator('[data-pool="1"]').click()
    expect(page.locator('#answer')).to_have_value('2')
    page.locator('#flag-task').click()
    page.get_by_role('button', name='Завершить экзамен', exact=True).click()
    review = page.get_by_role('dialog', name='Завершить экзамен?')
    expect(review.get_by_role('group', name='Вернуться позже')).to_contain_text('· 1')
    review.get_by_role('group', name='Без ответа').get_by_role(
        'button', name='Перейти к заданию 2', exact=True
    ).click()
    expect(page.locator('#exam-task-title')).to_contain_text('№ 2.')
    page.locator('[data-pool="1"]').click()
    page.get_by_role('button', name='Завершить экзамен', exact=True).click()
    page.locator('#confirm-finish').click()
    expect(page.locator('#answer')).to_be_disabled()
    page.get_by_role('button', name='Проверить всё', exact=True).click()
    expect(page.locator('[data-pool="1"]')).to_have_class(re.compile(r'\bcorrect\b'))
    expect(page.locator('#check-result')).to_contain_text('Верно')


def test_finish_review_can_export_and_retry_unsent_answers(page, student_account):
    login_student(page, student_account)
    page.get_by_role('button', name='Начать случайный вариант', exact=True).click()
    page.route('**/api/answers/*', lambda route: route.abort())
    page.locator('#answer').fill('Ответ для черновика')
    page.locator('#finish').click()
    review = page.get_by_role('dialog', name='Завершить экзамен?')
    expect(review.get_by_role('group', name='Не отправлены')).to_contain_text('· 1')
    review.locator('#confirm-finish').click()
    expect(review.locator('#finish-review-status')).to_contain_text('Не удалось связаться')
    expect(review).to_be_visible()
    with page.expect_download() as download:
        review.get_by_role('button', name='Скачать черновики').click()
    with download.value.path().open(encoding='utf-8') as draft:
        assert 'Ответ для черновика' in draft.read()
    page.unroute('**/api/answers/*')
    review.get_by_role('button', name='Повторить отправку').click()
    expect(review.locator('#finish-review-status')).to_have_text('Все ответы сохранены.')
    expect(review.get_by_role('group', name='Не отправлены')).to_have_count(0)
    review.locator('#confirm-finish').click()
    expect(page.locator('#answer')).to_be_disabled()


def test_training_python_notes_and_docking(page, student_account):
    page.set_viewport_size({'width': 1366, 'height': 768})
    login_student(page, student_account)
    start_training(page)
    expect(page.locator('#time')).to_have_text('Без таймера')
    page.locator('#answer').fill('26')
    page.locator('#training-check').click()
    expect(page.locator('#check-result')).to_contain_text('Верно')
    page.locator('#answer').fill('25')
    expect(page.locator('#check-result')).to_contain_text('Проверьте его заново')
    page.locator('#open-python').click()
    code = page.locator('#python-code')
    code.fill('if True:\n')
    code.press('Tab')
    expect(code).to_have_value('if True:\n    ')
    code.press('Shift+Tab')
    expect(code).to_have_value('if True:\n')
    code.fill('from ipaddress import ip_network\nprint(ip_network("192.168.1.0/24").num_addresses)')
    expect(page.locator('.python-highlight .py-keyword').first).to_be_visible()
    page.locator('#run-python').click()
    expect(page.locator('#program-output')).to_have_text('256', timeout=70000)
    page.locator('#dock-python').click()
    assert code.bounding_box()['height'] >= 450
    expect(page.locator('.python-extra')).not_to_have_attribute('open', '')
    long_code = '\n'.join(f'print({i})' for i in range(40))
    code.fill(long_code)
    expect(code).to_have_value(long_code)
    expect(page.locator('#run-python')).to_be_in_viewport()
    page.locator('#open-notes').click()
    page.locator('#notes-text').fill('План решения IP')
    page.locator('#dock-notes').click()
    expect(page.locator('#python-window')).to_be_visible()
    expect(page.locator('#notes-window')).to_be_visible()
    python_box = page.locator('#python-window').bounding_box()
    notes_box = page.locator('#notes-window').bounding_box()
    assert python_box['y'] + python_box['height'] <= notes_box['y'] + 2
    assert code.bounding_box()['height'] >= 260
    divider = page.get_by_role('separator', name='Высота окон Python и заметок')
    divider.press('ArrowDown')
    expect(divider).to_have_attribute('aria-valuenow', '75')
    divider.press('ArrowUp')
    expect(divider).to_have_attribute('aria-valuenow', '70')
    page.locator('#notes-draw-tab').click()
    canvas = page.locator('#notes-canvas').bounding_box()
    page.mouse.move(canvas['x'] + 20, canvas['y'] + 20)
    page.mouse.down()
    page.mouse.move(canvas['x'] + 90, canvas['y'] + 60, steps=6)
    page.mouse.up()
    expect(page.locator('#notes-status')).to_have_text('Сохранено')
    page.locator('#close-notes').click()
    page.locator('#close-python').click()
    page.reload()
    page.get_by_role('button', name='Продолжить', exact=True).click()
    page.locator('#open-notes').click()
    expect(page.locator('#notes-text')).to_have_value('План решения IP')


def test_docked_python_keeps_task_and_navigation_at_classroom_scale(page, student_account):
    # 1366×768 at 125% zoom leaves approximately this much CSS space.
    page.set_viewport_size({'width': 1093, 'height': 614})
    login_student(page, student_account)
    start_training(page, pools=(13,))
    answer = page.locator('#answer')
    assert answer.evaluate('(field) => field.tagName') == 'INPUT'
    page.locator('#open-python').click()
    code = page.locator('#python-code')
    long_code = '\n'.join(f'print({line})' for line in range(45))
    code.fill(long_code)
    dock = page.locator('#dock-python')
    dock.press('Enter')
    panel = page.locator('#python-window')
    expect(panel).to_have_class(re.compile('docked'))
    assert answer.bounding_box()['width'] > 320
    assert code.bounding_box()['height'] > 300
    expect(page.locator('#run-python')).to_be_in_viewport()
    page.screenshot(path='.pytest_cache/browser/python-docked-classroom.png')
    toggle = page.locator('#toggle-exam-pools')
    toggle.press('Enter')
    expect(toggle).to_have_attribute('aria-expanded', 'true')
    expect(page.locator('#exam-pools')).to_be_visible()
    dock.press('Enter')
    expect(panel).not_to_have_class(re.compile('docked'))
    expect(code).to_have_value(long_code)


def test_python_run_click_on_first_frame_after_shrinking(page, student_account):
    page.set_viewport_size({'width': 1920, 'height': 1080})
    login_student(page, student_account)
    start_training(page)
    page.locator('#open-python').click()
    page.locator('#python-code').fill('# строка\n' * 44 + 'print(256)')
    page.locator('#dock-python').click()
    page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => resolve(true)))')
    page.set_viewport_size({'width': 1366, 'height': 768})
    frame = page.evaluate("""() => new Promise(resolve => requestAnimationFrame(() => {
        const rect = selector => document.querySelector(selector).getBoundingClientRect();
        const b = rect('#run-python'), x = b.x + b.width / 2, y = b.y + b.height / 2;
        resolve({x, y, bottom: Math.max(rect('#python-code').bottom, rect('.python-line-numbers').bottom),
            panel: rect('.python-run-controls').top,
            hits: [x, b.left + 5, b.right - 5].map(px => document.elementFromPoint(px, y)?.id)});
    }))""")
    # Не даём автоожиданию locator.click() скрыть перехват указателя.
    page.mouse.click(frame['x'], frame['y'])
    assert frame['hits'] == ['run-python'] * 3, frame
    assert frame['bottom'] <= frame['panel'], frame
    expect(page.locator('#program-output')).to_contain_text('256', timeout=70000)


def test_python_field_fits_with_expanded_output_and_notes(page, student_account):
    page.set_viewport_size({'width': 1920, 'height': 1080})
    login_student(page, student_account)
    start_training(page)
    page.locator('#open-python').click()
    code = page.locator('#python-code')
    code.fill('# строка\n' * 44 + 'print(256)')
    page.locator('#dock-python').click()
    page.locator('#expand-python-output').click()
    page.locator('#open-notes').click()
    page.locator('#dock-notes').click()
    page.set_viewport_size({'width': 1366, 'height': 768})
    assert code.evaluate("""c => c.offsetHeight <= Math.min(
        c.parentElement.clientHeight, c.closest('.python-editor-layout').clientHeight
    )""")


def test_python_navigates_to_error_in_long_code(page, student_account):
    page.set_viewport_size({'width': 1366, 'height': 768})
    login_student(page, student_account)
    start_training(page)
    page.locator('#open-python').click()
    page.locator('#dock-python').click()
    editor = page.locator('#python-code')
    lines = ['# строка ' + str(i) for i in range(1, 41)]
    lines[35] = 'print(1 / 0)'
    code = '\n'.join(lines)
    editor.fill(code)
    numbers = page.locator('.python-line-numbers')
    assert numbers.inner_text().splitlines() == [str(i) for i in range(1, 41)]
    page.locator('#run-python').click()
    jump = page.get_by_role('button', name='К строке 36')
    expect(jump).to_be_visible(timeout=70000)
    jump.click()
    expect(editor).to_be_focused()
    expect(editor).to_have_value(code)
    assert editor.evaluate('el => el.value.slice(el.selectionStart, el.selectionEnd)') == lines[35]
    assert editor.evaluate('el => el.scrollTop') > 0
    page.wait_for_function(
        "document.querySelector('.python-line-numbers').scrollTop === document.querySelector('#python-code').scrollTop"
    )
    output = page.locator('#program-output')
    expect(output).to_contain_text('ZeroDivisionError')
    collapsed = output.bounding_box()['height']
    expand = page.locator('#expand-python-output')
    expand.click()
    expect(expand).to_have_attribute('aria-expanded', 'true')
    assert output.bounding_box()['height'] >= collapsed * 3
    expect(output).to_contain_text('ZeroDivisionError')
    expand.click()
    expect(expand).to_have_attribute('aria-expanded', 'false')
    editor.fill('print("Исправлено")')
    expect(jump).to_be_hidden()
    editor.fill('print(\n')
    page.locator('#run-python').click()
    expect(page.get_by_role('button', name='К строке 1')).to_be_visible(timeout=70000)
    expect(output).to_contain_text('SyntaxError')


def test_offline_recovery_and_conflict(page, browser_context, student_account, browser_server):
    login_student(page, student_account)
    start_training(page)
    page.locator('#answer').fill('26')
    expect(page.locator('#saved')).to_have_text('Сохранено')
    browser_context.set_offline(True)
    page.locator('#answer').fill('local offline')
    expect(page.locator('#connection-status')).to_contain_text('Нет связи')
    browser_context.set_offline(False)
    expect(page.locator('#saved')).to_have_text('Сохранено', timeout=20000)
    eid = int(page.locator('#root > .columns > section > p').first.inner_text().split('№')[1])
    server_answer = browser_context.request.get(f'{browser_server}/api/exam?exam_id={eid}').json()[
        'answers'
    ][0]
    assert server_answer['text'] == 'local offline'
    browser_context.set_offline(True)
    page.locator('#answer').fill('conflicting local')
    expect(page.locator('#connection-status')).to_contain_text('Нет связи')
    # Browser request routing only cuts the UI network. The second client represents another window.
    import httpx

    cookies = {cookie['name']: cookie['value'] for cookie in browser_context.cookies()}
    changed = httpx.put(
        f'{browser_server}/api/answers/13',
        cookies=cookies,
        trust_env=False,
        json={'exam_id': eid, 'text': 'other window'},
        headers={'X-Requested-With': 'EGE'},
    )
    assert changed.status_code == 200
    browser_context.set_offline(False)
    expect(page.locator('#message')).to_contain_text('другом окне', timeout=20000)
    page.reload()
    page.get_by_role('button', name='Продолжить', exact=True).click()
    expect(page.locator('#answer')).to_have_value('other window')
    expect(page.locator('#local-draft-warning')).to_contain_text('другом окне')


def test_teacher_sections_and_dark_mobile(page, browser_server):
    page.get_by_text('Вход учителя', exact=True).click()
    page.locator('#teacher-login [name=login]').fill('teacher')
    page.locator('#teacher-login [name=password]').fill(TEACHER_PASSWORD)
    page.get_by_role('button', name='Войти как учитель', exact=True).click()
    page.locator('#admin-tab-settings').click()
    expect(page.locator('#admin-panel-settings')).to_be_visible()
    page.locator('#admin-tab-works').click()
    page.locator('#analytics-section > summary').click()
    page.locator('#analytics-filter button').click()
    expect(page.locator('#analytics-result')).to_contain_text('Работ:')
    page.locator('#analytics-filter [name=mode]').select_option('practice')
    expect(page.locator('#analytics-filter [name=variant_id]')).to_be_visible()
    page.locator('#analytics-filter button').click()
    expect(page.get_by_role('link', name='Статистика CSV')).to_have_attribute(
        'href', re.compile(r'mode=practice')
    )
    page.set_viewport_size({'width': 430, 'height': 960})
    page.locator('#admin-tab-variants').click()
    expect(page.locator('#admin-panel-variants')).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    assert page.evaluate('getComputedStyle(document.documentElement).colorScheme') == 'dark'


def test_exam_timer_blocks_late_answer(
    page, student_account, browser_data, browser_context, browser_server
):
    login_student(page, student_account)
    page.get_by_role('button', name='Начать случайный вариант', exact=True).click()
    page.locator('#answer').fill('2')
    expect(page.locator('#saved')).to_have_text('Сохранено')
    eid = browser_context.request.get(browser_server + '/api/exam').json()['exam']['id']
    # Only the isolated test database is touched; no production test-only API exists.
    with sqlite3.connect(browser_data / 'data' / 'exam.db') as connection:
        connection.execute('UPDATE exams SET deadline=? WHERE id=?', (time.time() + 2, eid))
    page.reload()
    page.get_by_role('button', name='Продолжить', exact=True).click()
    expect(page.locator('#answer')).to_be_disabled(timeout=10000)
    expect(page.locator('#message')).to_contain_text('Время истекло')
    rejected = browser_context.request.put(
        browser_server + '/api/answers/1',
        data={'exam_id': eid, 'text': 'late'},
        headers={'X-Requested-With': 'EGE'},
    )
    assert rejected.status == 409


def test_teacher_paged_lists_lazy_tabs_and_retained_forms(page, browser_data):
    # All rows belong to the isolated browser fixture, never the working database.
    with sqlite3.connect(browser_data / 'data' / 'exam.db') as c:
        for number in range(25):
            c.execute(
                'INSERT INTO tasks(pool,title,body,kind,expected) VALUES(1,?,?,?,?)',
                (f'Постраничное {number:02}', 'Тест страницы', 'number', '2'),
            )
            uid = c.execute(
                "INSERT INTO users(login,name,password,role,last_name,first_name,created_at,access_code) VALUES(?,?,?,'student',?,?,?,?)",
                (
                    f'page-{number}',
                    f'Этапов{number:02} Ученик',
                    '',
                    f'Этапов{number:02}',
                    'Ученик',
                    time.time(),
                    f'{80000 + number}',
                ),
            ).lastrowid
            if number == 0:
                for _ in range(25):
                    eid = c.execute(
                        'INSERT INTO exams(user_id,started,deadline,finished) VALUES(?,?,?,?)',
                        (uid, time.time(), time.time() - 20, time.time()),
                    ).lastrowid
                    c.execute(
                        'INSERT INTO answers(exam_id,pool,task_id,text) VALUES(?,1,1,?)', (eid, '2')
                    )
    requests = []
    page.on('request', lambda request: requests.append(request.url))
    page.get_by_text('Вход учителя', exact=True).click()
    page.locator('#teacher-login [name=login]').fill('teacher')
    page.locator('#teacher-login [name=password]').fill(TEACHER_PASSWORD)
    page.get_by_role('button', name='Войти как учитель', exact=True).click()
    works = page.locator('#admin-panel-works')
    expect(works.locator('[data-exam-row]')).to_have_count(20)
    assert not any(
        '/api/admin/lists/tasks?' in url
        or '/api/admin/lists/students' in url
        or '/api/admin/exam-sessions' in url
        for url in requests
    )
    works.locator('[data-page-next]').first.click()
    expect(works.locator('.list-pagination').first).to_contain_text('Страница 2')
    works.locator('#exams-sort').select_option('surname-asc')
    expect(works.locator('.list-pagination').first).to_contain_text('Страница 1')
    page.locator('#admin-tab-students').click()
    students = page.locator('#students-panel')
    search = students.locator('.list-filters')
    search.locator('[name=q]').fill('ЭТАПОВ')
    search.get_by_role('button', name='Найти', exact=True).click()
    expect(students.locator('[data-student-row]')).to_have_count(20)
    students.locator('[data-page-next]').click()
    expect(students.locator('[data-student-row]')).to_have_count(5)
    page.locator('#admin-tab-works').click()
    expect(works.locator('#exams-sort')).to_have_value('surname-asc')
    page.locator('#admin-tab-students').click()
    expect(students.locator('[name=q]')).to_have_value('ЭТАПОВ')
    expect(students.locator('.list-pagination')).to_contain_text('Страница 2')
    students.locator('[data-page-prev]').click()
    students.get_by_role('button', name=re.compile('Этапов00')).click()
    expect(students.locator('.profile-started')).to_contain_text('25')
    expect(students.locator('.student-work-row')).to_have_count(20)
    students.locator('[data-page-next]').click()
    expect(students.locator('.student-work-row')).to_have_count(5)
    students.locator('[data-student-result]').first.click()
    expect(students.locator('#student-work-dialog')).to_be_visible()
    students.locator('#close-student-work').click()
    page.locator('#admin-tab-variants').click()
    bank = page.locator('#variant-panel-bank')
    bank.locator('#bank-list-controls [name=pool]').select_option('1')
    bank.locator('#bank-list-controls').get_by_role('button', name='Найти', exact=True).click()
    expect(bank.locator('[data-bank-pool="1"] .task-entry')).to_have_count(20)
    bank.locator('[data-page-next]').click()
    expect(bank.locator('.list-pagination')).to_contain_text('Страница 2')
    # A pool absent from the current page is loaded by clicking its row.
    bank.locator('[data-bank-pool="13"] > summary').click()
    expect(bank.locator('#bank-list-controls [name=pool]')).to_have_value('13')
    expect(bank.locator('[data-bank-pool="13"] .task-entry')).to_have_count(1)
    bank.locator('[data-bank-pool="1"] > summary').click()
    expect(bank.locator('#bank-list-controls [name=pool]')).to_have_value('1')
    bank.locator('[data-page-next]').click()
    expect(bank.locator('.list-pagination')).to_contain_text('Страница 2')
    if bank.locator('[data-bank-pool="1"]').get_attribute('open') is None:
        bank.locator('[data-bank-pool="1"] > summary').click()
    bank.locator('details').filter(has=page.locator('#task')).locator(':scope > summary').click()
    bank.locator('#task [name=title]').fill('Несохранённое условие')
    page.locator('#admin-tab-settings').click()
    page.locator('#admin-tab-variants').click()
    expect(bank.locator('#task [name=title]')).to_have_value('Несохранённое условие')
    expect(bank.locator('[data-bank-pool="1"]')).to_have_attribute('open', '')
    expect(bank.locator('.list-pagination')).to_contain_text('Страница 2')
    bank.get_by_text('Выдать выбранные задания для подготовки', exact=True).click()
    form = bank.locator('#create-practice')
    form.locator('[name=title]').fill('Подборка из другого пула')
    choice = form.locator('[name=task_13]')
    choice.focus()
    expect(choice.locator('option')).to_have_count(2)
    choice.select_option('13')
    form.get_by_role('button', name='Добавить из пула 13', exact=True).click()
    form.get_by_role('button', name='Создать подборку и получить код', exact=True).click()
    expect(page.locator('#variant-panel-fixed')).to_be_visible()
    expect(page.locator('#fixed-variants-panel')).to_contain_text('Подборка из другого пула')
    fixed_form = page.locator('#create-fixed-variant')
    fixed_form.locator('xpath=..').locator(':scope > summary').click()
    group = fixed_form.locator('#fixed-linked-group')
    group.select_option(index=1)
    for pool in (19, 20, 21):
        expect(fixed_form.locator(f'[name=task_{pool}]')).to_have_value(str(pool))


def test_single_source_import_preview_save_and_offline_display(
    page, browser_context, browser_server
):
    page.get_by_text('Вход учителя', exact=True).click()
    page.locator('#teacher-login [name=login]').fill('teacher')
    page.locator('#teacher-login [name=password]').fill(TEACHER_PASSWORD)
    page.get_by_role('button', name='Войти как учитель', exact=True).click()
    page.locator('#admin-tab-variants').click()
    page.get_by_role('button', name='Импорт с сайта', exact=True).click()
    dialog = page.locator('#content-dialog')
    dialog.locator('#source-fetch [name=url]').fill('880001')
    dialog.get_by_role('button', name='Получить предпросмотр', exact=True).click()
    expect(dialog.locator('#source-status')).to_contain_text('Предпросмотр готов')
    expect(dialog.locator('#source-condition table')).to_have_count(1)
    expect(dialog.locator('#source-condition .katex')).to_have_count(1)
    assert (
        dialog.locator('#source-condition td').evaluate(
            '(cell)=>getComputedStyle(cell).borderTopStyle'
        )
        == 'solid'
    )
    dialog.locator('#source-condition').screenshot(
        path='.pytest_cache/browser/source-condition.png'
    )
    expect(dialog.locator('.source-assets img')).to_be_visible()
    assert dialog.locator('.source-assets img').evaluate(
        '(image)=>image.complete&&image.naturalWidth>0'
    )
    expect(dialog.locator('.source-assets')).to_contain_text('данные.csv')
    # Preview has not created a task yet.
    assert (
        browser_context.request.get(
            browser_server + '/api/admin/lists/tasks?q=Синтетическая'
        ).json()['total']
        == 0
    )
    form = dialog.locator('#source-save')
    form.locator('[name=expected]').fill('43')
    form.locator('[name=reviewed]').check()
    form.get_by_role('button', name='Сохранить в банк', exact=True).click()
    expect(dialog).not_to_be_visible()
    bank = page.locator('#variant-panel-bank')
    pool = bank.locator('[data-bank-pool="3"]')
    pool.locator(':scope > summary').click()
    entry = pool.locator('.task-entry').filter(has_text='Синтетическая таблица для импорта')
    entry.locator(':scope > summary').click()
    expect(entry.locator(':scope > .card > .body table')).to_have_count(1)
    expect(entry.locator(':scope > .card > .body .katex')).to_have_count(1)
    expect(entry).to_contain_text('Эталон: 43')
    expect(entry).to_contain_text('Источник: 100points.ru')
    image_url = entry.locator('img').get_attribute('src')
    assert browser_context.request.get(browser_server + image_url).ok
    link = entry.get_by_role('link', name='Скачать: данные.csv', exact=True)
    assert (
        browser_context.request.get(browser_server + link.get_attribute('href')).body()
        == b'value\n42\n'
    )
    # The test browser forbids all external requests, including fonts and images.
    assert page.evaluate('typeof katex.renderToString') == 'function'
    page.get_by_role('button', name='Импорт с сайта', exact=True).click()
    dialog = page.locator('#content-dialog')
    dialog.locator('#source-fetch [name=url]').fill('880001')
    dialog.get_by_role('button', name='Получить предпросмотр', exact=True).click()
    expect(dialog.locator('#source-draft')).to_contain_text('Уже в банке')
    expect(dialog.get_by_role('button', name='Сохранить в банк', exact=True)).to_be_disabled()
    token = dialog.locator('.source-assets img').get_attribute('src').split('/')[4]
    expect(dialog.locator('#source-save')).to_contain_text('уже есть в банке')
    expect(dialog.locator('#source-save [name=reviewed]')).to_be_hidden()
    dialog.get_by_role('button', name='✕ Закрыть', exact=True).click()
    expect(dialog).not_to_be_visible()
    # Cancellation removes staged attachments, without touching the committed task.
    page.wait_for_timeout(150)
    assert (
        browser_context.request.get(
            browser_server + f'/api/admin/source-import/{token}/files/0'
        ).status
        == 404
    )
    page.get_by_role('button', name='Импорт с сайта', exact=True).click()
    dialog.locator('#source-fetch [name=url]').fill('880001')
    dialog.get_by_role('button', name='Получить предпросмотр', exact=True).click()
    dialog.get_by_role('button', name=re.compile('Открыть задание №')).click()
    expect(dialog).not_to_be_visible()
    expect(page.locator('.task-entry form:visible [name=expected]')).to_have_value('43')


def test_bulk_work_delete_selection_pages_and_confirmation(
    page, browser_data, browser_context, browser_server
):
    with sqlite3.connect(browser_data / 'data' / 'exam.db') as c:
        uid = c.execute(
            "INSERT INTO users(login,name,password,role,last_name,first_name) VALUES('bulk-browser','Удаляемый Ученик','','student','Удаляемый','Ученик')"
        ).lastrowid
        ids = []
        for _ in range(22):
            eid = c.execute(
                'INSERT INTO exams(user_id,started,deadline,finished) VALUES(?,?,?,?)',
                (uid, time.time(), time.time() + 600, time.time()),
            ).lastrowid
            c.execute('INSERT INTO answers(exam_id,pool,task_id,text) VALUES(?,1,1,?)', (eid, '2'))
            ids.append(eid)
    page.get_by_text('Вход учителя', exact=True).click()
    page.locator('#teacher-login [name=login]').fill('teacher')
    page.locator('#teacher-login [name=password]').fill(TEACHER_PASSWORD)
    page.get_by_role('button', name='Войти как учитель', exact=True).click()
    works = page.locator('#admin-panel-works')
    form = works.locator('.list-filters')
    form.locator('[name=q]').fill('Удаляемый')
    form.get_by_role('button', name='Найти', exact=True).click()
    expect(works.locator('[data-select-work]')).to_have_count(20)
    expect(works.locator('[data-delete-selected-works]')).to_be_disabled()
    first = works.locator('[data-select-work]').first
    selected_id = int(first.get_attribute('data-select-work'))
    row = works.locator(f'[data-exam-row="{selected_id}"]')
    more = row.locator('.work-more summary')
    for width in (1440, 430):
        page.set_viewport_size({'width': width, 'height': 900})
        more.click()
        bounds = [
            row.locator(selector).bounding_box()
            for selector in (
                '[data-result]',
                'summary',
                '[data-add-work-time]',
                '[data-delete-exam]',
            )
        ]
        centers = [box['y'] + box['height'] / 2 for box in bounds]
        assert max(centers) - min(centers) <= 1
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        more.click()
    page.set_viewport_size({'width': 1440, 'height': 1000})
    first.check()
    expect(works.locator('[data-select-page]')).to_have_js_property('indeterminate', True)
    works.locator('[data-page-next]').first.click()
    expect(works.locator('[data-select-work]')).to_have_count(2)
    expect(works.locator('[data-selection-count]')).to_contain_text('Вне этой страницы: 1')
    works.locator('[data-select-page]').check()
    expect(works.locator('[data-selection-count]')).to_contain_text('Выбрано: 3')
    visible = [
        int(value)
        for value in works.locator('[data-select-work]').evaluate_all(
            '(nodes)=>nodes.map(n=>n.dataset.selectWork)'
        )
    ]
    page.once('dialog', lambda dialog: dialog.dismiss())
    works.locator('[data-delete-selected-works]').click()
    expect(works.locator('[data-selection-count]')).to_contain_text('Выбрано: 3')
    assert (
        browser_context.request.get(browser_server + '/api/admin/lists/exams?q=Удаляемый').json()[
            'total'
        ]
        == 22
    )
    page.once('dialog', lambda dialog: dialog.accept())
    works.locator('[data-delete-selected-works]').click()
    expect(page.locator('#message')).to_contain_text('Удалено работ: 3')
    expect(works.locator('[data-select-work]')).to_have_count(19)
    expect(works.locator('[data-selection-count]')).to_contain_text('Выбрано: 0')
    expect(works.locator('[data-delete-selected-works]')).to_be_disabled()
    expect(works.locator('.list-pagination').first).to_contain_text('Страница 1 из 1')
    for eid in [selected_id, *visible]:
        assert (
            browser_context.request.get(browser_server + f'/api/admin/results/{eid}').status == 404
        )
    assert browser_context.request.get(browser_server + f'/api/admin/lists/students/{uid}').ok
    works.locator('[data-select-page]').check()
    expect(works.locator('[data-selection-count]')).to_contain_text('Выбрано: 19')
    works.locator('[data-clear-work-selection]').click()
    expect(works.locator('[data-selection-count]')).to_contain_text('Выбрано: 0')


def test_student_classes_subgroups_filters_sorting_and_assignment(page, browser_data):
    with sqlite3.connect(browser_data / 'data' / 'exam.db') as c:
        for number in range(25):
            c.execute(
                "INSERT INTO users(login,name,password,role,last_name,first_name,class_name,subgroup,created_at) VALUES(?,?,'','student',?,?,?,?,?)",
                (
                    f'class-browser-{number}',
                    f'Классов{number:02} Ученик',
                    f'Классов{number:02}',
                    'Ученик',
                    '11Т' if number < 22 else '10Т',
                    '1' if number < 11 else '2',
                    time.time() + number,
                ),
            )
    page.get_by_text('Вход учителя', exact=True).click()
    page.locator('#teacher-login [name=login]').fill('teacher')
    page.locator('#teacher-login [name=password]').fill(TEACHER_PASSWORD)
    page.get_by_role('button', name='Войти как учитель', exact=True).click()
    page.locator('#admin-tab-students').click()
    panel = page.locator('#students-panel')
    form = panel.locator('.list-filters')
    form.locator('[name=class_filter]').select_option('=11Т')
    expect(panel.locator('[data-student-row]')).to_have_count(20)
    panel.locator('[data-page-next]').click()
    expect(panel.locator('[data-student-row]')).to_have_count(2)
    form.locator('[name=subgroup_filter]').select_option('=2')
    expect(panel.locator('[data-student-row]')).to_have_count(11)
    expect(panel.locator('.list-pagination')).to_contain_text('Страница 1')
    form.locator('[name=order]').select_option('date-desc')
    expect(panel.locator('[data-open-student]').first).to_contain_text('Классов21')
    form.locator('[name=q]').fill('Классов21')
    form.get_by_role('button', name='Найти', exact=True).click()
    expect(panel.locator('[data-student-row]')).to_have_count(1)
    expect(panel.locator('[data-student-row]')).to_contain_text('Класс: 11Т · Подгруппа: 2')
    page.locator('#admin-tab-settings').click()
    page.locator('#admin-tab-students').click()
    expect(form.locator('[name=class_filter]')).to_have_value('=11Т')
    expect(form.locator('[name=subgroup_filter]')).to_have_value('=2')
    expect(form.locator('[name=order]')).to_have_value('date-desc')
    panel.locator('[data-open-student]').click()
    tile = panel.locator('.profile-placement')
    tile.get_by_text('Назначить / изменить', exact=True).click()
    placement = tile.locator('[data-student-placement]')
    placement.locator('[name=class_name]').fill('12Т')
    placement.locator('[name=subgroup]').fill('10')
    placement.get_by_role('button', name='Сохранить класс и подгруппу', exact=True).click()
    expect(tile).to_contain_text('Класс: 12Т')
    expect(tile).to_contain_text('Подгруппа: 10')
    panel.locator('#back-students').click()
    expect(panel.locator('#students-empty')).to_be_visible()
    expect(form.locator('[name=q]')).to_have_value('Классов21')
    form.locator('[name=class_filter]').select_option('=12Т')
    expect(panel.locator('[data-student-row]')).to_have_count(1)
    expect(form.locator('[name=subgroup_filter]')).to_have_value('*')
    form.locator('[name=subgroup_filter]').select_option('=10')
    expect(panel.locator('[data-student-row]')).to_contain_text('Подгруппа: 10')
    panel.locator('[data-open-student]').click()
    tile.get_by_text('Назначить / изменить', exact=True).click()
    placement.locator('[name=class_name]').fill('')
    placement.locator('[name=subgroup]').fill('')
    placement.get_by_role('button', name='Сохранить класс и подгруппу', exact=True).click()
    expect(tile).to_contain_text('Класс: не назначен')
    panel.locator('#back-students').click()
    form.locator('[name=class_filter]').select_option('=')
    form.locator('[name=subgroup_filter]').select_option('=')
    expect(panel.locator('[data-student-row]')).to_have_count(1)
    expect(panel.locator('[data-student-row]')).to_contain_text('Класс: не назначен')
    form.get_by_role('button', name='Сбросить', exact=True).click()
    expect(form.locator('[name=class_filter]')).to_have_value('*')
    expect(form.locator('[name=subgroup_filter]')).to_have_value('*')
    expect(form.locator('[name=q]')).to_have_value('')


def test_settings_tabs_profiles_backup_dirty_state_and_archive(
    page, browser_data, browser_context, browser_server
):
    with sqlite3.connect(browser_data / 'data' / 'exam.db') as c:
        uid = c.execute(
            "INSERT INTO users(login,name,password,role,last_name,first_name,class_name) VALUES('archive-browser','Архивов Ученик','','student','Архивов','Ученик','13З')"
        ).lastrowid
        c.execute(
            'INSERT INTO exams(user_id,started,deadline,finished) VALUES(?,?,?,?)',
            (uid, time.time() - 100, time.time() - 50, time.time() - 50),
        )
    page.get_by_text('Вход учителя', exact=True).click()
    page.locator('#teacher-login [name=login]').fill('teacher')
    page.locator('#teacher-login [name=password]').fill(TEACHER_PASSWORD)
    page.get_by_role('button', name='Войти как учитель', exact=True).click()
    page.locator('#admin-tab-settings').click()
    expect(page.locator('#settings-panel-profile')).to_be_visible()
    page.locator('#settings-tab-conduct').click()
    conduct_form = page.locator('#conduct-preferences')
    conduct_form.locator('[name=release]').select_option('teacher')
    conduct_form.locator('[name=python]').uncheck()
    conduct_form.locator('[name=notes]').uncheck()
    conduct_form.locator('[name=warnings]').fill('5, 1')
    expect(conduct_form.locator('.settings-unsaved')).to_be_visible()
    conduct_form.get_by_role('button', name='Сохранить правила новых работ', exact=True).click()
    expect(conduct_form.locator('.settings-unsaved')).not_to_be_visible()
    duration = page.locator('#settings')
    duration.locator('[name=duration]').fill('60')
    duration.get_by_role('button').click()
    profile = page.locator('#save-conduct-profile')
    profile.locator('[name=title]').fill('Браузерный профиль')
    profile.get_by_role('button').click()
    row = page.locator('.settings-profile-row').filter(has_text='Браузерный профиль')
    expect(row).to_be_visible()
    page.once('dialog', lambda dialog: dialog.accept())
    page.locator('[data-apply-profile="-2"]').click()
    expect(page.locator('#settings [name=duration]')).to_have_value('45')
    page.once('dialog', lambda dialog: dialog.accept())
    row.get_by_role('button', name='Применить', exact=True).click()
    expect(page.locator('#settings [name=duration]')).to_have_value('60')
    expect(page.locator('#conduct-preferences [name=python]')).not_to_be_checked()
    page.locator('#settings-tab-backups').click()
    backup = page.locator('#auto-backup-settings')
    backup.locator('[name=enabled]').check()
    backup.locator('[name=interval_hours]').fill('1')
    backup.locator('[name=keep]').fill('2')
    backup.get_by_role('button').click()
    expect(backup.locator('.settings-unsaved')).not_to_be_visible()
    page.locator('#auto-backup-run').click()
    expect(page.locator('#auto-backup-status')).to_contain_text('Скачать последнюю')
    href = page.locator('#auto-backup-status a').get_attribute('href')
    assert browser_context.request.get(browser_server + href).body().startswith(b'PK')
    backup.locator('[name=enabled]').uncheck()
    backup.get_by_role('button').click()
    page.locator('#settings-tab-scoring').click()
    expect(page.locator('#preview-scoring-change')).to_be_visible()
    page.locator('#settings-tab-system').click()
    expect(page.locator('#system-status')).to_contain_text('Свободно на диске')
    page.locator('#settings-panel-system').screenshot(
        path='.pytest_cache/browser/settings-system.png'
    )
    page.set_viewport_size({'width': 430, 'height': 960})
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    page.set_viewport_size({'width': 1440, 'height': 1000})
    archive = page.locator('#create-year-archive')
    archive.locator('[name=label]').fill('Тестовый учебный год')
    archive.locator('[name=before]').fill(
        (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
    )
    archive.locator('[name=class_name]').fill('13З')
    archive.locator('[name=students]').check()
    page.once('dialog', lambda dialog: dialog.accept())
    archive.get_by_role('button').click()
    expect(page.locator('#year-archive-list')).to_contain_text('Учеников: 1 · Работ: 1')
    assert (
        browser_context.request.get(browser_server + '/api/admin/lists/students?q=Архивов').json()[
            'total'
        ]
        == 0
    )
    assert (
        browser_context.request.get(
            browser_server + '/api/admin/lists/students?q=Архивов&archive=archived'
        ).json()['total']
        == 1
    )
    page.once('dialog', lambda dialog: dialog.accept())
    page.locator('[data-restore-year="Тестовый учебный год"]').click()
    expect(page.locator('#year-archive-list')).to_contain_text('Архивов нет')
    assert browser_context.request.get(browser_server + f'/api/admin/lists/students/{uid}').ok


def test_student_publication_and_disabled_tools_in_browser(
    page, browser_context, browser_server, student_account
):
    with httpx.Client(base_url=browser_server, trust_env=False) as teacher:
        teacher.post('/api/login', json={'login': 'teacher', 'password': TEACHER_PASSWORD})
        conduct = teacher.get('/api/admin/preferences').json()['config']['conduct']
        conduct.update(
            release='teacher',
            show_score=True,
            show_errors=True,
            show_reference=True,
            python=False,
            notes=False,
        )
        assert (
            teacher.put(
                '/api/admin/preferences/conduct', json=conduct, headers={'X-Requested-With': 'EGE'}
            ).status_code
            == 200
        )
        login_student(page, student_account)
        page.get_by_role('button', name='Начать случайный вариант', exact=True).click()
        expect(page.locator('#open-python')).to_be_disabled()
        expect(page.locator('#open-notes')).to_be_disabled()
        page.locator('#answer').fill('2')
        expect(page.locator('#saved')).to_have_text('Сохранено')
        eid = browser_context.request.get(browser_server + '/api/exam').json()['exam']['id']
        page.locator('#finish').click()
        page.locator('#confirm-finish').click()
        expect(page.locator('#check-all')).to_be_disabled()
        expect(page.locator('#check-all-summary')).to_contain_text('не опубликован')
        assert (
            browser_context.request.get(
                browser_server + f'/api/exam/check-all?exam_id={eid}'
            ).status
            == 409
        )
        page.locator('#logout').click()
        page.get_by_text('Вход учителя', exact=True).click()
        page.locator('#teacher-login [name=login]').fill('teacher')
        page.locator('#teacher-login [name=password]').fill(TEACHER_PASSWORD)
        page.get_by_role('button', name='Войти как учитель', exact=True).click()
        page.locator(f'[data-result="{eid}"]').click()
        page.locator('#results').get_by_role(
            'button', name='Опубликовать результаты ученику', exact=True
        ).click()
        expect(page.locator('#results')).to_contain_text('Результаты доступны ученику')
        expect(
            page.locator('#results').get_by_role('button', name='Опубликовать результаты ученику')
        ).to_have_count(0)
        page.locator('#logout').click()
        login_student(page, student_account)
        page.locator(f'[data-open-exam="{eid}"]').click()
        expect(page.locator('#check-all')).to_be_enabled()
        page.locator('#check-all').click()
        expect(page.locator('[data-pool="1"]')).to_have_class(re.compile(r'correct'))


def test_hidden_reads_pause_but_pending_answer_is_saved(
    page, browser_context, browser_server, student_account
):
    page.clock.install()
    page.reload()
    login_student(page, student_account)
    start_training(page)
    requests = []
    page.on('request', lambda request: requests.append(request.url))
    page.locator('#answer').fill('hidden draft')
    set_test_visibility(page, True)
    page.clock.run_for(1000)
    expect(page.locator('#saved')).to_have_text('Сохранено')
    requests.clear()
    page.clock.run_for(65000)
    page.wait_for_timeout(100)
    assert not requests
    eid = browser_context.request.get(browser_server + '/api/exam').json()['exam']['id']
    assert (
        browser_context.request.get(browser_server + f'/api/exam?exam_id={eid}').json()['answers'][
            0
        ]['text']
        == 'hidden draft'
    )
    set_test_visibility(page, False)
    page.wait_for_timeout(150)
    assert any('/heartbeat' in url for url in requests)


def test_server_failure_backoff_and_state_first_recovery(
    page, browser_context, browser_server, student_account
):
    page.clock.install()
    page.reload()
    login_student(page, student_account)
    start_training(page)
    failures = []

    def unavailable(route):
        failures.append(route.request.url)
        route.fulfill(status=503, json={'detail': 'Синтетический сбой сервера'})

    page.route('**/api/**', unavailable)
    page.locator('#answer').fill('first offline')
    page.clock.run_for(700)
    expect(page.locator('#connection-status')).to_contain_text('Нет связи')
    assert len(failures) == 1
    page.clock.run_for(3000)
    page.locator('#answer').fill('latest offline')
    page.clock.run_for(700)
    assert len(failures) == 1  # Typing doesn't bypass the automatic cooldown.
    page.clock.run_for(2000)
    page.wait_for_timeout(100)
    assert len(failures) == 2
    assert page.evaluate('backgroundRetrySeconds()') >= 9
    page.clock.run_for(8000)
    assert len(failures) == 2
    page.unroute('**/api/**', unavailable)
    recovered = []
    page.on('request', lambda request: recovered.append(request.url))
    set_test_visibility(page, True)
    set_test_visibility(page, False)
    expect(page.locator('#saved')).to_have_text('Сохранено')
    assert recovered[0].endswith('/heartbeat')
    assert page.evaluate('backgroundRetrySeconds()') == 0
    assert (
        browser_context.request.get(browser_server + '/api/exam').json()['answers'][0]['text']
        == 'latest offline'
    )


def test_failed_home_navigation_keeps_timer_and_draft(
    page, browser_context, browser_server, student_account
):
    page.clock.install()
    page.reload()
    login_student(page, student_account)
    page.get_by_role('button', name='Начать случайный вариант', exact=True).click()
    expect(page.locator('#answer')).to_be_visible()
    original = browser_context.request.get(browser_server + '/api/exam').json()['exam']

    def unavailable(route):
        route.fulfill(status=503, json={'detail': 'Синтетический сбой сервера'})

    page.route('**/api/**', unavailable)
    page.locator('#answer').fill('pending navigation draft')
    page.clock.run_for(700)
    expect(page.locator('#connection-status')).to_contain_text('Нет связи')
    before = page.evaluate('examData.exam.remaining')
    page.locator('#back-my-exams').click()
    expect(page.locator('#message')).to_contain_text('Синтетический сбой')
    page.clock.run_for(3000)
    assert page.evaluate('examData.exam.remaining') < before - 1
    expect(page.locator('#answer')).to_have_value('pending navigation draft')
    page.unroute('**/api/**', unavailable)
    set_test_visibility(page, True)
    set_test_visibility(page, False)
    expect(page.locator('#saved')).to_have_text('Сохранено')
    stored = browser_context.request.get(browser_server + '/api/exam').json()
    assert stored['exam']['deadline'] == original['deadline']
    assert stored['answers'][0]['text'] == 'pending navigation draft'


def test_offline_expiry_preserves_draft_until_teacher_resumes(
    page, browser_data, browser_context, browser_server, student_account
):
    login_student(page, student_account)
    page.get_by_role('button', name='Начать случайный вариант', exact=True).click()
    expect(page.locator('#answer')).to_be_visible()
    eid = browser_context.request.get(browser_server + '/api/exam').json()['exam']['id']
    with sqlite3.connect(browser_data / 'data' / 'exam.db') as c:
        c.execute('UPDATE exams SET deadline=? WHERE id=?', (time.time() + 4, eid))
    page.reload()
    page.get_by_role('button', name='Продолжить', exact=True).click()
    deadline = browser_context.request.get(browser_server + '/api/exam').json()['exam']['deadline']
    browser_context.set_offline(True)
    page.locator('#answer').fill('late local draft')
    expect(page.locator('#answer')).to_be_disabled(timeout=10000)
    writes = []
    page.on(
        'request',
        lambda request: writes.append(request.url) if '/api/answers/' in request.url else None,
    )
    browser_context.set_offline(False)
    expect(page.locator('#local-draft-warning')).to_contain_text('Работа закрыта', timeout=10000)
    stored = browser_context.request.get(browser_server + '/api/exam').json()
    assert stored['exam']['deadline'] == deadline and stored['answers'][0]['text'] == ''
    assert not writes
    with httpx.Client(base_url=browser_server, trust_env=False) as teacher:
        teacher.post('/api/login', json={'login': 'teacher', 'password': TEACHER_PASSWORD})
        result = teacher.post(
            f'/api/admin/exams/{eid}/resume',
            json={'minutes': 10},
            headers={'X-Requested-With': 'EGE'},
        )
        assert result.status_code == 200
    set_test_visibility(page, True)
    set_test_visibility(page, False)
    expect(page.locator('#answer')).to_be_enabled()
    expect(page.locator('#answer')).to_have_value('late local draft')
    expect(page.locator('#saved')).to_have_text('Сохранено')
    stored = browser_context.request.get(browser_server + '/api/exam').json()
    assert stored['exam']['deadline'] > deadline
    assert stored['answers'][0]['text'] == 'late local draft'
    assert stored['answers'][0]['answer_revision'] == 1


def test_student_browser_removes_expired_and_deleted_work_drafts(
    page, browser_context, browser_server, browser_data, student_account
):
    login_student(page, student_account)
    start_training(page, pools=(13,))
    user_id = browser_context.request.get(browser_server + '/api/me').json()['id']
    exam = browser_context.request.get(browser_server + '/api/exam').json()['exam']
    work = exam['id']
    keys = [f'ege-draft:{user_id}:{work}:13', f'ege-notes:{user_id}:{work}']
    flag_key = f'ege-flags:{user_id}:{work}'
    page.evaluate("keys => keys.forEach(key => localStorage.setItem(key, '{}'))", [*keys, flag_key])
    with sqlite3.connect(browser_data / 'data/exam.db') as c:
        c.execute('UPDATE exams SET finished=? WHERE id=?', (time.time() - 16 * 86400 - 1, work))
        c.executemany(
            'INSERT INTO exams(user_id,started,deadline,finished) VALUES(?,?,?,?)',
            [(user_id, exam['started'] + 1, time.time(), time.time()) for _ in range(10)],
        )
    page.locator('#back-my-exams').click()
    expect(page.locator('.student-account')).to_be_visible()
    heading = page.get_by_role('heading', name=re.compile(f'Работа №{work} ·'))
    expect(heading).to_have_count(0)
    assert page.evaluate('keys => keys.map(key => localStorage.getItem(key))', keys) == [None, None]
    assert page.evaluate('key => localStorage.getItem(key)', flag_key) == '{}'
    page.get_by_role('button', name='Далее →').click()
    expect(heading).to_be_visible()
    with httpx.Client(base_url=browser_server, trust_env=False) as teacher:
        teacher.post('/api/login', json={'login': 'teacher', 'password': TEACHER_PASSWORD})
        assert teacher.delete(
            f'/api/admin/exams/{work}', headers={'X-Requested-With': 'EGE'}
        ).is_success
    page.locator('#refresh-my-exams').click()
    expect(heading).to_have_count(0)
    assert page.evaluate('key => localStorage.getItem(key)', flag_key) is None


def test_real_server_restart_recovers_latest_draft(
    page, browser_context, browser_server, student_account
):
    login_student(page, student_account)
    start_training(page)
    page.locator('#answer').fill('before restart')
    expect(page.locator('#saved')).to_have_text('Сохранено')
    original = browser_context.request.get(browser_server + '/api/exam').json()
    browser_server.stop()
    try:
        page.locator('#answer').fill('after restart')
        expect(page.locator('#connection-status')).to_contain_text('Нет связи')
    finally:
        browser_server.start()
    set_test_visibility(page, True)
    set_test_visibility(page, False)
    expect(page.locator('#saved')).to_have_text('Сохранено', timeout=15000)
    stored = browser_context.request.get(browser_server + '/api/exam').json()
    assert stored['exam']['id'] == original['exam']['id']
    assert stored['exam']['deadline'] == original['exam']['deadline']
    assert stored['answers'][0]['text'] == 'after restart'
    assert stored['answers'][0]['answer_revision'] == 2
    page.reload()
    page.get_by_role('button', name='Продолжить', exact=True).click()
    expect(page.locator('#answer')).to_have_value('after restart')


def test_monitor_stops_when_closed_hidden_or_other_section(
    page, browser_context, browser_server, browser_data
):
    browser_context.request.post(
        browser_server + '/api/register', data={'first_name': 'Ученик', 'last_name': 'Мониторный'}
    )
    browser_context.request.post(
        browser_server + '/api/login', data={'login': 'teacher', 'password': TEACHER_PASSWORD}
    )
    pupil = browser_context.request.get(
        browser_server + '/api/admin/lists/students?q=Мониторный&page_size=1'
    ).json()['students'][0]
    assert browser_context.request.post(
        browser_server + '/api/register', data={'first_name': 'Ученик', 'last_name': 'БезСигнала'}
    ).ok
    offline = browser_context.request.get(
        browser_server + '/api/admin/lists/students?q=БезСигнала&page_size=1'
    ).json()['students'][0]
    now = time.time()
    session = browser_context.request.post(
        browser_server + '/api/admin/exam-sessions',
        data={
            'title': 'Экономный монитор',
            'group_name': 'Тест',
            'duration': 60,
            'starts_at': now - 10,
            'ends_at': now + 3600,
            'student_ids': [pupil['id'], offline['id']],
            'variant_id': None,
        },
        headers={'X-Requested-With': 'EGE'},
    )
    assert session.ok, session.text()
    sid = session.json()['id']
    with sqlite3.connect(browser_data / 'data/exam.db') as con:
        eid = con.execute(
            'INSERT INTO exams(user_id,started,deadline,session_id,last_seen,last_saved) VALUES(?,?,?,?,?,?)',
            (offline['id'], now - 120, now + 3600, sid, now - 60, now - 90),
        ).lastrowid
        con.execute(
            'UPDATE exam_session_members SET exam_id=? WHERE session_id=? AND user_id=?',
            (eid, sid, offline['id']),
        )
    page.clock.install()
    page.reload()
    page.locator('#exam-sessions-section > summary').click()
    page.locator('#session-monitor-select').select_option(str(sid))
    expect(page.locator('#session-monitor')).to_contain_text('Экономный монитор')
    monitor = page.locator('#session-monitor')
    offline_button = monitor.get_by_role('button', name='Нет сигнала · 1')
    expect(monitor.get_by_role('button', name='Не приступили · 1')).to_be_visible()
    offline_button.click()
    expect(offline_button).to_have_attribute('aria-pressed', 'true')
    expect(monitor.locator('tbody')).not_to_contain_text('Мониторный')
    expect(monitor.locator('tbody')).to_contain_text('БезСигнала')
    requests = []
    page.on(
        'request',
        lambda request: requests.append(request.url) if '/monitor' in request.url else None,
    )
    page.clock.run_for(6000)
    page.wait_for_timeout(100)
    assert requests
    expect(offline_button).to_have_attribute('aria-pressed', 'true')
    expect(monitor.locator('tbody')).not_to_contain_text('Мониторный')

    page.locator('#exam-sessions-section > summary').click()
    page.wait_for_timeout(100)
    requests.clear()
    page.clock.run_for(20000)
    assert not requests
    page.locator('#exam-sessions-section > summary').click()
    page.clock.run_for(1200)
    page.wait_for_timeout(100)
    assert requests
    page.locator('#admin-tab-settings').click()
    expect(page.locator('#admin-panel-settings')).to_be_visible()
    page.wait_for_timeout(100)
    requests.clear()
    page.clock.run_for(20000)
    assert not requests
    page.locator('#admin-tab-works').click()
    expect(page.locator('#session-monitor')).to_be_visible()
    page.wait_for_timeout(100)
    set_test_visibility(page, True)
    requests.clear()
    page.clock.run_for(30000)
    assert not requests
    set_test_visibility(page, False)
    page.wait_for_timeout(150)
    assert requests


def test_logout_pause_and_resume_ui(page, student_account, browser_server, browser_data):
    headers = {'X-Requested-With': 'EGE'}
    with httpx.Client(base_url=browser_server) as teacher:
        teacher.post('/api/login', json={'login': 'teacher', 'password': TEACHER_PASSWORD})
        config = teacher.get('/api/admin/preferences').json()['config']['conduct']
        teacher.put(
            '/api/admin/preferences/conduct',
            json=config | {'pause_on_logout': True},
            headers=headers,
        )
        try:
            login_student(page, student_account)
            page.locator('#start-new-exam').click()
            expect(page.locator('#answer')).to_be_visible()
            page.locator('#answer').fill('2')
            expect(page.locator('#saved')).to_have_text('Сохранено')
            work = page.request.get(browser_server + '/api/exam').json()['exam']
            page.locator('#logout').click()
            expect(page.locator('#student-login')).to_be_visible()
            with sqlite3.connect(browser_data / 'data' / 'exam.db') as c:
                saved = c.execute(
                    'SELECT paused_remaining FROM exams WHERE id=?', (work['id'],)
                ).fetchone()[0]
                assert saved > 0
                c.execute('UPDATE exams SET deadline=? WHERE id=?', (time.time() - 60, work['id']))
            login_student(page, student_account)
            expect(page.locator('#root')).to_contain_text('Приостановлена')
            page.locator(f'[data-open-exam="{work["id"]}"]').click()
            expect(page.locator('#answer')).to_have_value('2')
            after = page.request.get(browser_server + '/api/exam').json()['exam']
            assert after['paused_remaining'] is None and abs(after['remaining'] - saved) < 3
            assert after['id'] == work['id']
        finally:
            teacher.put('/api/admin/preferences/conduct', json=config, headers=headers)


def test_roster_csv_and_bulk_ui(page, browser_server):
    page.get_by_text('Вход учителя', exact=True).click()
    page.locator('#teacher-login [name=login]').fill('teacher')
    page.locator('#teacher-login [name=password]').fill(TEACHER_PASSWORD)
    page.get_by_role('button', name='Войти как учитель', exact=True).click()
    page.locator('#admin-tab-students').click()
    page.locator('[data-roster-import]').click()
    form = page.locator('#roster-csv-form')
    csv = 'Фамилия;Имя;Класс;Подгруппа\nИмпортБраузер;Анна;11И;1\nИмпортБраузер;Анна;11И;1\nИмпортБраузер;Иван;11И;2'
    page.locator('#roster-file').set_input_files(
        {'name': 'класс.csv', 'mimeType': 'text/csv', 'buffer': csv.encode('cp1251')}
    )
    expect(form.locator('[name=csv]')).to_have_value(csv)
    form.get_by_role('button').click()
    expect(page.locator('#roster-preview')).to_contain_text('Повтор в CSV')
    page.locator('#roster-confirm').click()
    expect(page.locator('#roster-preview')).to_contain_text('Добавлено: 2')
    with page.expect_download() as download:
        page.locator('#roster-download').click()
    exported = download.value.path().read_text(encoding='utf-8-sig')
    assert 'Код входа' in exported and len(re.findall(r'"\d{5}"', exported)) == 2
    page.locator('[data-close-content]').click()
    panel = page.locator('#students-panel')
    filters = panel.locator('.list-filters')
    filters.locator('[name=q]').fill('ИмпортБраузер')
    filters.get_by_role('button', name='Найти', exact=True).click()
    expect(panel.locator('[data-student-row]')).to_have_count(2)
    panel.locator('[data-roster-page]').click()
    panel.locator('[data-roster-bulk]').click()
    bulk = page.locator('#roster-bulk-form')
    bulk.locator('[name=class_name]').fill('11К')
    bulk.locator('[name=subgroup]').fill('3')
    bulk.get_by_role('button').click()
    expect(panel.locator('[data-student-row]').first).to_contain_text('Класс: 11К · Подгруппа: 3')
    panel.locator('[data-roster-page]').click()
    panel.locator('[data-roster-bulk]').click()
    bulk.locator('[name=action]').select_option('archive')
    bulk.locator('[name=label]').fill('Тестовый выпуск')
    bulk.get_by_role('button').click()
    expect(panel.locator('[data-student-row]')).to_have_count(0)
    filters.locator('[name=archive]').select_option('archived')
    expect(panel.locator('[data-student-row]')).to_have_count(2)
    panel.locator('[data-roster-page]').click()
    panel.locator('[data-roster-bulk]').click()
    bulk.locator('[name=action]').select_option('restore')
    bulk.get_by_role('button').click()
    expect(panel.locator('[data-student-row]')).to_have_count(0)
    filters.locator('[name=archive]').select_option('active')
    expect(panel.locator('[data-student-row]')).to_have_count(2)
    page.screenshot(path='.pytest_cache/browser/roster-compact.png', full_page=True)
    page.set_viewport_size({'width': 430, 'height': 920})
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')


def test_bulk_time_and_publication_preview_ui(page, browser_server, browser_data, student_account):
    import json

    with sqlite3.connect(browser_data / 'data' / 'exam.db') as c:
        uid = c.execute(
            'SELECT id FROM users WHERE access_code=?', (student_account['access_code'],)
        ).fetchone()[0]
        ids = []
        for _ in range(22):
            eid = c.execute(
                'INSERT INTO exams(user_id,started,deadline,finished,exam_options) VALUES(?,?,?,?,?)',
                (
                    uid,
                    time.time(),
                    time.time() - 10,
                    time.time() - 10,
                    json.dumps({'release': 'teacher'}),
                ),
            ).lastrowid
            c.execute('INSERT INTO answers(exam_id,pool,task_id,text) VALUES(?,1,1,?)', (eid, '2'))
            ids.append(eid)
    page.get_by_text('Вход учителя', exact=True).click()
    page.locator('#teacher-login [name=login]').fill('teacher')
    page.locator('#teacher-login [name=password]').fill(TEACHER_PASSWORD)
    page.get_by_role('button', name='Войти как учитель', exact=True).click()
    page.locator('#admin-tab-works').click()
    works = page.locator('#admin-panel-works')
    filters = works.locator('.list-filters')
    filters.locator('[name=q]').fill(student_account['last_name'])
    filters.get_by_role('button', name='Найти', exact=True).click()
    expect(works.locator('[data-select-work]')).to_have_count(20)
    chosen = [int(works.locator('[data-select-work]').first.get_attribute('data-select-work'))]
    works.locator('[data-select-work]').first.check()
    works.locator('[data-page-next]').first.click()
    expect(works.locator('[data-select-work]')).to_have_count(2)
    chosen.append(int(works.locator('[data-select-work]').first.get_attribute('data-select-work')))
    works.locator('[data-select-work]').first.check()
    expect(works.locator('[data-selection-count]')).to_contain_text('Выбрано: 2')
    works.locator('[data-work-action=time]').click()
    form = page.locator('#work-action-form')
    form.locator('[name=minutes]').fill('15')
    form.get_by_role('button').click()
    expect(page.locator('#work-action-preview')).to_contain_text('Будут изменены: 2')
    expect(page.locator('#work-action-preview tbody tr')).to_have_count(2)
    page.locator('[data-close-content]').click()
    with sqlite3.connect(browser_data / 'data' / 'exam.db') as c:
        assert (
            c.execute(
                'SELECT COUNT(*) FROM exams WHERE user_id=? AND finished IS NULL', (uid,)
            ).fetchone()[0]
            == 0
        )
    works.locator('[data-work-action=time]').click()
    form.locator('[name=minutes]').fill('15')
    form.get_by_role('button').click()
    page.locator('#confirm-work-action').click()
    expect(page.locator('#message')).to_contain_text('Изменено работ: 2')
    with sqlite3.connect(browser_data / 'data' / 'exam.db') as c:
        assert (
            c.execute(
                'SELECT COUNT(*) FROM exams WHERE user_id=? AND finished IS NULL', (uid,)
            ).fetchone()[0]
            == 2
        )
        assert (
            c.execute(
                'SELECT COUNT(*) FROM answers WHERE exam_id IN (?,?) AND text=?', (*chosen, '2')
            ).fetchone()[0]
            == 2
        )
    with httpx.Client(base_url=browser_server) as pupil:
        pupil.post(
            '/api/login',
            json={
                'last_name': student_account['last_name'],
                'access_code': student_account['access_code'],
            },
        )
        pupil.post(f'/api/finish?exam_id={chosen[0]}', json={}, headers={'X-Requested-With': 'EGE'})
        assert pupil.get(f'/api/exam/check-all?exam_id={chosen[0]}').status_code == 409
        works.get_by_label('Записей на странице').first.select_option('100')
        expect(works.locator('[data-select-work]')).to_have_count(22)
        for eid in chosen:
            works.locator(f'[data-select-work="{eid}"]').check()
        works.locator('[data-work-action=publish]').click()
        form.get_by_role('button').click()
        expect(page.locator('#work-action-preview')).to_contain_text(
            'Будут изменены: 1. Пропущены: 1'
        )
        expect(page.locator('#work-action-preview')).to_contain_text('Работа не завершена')
        page.locator('#confirm-work-action').click()
        expect(page.locator('#message')).to_contain_text('Изменено работ: 1')
        assert pupil.get(f'/api/exam/check-all?exam_id={chosen[0]}').status_code == 200
        assert pupil.get(f'/api/exam/check-all?exam_id={chosen[1]}').status_code == 409
    with sqlite3.connect(browser_data / 'data' / 'exam.db') as c:
        assert c.execute(
            'SELECT id FROM exams WHERE user_id=? AND results_released=1', (uid,)
        ).fetchall() == [(chosen[0],)]
    page.set_viewport_size({'width': 430, 'height': 920})
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')


def test_task_metadata_forms_filters_and_practice_picker(page, browser_server):
    page.get_by_text('Вход учителя', exact=True).click()
    page.locator('#teacher-login [name=login]').fill('teacher')
    page.locator('#teacher-login [name=password]').fill(TEACHER_PASSWORD)
    page.get_by_role('button', name='Войти как учитель', exact=True).click()
    page.locator('#admin-tab-variants').click()
    bank = page.locator('#variant-panel-bank')
    bank.locator('details').filter(has=page.locator('#task')).locator(':scope > summary').click()
    form = bank.locator('#task')
    form.locator('[name=pool]').fill('13')
    form.locator('[name=title]').fill('МетаданныеБраузер')
    form.locator('[name=body]').fill('Учебное условие для проверки меток')
    form.locator('[name=topics]').fill('СетиБраузер, IP-адреса')
    form.locator('[name=difficulty]').select_option('hard')
    form.locator('[name=estimated_minutes]').fill('9')
    form.get_by_role('button', name='Добавить', exact=True).click()
    expect(page.locator('#message')).to_contain_text('Задание добавлено')
    filters = bank.locator('#bank-list-controls .list-filters')
    filters.locator('[name=topic]').select_option('СетиБраузер')
    filters.locator('[name=difficulty]').select_option('hard')
    filters.locator('[name=max_minutes]').fill('10')
    filters.get_by_role('button', name='Найти', exact=True).click()
    expect(bank.locator('.task-entry')).to_have_count(1)
    pool = bank.locator('[data-bank-pool="13"]')
    if pool.get_attribute('open') is None:
        pool.locator(':scope > summary').click()
    entry = bank.locator('.task-entry')
    entry.locator(':scope > summary').click()
    expect(entry).to_contain_text('Сложность: Высокая')
    entry.get_by_role('button', name='Редактировать задание', exact=True).click()
    editor = entry.locator('form')
    expect(editor.locator('[name=topics]')).to_have_value('СетиБраузер, IP-адреса')
    editor.locator('[name=difficulty]').select_option('medium')
    editor.locator('[name=estimated_minutes]').fill('6')
    editor.get_by_role('button', name='Сохранить изменения', exact=True).click()
    expect(bank.locator('.task-entry')).to_have_count(0)
    filters.locator('[name=difficulty]').select_option('medium')
    filters.locator('[name=max_minutes]').fill('6')
    filters.get_by_role('button', name='Найти', exact=True).click()
    expect(bank.locator('.task-entry')).to_have_count(1)
    task = page.request.get(browser_server + '/api/admin/lists/tasks?topic=СетиБраузер').json()[
        'tasks'
    ][0]
    page.locator('#admin-tab-settings').click()
    page.locator('#admin-tab-variants').click()
    expect(filters.locator('[name=topic]')).to_have_value('СетиБраузер')
    expect(filters.locator('[name=difficulty]')).to_have_value('medium')
    page.set_viewport_size({'width': 430, 'height': 920})
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
    page.set_viewport_size({'width': 1440, 'height': 1000})
    bank.get_by_text('Выдать выбранные задания для подготовки', exact=True).click()
    practice = bank.locator('#create-practice')
    practice.locator('[name=title]').fill('Подборка по теме Браузер')
    choice = practice.locator('[name=task_13]')
    picker = choice.locator('xpath=..').locator('xpath=following-sibling::*[1]')
    choice.focus()
    picker.locator('[data-choice-topic]').fill('СетиБраузер')
    picker.locator('[data-choice-difficulty]').select_option('medium')
    picker.locator('[data-choice-minutes]').fill('6')
    picker.get_by_role('button', name='Найти', exact=True).click()
    expect(choice.locator('option')).to_have_count(2)
    choice.select_option(str(task['id']))
    expect(choice.locator('option:checked')).to_contain_text('Средняя · 6 мин.')
    page.set_viewport_size({'width': 430, 'height': 920})
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
    picker.scroll_into_view_if_needed()
    page.screenshot(path='.pytest_cache/browser/task-metadata-picker.png')
    page.set_viewport_size({'width': 1440, 'height': 1000})
    picker.locator('[data-choice-topic]').fill('Несуществующая тема')
    picker.get_by_role('button', name='Найти', exact=True).click()
    expect(picker.locator('[role=status]')).to_contain_text('вне фильтра/страницы сохранено')
    expect(choice).to_have_value(str(task['id']))
    picker.locator('[data-choice-topic]').fill('СетиБраузер')
    picker.get_by_role('button', name='Найти', exact=True).click()
    practice.get_by_role('button', name='Добавить из пула 13', exact=True).click()
    practice.get_by_role('button', name='Создать подборку и получить код', exact=True).click()
    expect(page.locator('#variant-panel-fixed')).to_be_visible()
    expect(page.locator('#fixed-variants-panel')).to_contain_text('Подборка по теме Браузер')


def test_feedback_and_assigned_remedial_practice(
    page, student_account, browser_server, browser_data
):
    headers = {'X-Requested-With': 'EGE'}
    with httpx.Client(base_url=browser_server, trust_env=False) as teacher:
        teacher.post('/api/login', json={'login': 'teacher', 'password': TEACHER_PASSWORD})
        config = teacher.get('/api/admin/preferences').json()['config']['conduct']
        teacher.put(
            '/api/admin/preferences/conduct',
            json=config | {'release': 'teacher', 'show_errors': True, 'show_reference': True},
            headers=headers,
        )
        try:
            login_student(page, student_account)
            page.locator('#start-new-exam').click()
            page.locator('#answer').fill('Ошибка')
            expect(page.locator('#saved')).to_have_text('Сохранено')
            eid = page.request.get(browser_server + '/api/exam').json()['exam']['id']
            page.locator('#finish').click()
            page.locator('#confirm-finish').click()
            expect(page.locator('#check-all')).to_be_disabled()
            with sqlite3.connect(browser_data / 'data' / 'exam.db') as c:
                c.execute('UPDATE answers SET score=1 WHERE exam_id=?', (eid,))
                c.execute('UPDATE answers SET score=2 WHERE exam_id=? AND pool IN (26,27)', (eid,))
                c.execute('UPDATE answers SET score=0 WHERE exam_id=? AND pool=1', (eid,))
            teacher.post(
                '/api/admin/tasks',
                json={
                    'pool': 1,
                    'title': 'Новое задание для ученика',
                    'body': 'Условие для повторения',
                },
                headers=headers,
            )
            page.locator('#logout').click()
            expect(page.locator('#teacher-login')).to_be_attached()
            page.get_by_text('Вход учителя', exact=True).click()
            page.locator('#teacher-login [name=login]').fill('teacher')
            page.locator('#teacher-login [name=password]').fill(TEACHER_PASSWORD)
            page.get_by_role('button', name='Войти как учитель', exact=True).click()
            works = page.locator('#admin-panel-works')
            filters = works.locator('.list-filters')
            filters.locator('[name=q]').fill(student_account['last_name'])
            filters.get_by_role('button', name='Найти', exact=True).click()
            works.locator(f'[data-result="{eid}"]').click()
            results = page.locator('#results')
            first = results.locator('details').first
            first.locator(':scope > summary').click()
            comment = first.locator('[data-feedback-comment="1"]')
            text = '<b>Проверьте порядок вычислений</b>'
            comment.locator('textarea').fill(text)
            first.locator('[data-grade="1"]').get_by_role('button').click()
            expect(page.locator('#message')).to_contain_text('Сначала сохраните комментарии')
            expect(comment.locator('textarea')).to_have_value(text)
            comment.get_by_role('button', name='Сохранить комментарий', exact=True).click()
            expect(comment.locator('[data-comment-status]')).to_have_text('Комментарий сохранён')
            with httpx.Client(base_url=browser_server, trust_env=False) as pupil:
                pupil.post(
                    '/api/login',
                    json={
                        'last_name': student_account['last_name'],
                        'access_code': student_account['access_code'],
                    },
                )
                assert (
                    'teacher_comment'
                    not in pupil.get(f'/api/exam?exam_id={eid}').json()['answers'][0]
                )
            results.get_by_role(
                'button', name='Опубликовать результаты ученику', exact=True
            ).click()
            expect(results).to_contain_text('Результаты доступны ученику')
            results.locator('[data-remedial-practice]').click()
            form = page.locator('#remedial-form')
            form.locator('[name=duration]').fill('20')
            form.get_by_role('button').click()
            expect(page.locator('#remedial-preview tbody tr')).to_have_count(1)
            expect(page.locator('#remedial-preview')).to_contain_text(student_account['last_name'])
            page.set_viewport_size({'width': 430, 'height': 920})
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            page.screenshot(path='.pytest_cache/browser/remedial-preview.png')
            page.set_viewport_size({'width': 1440, 'height': 1000})
            page.locator('#confirm-remedial').click()
            expect(page.locator('#remedial-preview')).to_contain_text('создана и назначена')
            page.locator('[data-close-content]').click()
            page.locator('#logout').click()
            login_student(page, student_account)
            expect(page.locator('[data-start-assignment]')).to_have_count(1)
            page.locator(f'[data-open-exam="{eid}"]:not([data-review-pool])').click()
            expect(page.locator('#teacher-feedback')).to_have_text('Комментарий учителя' + text)
            expect(page.locator('#teacher-feedback b')).to_have_count(0)
            page.locator('#back-my-exams').click()
            page.locator('[data-start-assignment]').click()
            expect(page.locator('#answer')).to_be_enabled()
            expect(page.locator('[data-pool]')).to_have_count(1)
            exam = page.request.get(browser_server + '/api/exam').json()['exam']
            assert exam['id'] != eid and 0 < exam['remaining'] <= 1200
        finally:
            teacher.put('/api/admin/preferences/conduct', json=config, headers=headers)


def test_partial_pool_loads_all_tasks_and_all_pool_clears_filters(page, browser_data):
    with sqlite3.connect(browser_data / 'data' / 'exam.db') as c:
        # Split the pair across pages even when earlier browser scenarios populated the bank.
        before = c.execute('SELECT COUNT(*) FROM tasks WHERE pool<22 AND deleted=0').fetchone()[0]
        padding = (19 - before % 20) % 20
        target_page = (before + padding) // 20 + 2
        for index in range(padding):
            c.execute(
                "INSERT INTO tasks(pool,title,body,kind) VALUES(1,?, 'Условие', 'text')",
                (f'Дополнительное {index}',),
            )
        tid = c.execute(
            "INSERT INTO tasks(pool,title,body,kind) VALUES(22,'Настоящее задание 22','Условие','number')"
        ).lastrowid
    page.get_by_text('Вход учителя', exact=True).click()
    page.locator('#teacher-login [name=login]').fill('teacher')
    page.locator('#teacher-login [name=password]').fill(TEACHER_PASSWORD)
    page.get_by_role('button', name='Войти как учитель', exact=True).click()
    page.locator('#admin-tab-variants').click()
    bank = page.locator('#variant-panel-bank')
    for number in range(2, target_page + 1):
        bank.locator('[data-page-next]').click()
        expect(bank.locator('.list-pagination')).to_contain_text(f'Страница {number} ')
    pool = bank.locator('[data-bank-pool="22"]')
    expect(pool.locator('.task-entry')).to_have_count(1)
    pool.locator(':scope > summary').click()
    expect(bank.locator('#bank-list-controls [name=pool]')).to_have_value('22')
    expect(pool.locator('.task-entry')).to_have_count(2)
    filters = bank.locator('#bank-list-controls .list-filters')
    filters.locator('[name=q]').fill('Настоящее задание 22')
    filters.get_by_role('button', name='Найти', exact=True).click()
    expect(pool.locator('.task-entry')).to_have_count(1)
    if pool.get_attribute('open') is None:
        pool.locator(':scope > summary').click()
    pool.locator('[data-show-all-pool]').click()
    expect(filters.locator('[name=q]')).to_have_value('')
    expect(pool.locator('.task-entry')).to_have_count(2)
    placeholder = pool.locator('.task-entry').filter(has_text='Демонстрационное задание 22')
    placeholder.locator(':scope > summary').click()
    page.once('dialog', lambda dialog: dialog.accept())
    placeholder.get_by_role('button', name='Удалить задание', exact=True).click()
    expect(pool.locator('.task-entry')).to_have_count(1)
    expect(pool).to_contain_text('Настоящее задание 22')
    # Pools 23–27 are reachable from the same global page as well.
    for number in range(23, 28):
        bank.locator(f'[data-bank-pool="{number}"] > summary').click()
        expect(filters.locator('[name=pool]')).to_have_value(str(number))
        expect(bank.locator(f'[data-bank-pool="{number}"] .task-entry')).to_have_count(1)
        row = bank.locator(f'[data-bank-pool="{number}"] .task-entry')
        row.locator(':scope > summary').click()
        page.once('dialog', lambda dialog: dialog.accept())
        row.get_by_role('button', name='Удалить задание', exact=True).click()
        expect(bank.locator(f'[data-bank-pool="{number}"] .task-entry')).to_have_count(0)
    with sqlite3.connect(browser_data / 'data' / 'exam.db') as c:
        assert c.execute('SELECT deleted FROM tasks WHERE id=22').fetchone()[0] == 1
        assert c.execute('SELECT deleted FROM tasks WHERE id=?', (tid,)).fetchone()[0] == 0


def test_edit_and_delete_fixed_variant_ui(page, browser_server):
    headers = {'X-Requested-With': 'EGE'}
    with httpx.Client(base_url=browser_server, trust_env=False) as teacher:
        teacher.post('/api/login', json={'login': 'teacher', 'password': TEACHER_PASSWORD})
        tasks = [
            {'pool': n, 'title': f'Редактируемый {n}', 'body': 'Условие'} for n in range(1, 28)
        ]
        created = teacher.post(
            '/api/admin/fixed-variants',
            json={'title': 'ПравкаБраузер', 'duration': 60, 'tasks': tasks},
            headers=headers,
        ).json()
        replacement = teacher.post(
            '/api/admin/tasks',
            json={'pool': 1, 'title': 'Замена для фиксированного', 'body': 'Новое условие'},
            headers=headers,
        ).json()['id']
    page.get_by_text('Вход учителя', exact=True).click()
    page.locator('#teacher-login [name=login]').fill('teacher')
    page.locator('#teacher-login [name=password]').fill(TEACHER_PASSWORD)
    page.get_by_role('button', name='Войти как учитель', exact=True).click()
    page.locator('#admin-tab-variants').click()
    page.locator('#variant-tab-fixed').click()
    panel = page.locator('#fixed-variants-panel')
    card = (
        panel.locator('details')
        .filter(has=page.locator(f'[data-edit-variant="{created["id"]}"]'))
        .first
    )
    card.locator(':scope > summary').click()
    card.locator('[data-edit-variant]').click()
    form = page.locator('#edit-fixed-variant')
    form.locator('[name=title]').fill('ПравкаБраузер исправлена')
    form.locator('[name=duration]').fill('45')
    choice = form.locator('[name=task_1]')
    choice.focus()
    picker = choice.locator('xpath=..').locator('xpath=following-sibling::*[1]')
    picker.locator('input[type=search]').fill(str(replacement))
    picker.get_by_role('button', name='Найти', exact=True).click()
    expect(choice.locator(f'option[value="{replacement}"]')).to_have_count(1)
    choice.select_option(str(replacement))
    expect(form.locator('[name=task_19]')).to_be_disabled()
    expect(form.locator('[name=task_21]')).to_be_disabled()
    form.get_by_role('button', name='Сохранить вариант', exact=True).click()
    expect(page.locator('#message')).to_contain_text('Код сохранён')
    card.locator(':scope > summary').click()
    expect(card).to_contain_text('ПравкаБраузер исправлена')
    expect(card.locator('.access-code')).to_have_value(created['variant_code'])
    page.once('dialog', lambda dialog: dialog.dismiss())
    card.locator('[data-delete-variant]').click()
    expect(panel.locator(f'[data-delete-variant="{created["id"]}"]')).to_have_count(1)
    page.once('dialog', lambda dialog: dialog.accept())
    card.locator('[data-delete-variant]').click()
    expect(panel.locator(f'[data-delete-variant="{created["id"]}"]')).to_have_count(0)
    expect(page.locator('#message')).to_contain_text('Вариант удалён')


def test_student_list_displays_current_login_code(page, student_account, browser_server):
    page.get_by_text('Вход учителя', exact=True).click()
    page.locator('#teacher-login [name=login]').fill('teacher')
    page.locator('#teacher-login [name=password]').fill(TEACHER_PASSWORD)
    page.get_by_role('button', name='Войти как учитель', exact=True).click()
    page.locator('#admin-tab-students').click()
    panel = page.locator('#students-panel')
    filters = panel.locator('.list-filters')
    filters.locator('[name=q]').fill(student_account['last_name'])
    filters.get_by_role('button', name='Найти', exact=True).click()
    row = panel.locator('[data-student-row]')
    expect(row).to_have_count(1)
    expect(row.locator('.student-login-code')).to_have_text(
        'Код входа: ' + student_account['access_code']
    )
    uid = int(row.get_attribute('data-student-row'))
    changed = page.request.post(
        browser_server + f'/api/admin/students/{uid}/access-code',
        data={},
        headers={'X-Requested-With': 'EGE'},
    ).json()
    panel.locator('#students-refresh').click()
    expect(row.locator('.student-login-code strong')).to_have_text(changed['access_code'])
    page.set_viewport_size({'width': 430, 'height': 920})
    expect(row.locator('.student-login-code')).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
    page.set_viewport_size({'width': 1440, 'height': 1000})
    row.screenshot(path='.pytest_cache/browser/student-list-code.png')


def test_print_forms_pdf_and_teacher_audit_ui(
    page, browser_context, browser_server, student_account, browser_data, request
):
    import base64

    headers = {'X-Requested-With': 'EGE'}
    with httpx.Client(base_url=browser_server, trust_env=False) as teacher:
        teacher.post('/api/login', json={'login': 'teacher', 'password': TEACHER_PASSWORD})
        tid = teacher.post(
            '/api/admin/tasks',
            json={
                'pool': 1,
                'title': 'ПечатьБраузер',
                'body': r'A={a_{0},a_{1}}. \(2^{10}\) <table><tr><td>Данные</td></tr></table><script>window.BAD_PRINT=1</script>',
                'expected': 'PRIVATE_REFERENCE_579 2\n3 4',
                'answer_rows': 2,
                'answer_cols': 2,
            },
            headers=headers,
        ).json()['id']

        def retire_print_task():
            # The next random exam must not inherit this 2x2 printing fixture.
            with sqlite3.connect(browser_data / 'data/exam.db') as db:
                db.execute('UPDATE tasks SET enabled=0 WHERE id=?', (tid,))

        request.addfinalizer(retire_print_task)
        png = base64.b64decode(
            'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2yQAAAABJRU5ErkJggg=='
        )
        teacher.post(
            f'/api/upload?task_id={tid}',
            files={'file': ('image.png', png, 'image/png')},
            headers=headers,
        )
        variant = teacher.post(
            '/api/admin/practice',
            json={'title': 'ПечатьБраузер', 'duration': 20, 'task_ids': [tid]},
            headers=headers,
        ).json()
    with httpx.Client(base_url=browser_server, trust_env=False) as pupil:
        pupil.post(
            '/api/login',
            json={
                'last_name': student_account['last_name'],
                'access_code': student_account['access_code'],
            },
        )
        work = pupil.post(
            '/api/fixed-variants/start',
            json={'variant_code': variant['variant_code']},
            headers=headers,
        ).json()['exam_id']
        pupil.post(f'/api/finish?exam_id={work}', json={}, headers=headers)
    page.get_by_text('Вход учителя', exact=True).click()
    page.locator('#teacher-login [name=login]').fill('teacher')
    page.locator('#teacher-login [name=password]').fill(TEACHER_PASSWORD)
    page.get_by_role('button', name='Войти как учитель', exact=True).click()
    page.locator('#admin-tab-variants').click()
    page.locator('#variant-tab-fixed').click()
    panel = page.locator('#fixed-variants-panel')
    card = (
        panel.locator('details')
        .filter(has=page.locator(f'[data-edit-variant="{variant["id"]}"]'))
        .first
    )
    card.locator(':scope > summary').click()
    with browser_context.expect_page() as opened:
        card.get_by_role('link', name='Печать заданий', exact=True).click()
    printed = opened.value
    printed.wait_for_load_state()
    expect(printed.locator('.condition sub')).to_have_count(2)
    expect(printed.locator('.condition table')).to_have_count(1)
    assert printed.evaluate('window.BAD_PRINT') is None
    assert printed.locator('.condition script').count() == 0
    assert 'PRIVATE_REFERENCE_579' not in printed.content()
    assert printed.locator('img').evaluate('(image)=>image.complete&&image.naturalWidth>0')
    printed.emulate_media(media='print')
    expect(printed.locator('.print-toolbar')).not_to_be_visible()
    pdf = printed.pdf(format='A4', path='.pytest_cache/browser/variant-print.pdf')
    assert pdf.startswith(b'%PDF')
    printed.screenshot(path='.pytest_cache/browser/variant-print.png', full_page=True)
    printed.goto(browser_server + f'/api/admin/print/variant/{variant["id"]}?kind=answers')
    expect(printed.locator('.answer-grid td')).to_have_count(4)
    assert 'PRIVATE_REFERENCE_579' not in printed.content()
    printed.goto(browser_server + f'/api/admin/print/variant/{variant["id"]}?kind=reference')
    expect(printed.locator('.teacher-only')).to_have_text('ТОЛЬКО ДЛЯ УЧИТЕЛЯ')
    assert printed.locator('.reference td').all_text_contents() == [
        'PRIVATE_REFERENCE_579',
        '2',
        '3',
        '4',
    ]
    printed.goto(browser_server + '/api/admin/print/report')
    expect(printed.locator('.grade-report')).to_contain_text(student_account['last_name'])
    assert 'PRIVATE_REFERENCE_579' not in printed.content()
    printed.close()
    page.locator('#admin-tab-settings').click()
    page.locator('#settings-tab-system').click()
    page.locator('#teacher-audit > summary').click()
    audit = page.locator('#teacher-audit')
    expect(audit.locator('tbody tr')).not_to_have_count(0)
    audit.locator('[name=category]').select_option('tasks')
    audit.get_by_role('button', name='Обновить журнал', exact=True).click()
    expect(audit).to_contain_text('Изменён банк заданий')
    assert 'PRIVATE_REFERENCE_579' not in audit.inner_text()
    page.set_viewport_size({'width': 430, 'height': 920})
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')


def capture_state(page, name):
    folder = os.getenv('EGE_AUDIT_DIR')
    if not folder:
        return
    from pathlib import Path

    for w, h in [(1366, 768), (1920, 1080)]:
        page.set_viewport_size(dict(width=w, height=h))
        path = Path(folder) / f'{name}-{w}.png'
        path.parent.mkdir(parents=True, exist_ok=True)
        assert not path.exists()
        page.screenshot(path=path, animations='disabled')


def test_save_recovery_clears_only_confirmed_warning(
    page, student_account, browser_data, python_for_new_work
):
    login_student(page, student_account)
    start_training(page)
    page.locator('#open-python').click()
    page.locator('#dock-python').click()
    page.route('**/api/answers/*', lambda route: route.abort())
    page.locator('#answer').fill('73')
    expect(page.locator('#message')).to_contain_text('Ответ не сохранён')
    expect(page.locator('#python-notice')).to_be_visible()
    capture_state(page, 'failed')
    page.unroute('**/api/answers/*')
    page.context.set_offline(True)
    page.context.set_offline(False)
    expect(page.locator('#saved')).to_have_text('Сохранено', timeout=20000)
    eid = page.evaluate('examData.exam.id')
    with sqlite3.connect(browser_data / 'data/exam.db') as db:
        assert db.execute(
            'select text from answers where exam_id=? and pool=13', (eid,)
        ).fetchone() == ('73',)
    immediate = page.locator('#message').inner_text()
    capture_state(page, 'confirmed')
    page.wait_for_timeout(10000)
    capture_state(page, 'ten-seconds')
    assert 'Ответ не сохранён' not in immediate
    expect(page.locator('#message')).not_to_contain_text('Ответ не сохранён')
    expect(page.locator('#python-notice')).to_be_hidden()
    for selector in ('#saved', '#compact-save-status', '#python-save-status'):
        expect(page.locator(selector)).to_have_text('Сохранено')


def test_save_delayed_ack_and_rejection(page, student_account, browser_server):
    login_student(page, student_account)
    start_training(page)
    page.evaluate("""() => {
        const send = window.fetch;
        window.fetch = async (...args) => {
            const response = await send(...args);
            if (response.ok && args[1]?.method === 'PUT' && args[0].includes('/answers/'))
                await new Promise(resolve => window.releaseAnswer = resolve);
            return response;
        };
    }""")
    answer = page.locator('#answer')
    answer.fill('71')
    page.wait_for_function('!!window.releaseAnswer')
    answer.fill('72')
    answer.fill('73')
    page.evaluate('() => {window.releaseAnswer(); window.releaseAnswer=null}')
    page.wait_for_function('!!window.releaseAnswer')
    expect(page.locator('#saved')).not_to_have_text('Сохранено')
    page.evaluate("() => {notice('Другая ошибка');window.releaseAnswer()}")
    expect(page.locator('#saved')).to_have_text('Сохранено')
    expect(page.locator('#message')).to_have_text('Другая ошибка')
    assert page.request.get(browser_server + '/api/exam').json()['answers'][0]['text'] == '73'
    page.route(
        '**/api/answers/*', lambda route: route.fulfill(status=422, json={'detail': 'Отказ записи'})
    )
    answer.fill('74')
    expect(page.locator('#saved')).to_contain_text('Отказ записи')
    expect(page.locator('#message')).to_contain_text('Отказ записи')


def test_two_answers_during_server_restart(page, student_account, browser_server, browser_data):
    login_student(page, student_account)
    start_training(page, (13, 14))
    eid = page.evaluate('examData.exam.id')
    browser_server.stop()
    try:
        page.locator('#answer').fill('73')
        expect(page.locator('#message')).to_contain_text('Ответ не сохранён')
        page.locator('[data-pool="14"]').click()
        page.locator('#answer').fill('74')
        expect(page.locator('#saved')).not_to_have_text('Сохранено')
    finally:
        browser_server.start()
    page.context.set_offline(True)
    page.context.set_offline(False)
    expect(page.locator('#saved')).to_have_text('Сохранено', timeout=20000)
    with sqlite3.connect(browser_data / 'data/exam.db') as db:
        assert db.execute(
            'select pool,text from answers where exam_id=? order by pool', (eid,)
        ).fetchall() == [(13, '73'), (14, '74')]
    expect(page.locator('#message')).not_to_contain_text('Ответ не сохранён')


def test_probe_full_roster_across_classes(page, browser_data, browser_server):
    with sqlite3.connect(browser_data / 'data/exam.db') as db:
        ids = []
        for i, group in enumerate(('7Г', '7Г', '9Г', '9Г')):
            ids.append(
                db.execute(
                    "INSERT INTO users(login,name,password,role,last_name,first_name,class_name,subgroup,created_at) VALUES(?,?,'','student',?,?,?,?,?)",
                    (
                        f'probe{i}',
                        f'Пробный{i} Ученик',
                        f'Пробный{i}',
                        'Ученик',
                        group,
                        str(i % 2 + 1),
                        time.time(),
                    ),
                ).lastrowid
            )
    assert page.request.post(
        browser_server + '/api/login', data={'login': 'teacher', 'password': TEACHER_PASSWORD}
    ).ok
    page.reload()
    start = page.get_by_role('button', name='Провести пробник')
    start.click()
    f = page.locator('#create-exam-session')
    cls = f.locator('#session-class')
    add = f.locator('#session-select-all')
    submit = f.get_by_role('button', name='Сохранить черновик')
    f.locator('[name=title]').fill('Пробник двух классов')
    for group in ('7Г', '9Г'):
        cls.select_option(group)
        add.click()
        add.click()
    chosen = f.locator('[name=student_ids]:checked')
    expected = chosen.count()
    hidden = f.locator('[name=student_ids]:checked:not(:visible)').count()
    assert hidden >= 2 and expected >= 4
    capture_state(page, 'two-classes')
    expect(f.locator('#session-hidden-count')).to_have_text(f'Вне фильтра: {hidden}')
    expect(f.locator('#session-selection-count')).to_have_text(f'Выбрано: {expected}')
    f.locator('#session-roster summary').click()
    expect(f.locator('#session-roster li')).to_have_count(expected)
    f.get_by_role('button', name='Убрать Пробный0 Ученик', exact=False).click()
    expect(f.locator(f'[value="{ids[0]}"][name=student_ids]')).not_to_be_checked()
    capture_state(page, 'review')
    page.keyboard.press('Escape')
    start.click()
    expect(chosen).to_have_count(expected - 1)
    page.once('dialog', lambda dialog: dialog.dismiss())
    f.locator('#session-replace').click()
    expect(chosen).to_have_count(expected - 1)
    page.once('dialog', lambda dialog: dialog.accept())
    f.locator('#session-replace').click()
    expect(chosen).to_have_count(expected - hidden)
    f.locator('#session-clear-selection').click()
    expect(submit).to_be_disabled()
    for i in [1, 2, 3]:
        cls.select_option('7Г' if i == 1 else '9Г')
        f.locator(f'[value="{ids[i]}"][name=student_ids]').check()
    with page.expect_response(
        lambda r: r.url.endswith('/api/admin/exam-sessions') and r.request.method == 'POST'
    ) as created:
        submit.click()
    response = created.value
    assert sorted(response.request.post_data_json['student_ids']) == sorted(ids[1:])
    sid = response.json()['id']
    page.locator('#launch-exam-session').click()
    expect(page.locator('#message')).to_contain_text('Сессия открыта')
    monitor = page.request.get(f'{browser_server}/api/admin/exam-sessions/{sid}/monitor').json()
    assert sorted(s['id'] for s in monitor['students']) == sorted(ids[1:])


def test_probe_empty_roster(page, browser_server):
    assert page.request.post(
        browser_server + '/api/login', data={'login': 'teacher', 'password': TEACHER_PASSWORD}
    ).ok
    page.route(
        '**/api/admin/exam-sessions',
        lambda route: route.fulfill(json={'students': [], 'sessions': [], 'variants': []}),
    )
    page.reload()
    page.get_by_role('button', name='Провести пробник').click()
    expect(page.locator('#session-select-all')).to_be_disabled()
    expect(page.locator('#session-selection-count')).to_have_text('Выбрано: 0')
    expect(page.locator('#create-exam-session [type=submit]')).to_be_disabled()


def test_analytics_applied_exports(page, browser_data, browser_server, student_account):
    import csv
    from urllib.parse import parse_qs, urlsplit

    with sqlite3.connect(browser_data / 'data/exam.db') as db:
        uid = db.execute(
            'select id from users where last_name=?', (student_account['last_name'],)
        ).fetchone()[0]
        db.execute("update users set class_name='10Я',subgroup='Сводка' where id=?", (uid,))
        sid = db.execute(
            "insert into exam_sessions(title,group_name,duration,starts_at,ends_at,created,status) values('Контроль','10Я',60,1700000000,1700003600,1700000000,'closed')"
        ).lastrowid
        vid = db.execute(
            "insert into fixed_variants(title,duration,created,practice) values('Сети',30,1700000000,1)"
        ).lastrowid
        ids = []
        for i in range(2):
            tid = db.execute(
                "insert into tasks(pool,title,body,kind,expected) values(13,?,'Текст','number','73')",
                (f'Сети {i}',),
            ).lastrowid
            eid = db.execute(
                'insert into exams(user_id,started,deadline,finished,session_id,fixed_variant_id) values(?,1700000000,1700003600,1700000100,?,?)',
                (uid, None if i else sid, vid if i else None),
            ).lastrowid
            db.execute(
                'insert into answers(exam_id,pool,task_id,text) values(?,13,?,?)',
                (eid, tid, str(73 + i)),
            )
            ids.append(eid)
    assert page.request.post(
        browser_server + '/api/login', data={'login': 'teacher', 'password': TEACHER_PASSWORD}
    ).ok
    page.reload()
    page.locator('#analytics-section>summary').click()
    form = page.locator('#analytics-filter')
    panel = page.locator('#analytics-result')
    mode = form.locator('[name=mode]')
    session = form.locator('[name=session_id]')
    form.locator('[name=class_filter]').select_option('=10Я')
    form.locator('[name=subgroup_filter]').select_option('=Сводка')
    form.locator('[name=day]').fill('2023-11-15')
    session.select_option(str(sid))
    for i, kind in enumerate(('exam', 'practice')):
        if i:
            session.select_option('')
            mode.select_option(kind)
            form.locator('[name=variant_id]').select_option(str(vid))
            form.locator('[name=include_running]').check()
        with page.expect_response(re.compile(r'/api/admin/analytics\?')) as response:
            form.locator('button').click()
        params = parse_qs(urlsplit(response.value.url).query)
        assert params == dict(
            mode=[kind],
            day=['2023-11-15'],
            class_name=['10Я'],
            subgroup=['Сводка'],
            **(
                {'variant_id': [str(vid)], 'include_running': ['true']}
                if i
                else {'session_id': [str(sid)]}
            ),
        )
        expect(panel.locator(f'[data-analytics-exam="{ids[i]}"]')).to_be_visible()
        expect(panel).to_contain_text('Работ: 1 · Учеников: 1')
        expect(panel.locator('.analytics-matrix tbody td').nth(12)).to_have_text(str(1 - i))
        for export in ['matrix', 'details', 'statistics', 'xlsx']:
            link = panel.locator(f'a[href*="kind={export}"]')
            assert parse_qs(urlsplit(link.get_attribute('href')).query) == dict(
                params, kind=[export]
            )
            with page.expect_download() as dl:
                link.click()
            if export == 'xlsx':
                from xml.etree import ElementTree
                from zipfile import ZipFile

                with ZipFile(dl.value.path()) as book:
                    sheet = ElementTree.fromstring(book.read('xl/worksheets/sheet1.xml'))
                lines = sheet.findall('.//{*}row')
                assert len(lines) == 3
                variant = lines[1].find('{*}c')
                assert (variant.findtext('{*}v') or variant.findtext('.//{*}t')) == (
                    'Сети' if i else str(ids[i])
                )
                assert student_account['last_name'] in lines[1].findall('{*}c')[1].findtext(
                    './/{*}t'
                )
                assert lines[2].find("{*}c[@r='D3']").findtext('.//{*}t') == str(73 + i)
                assert lines[2].find("{*}c[@r='E3']").findtext('{*}v') == str(1 - i)
                continue
            with dl.value.path().open(encoding='utf-8-sig', newline='') as f:
                rows = list(csv.DictReader(f, delimiter=';'))
            if export == 'statistics':
                rows = [r for r in rows if int(r['Назначено'])]
                assert (
                    len(rows) == 1
                    and rows[0]['Назначено'] == '1'
                    and rows[0]['Полностью верно'] == str(1 - i)
                )
                if i:
                    assert rows[0]['Название задания'] == 'Сети 1'
            else:
                assert (
                    len(rows) == 1
                    and rows[0]['Работа'] == str(ids[i])
                    and student_account['last_name'] in rows[0]['Ученик']
                )
                if export == 'matrix':
                    assert rows[0]['№13'] == str(1 - i)
                else:
                    assert rows[0]['Ответ / вывод'] == str(73 + i)
        with page.expect_popup() as pop:
            panel.get_by_role('link', name='Печать ведомости').click()
        report = pop.value
        report.emulate_media(media='print')
        cells = report.locator('.grade-report tbody td')
        expect(cells).to_have_count(7)
        assert parse_qs(urlsplit(report.url).query) == params
        expect(cells.nth(1)).to_have_text('№' + str(ids[i]))
        expect(cells.first).to_contain_text(student_account['last_name'])
        expect(cells.nth(4)).to_have_text(f'{1 - i}/1')
        capture_state(report, 'print-' + kind)
        report.close()
        form.evaluate('e=>e.scrollIntoView()')
        capture_state(page, 'applied-' + kind)
        mode.select_option('training')
        capture_state(page, 'edited-' + kind)
        expect(form.locator('[name=variant_id]')).to_be_hidden()
        expect(panel.locator('a[href]')).to_have_count(0)
        expect(panel.locator('.content-tools a:visible')).to_have_count(0)
        form.locator('button').focus()
        page.keyboard.press('Tab')
        assert not page.evaluate("document.activeElement.matches('#analytics-result a')")
        expect(panel).to_contain_text('Показать результаты')
        mode.select_option(kind)
        expect(panel.locator('a[href]')).to_have_count(5)
    form.locator('[name=day]').fill('2023-10-01')
    form.locator('button').click()
    expect(panel).to_contain_text('Работ: 0')


def test_analytics_out_of_order_and_failure(page, browser_server):
    assert page.request.post(
        browser_server + '/api/login', data={'login': 'teacher', 'password': TEACHER_PASSWORD}
    ).ok
    page.reload()
    page.locator('#analytics-section>summary').click()
    form = page.locator('#analytics-filter')
    panel = page.locator('#analytics-result')
    button = form.locator('button')
    button.click()
    expect(panel.locator('a[href]')).to_have_count(5)
    page.evaluate("""() => {
        const send=window.fetch;
        window.fetch=async (url,...args)=>{
            const r=await send(url,...args);
            if(url.includes('analytics?') && url.includes('mode=exam'))
                await new Promise(resolve=>window.releaseAnalytics=resolve);
            return r;
        }
    }""")
    button.click()
    page.wait_for_function('!!window.releaseAnalytics')
    expect(panel.locator('a[href]')).to_have_count(0)
    form.locator('[name=mode]').select_option('training')
    button.click()
    expect(panel.locator('a[href*="mode=training"]')).to_have_count(5)
    page.evaluate('async()=>{releaseAnalytics();await new Promise(r=>requestAnimationFrame(r))}')
    expect(panel.locator('a[href*="mode=training"]')).to_have_count(5)
    page.route(
        '**/api/admin/analytics?*',
        lambda route: route.fulfill(status=503, json={'detail': 'Сбой отчёта'}),
    )
    button.click()
    expect(panel).to_contain_text('Сбой отчёта')
    expect(panel.locator('a[href]')).to_have_count(0)


@pytest.mark.parametrize(
    ('fault', 'hint'),
    [
        (403, 'Доступ запрещён'),
        (500, '500'),
        (503, '503'),
        ('proxy', 'некорректный'),
        ('role', 'некорректный'),
        ('network', 'связаться'),
        ('timeout', 'вовремя'),
    ],
    ids=['403', '500', '503', 'proxy', 'role', 'network', 'timeout'],
)
def test_session_boot_unavailable(page, student_account, fault, hint):
    login_student(page, student_account)

    def intercept(route):
        if fault == 'timeout':
            return
        if fault == 'network':
            return route.abort('internetdisconnected')
        if fault == 'proxy':
            return route.fulfill(content_type='text/html', body='<html>proxy</html>')
        if fault == 'role':
            return route.fulfill(json={'name': 'test', 'id': 1, 'role': 'guest'})
        route.fulfill(status=fault, json={'detail': 'error'})

    page.route('**/api/me', intercept)
    page.reload(wait_until='domcontentloaded')
    if fault == 'timeout':
        capture_state(page, 'pending')
    page.wait_for_selector('#retry-boot, #student-login, .student-account', timeout=15000)
    if fault in (403, 503, 'proxy'):
        capture_state(page, str(fault))
    assert page.locator('#student-login, #teacher-login, .student-account, #answer').count() == 0
    expect(page.locator('#logout')).to_be_hidden()
    expect(page.locator('#root')).to_contain_text(hint)
    page.unroute('**/api/me')
    page.locator('#retry-boot').click()
    expect(page.locator('.student-account')).to_be_visible()


@pytest.mark.parametrize('teacher', [False, True])
def test_session_cabinet_retry(page, browser_server, browser_context, student_account, teacher):
    if teacher:
        assert page.request.post(
            browser_server + '/api/login', data={'login': 'teacher', 'password': TEACHER_PASSWORD}
        ).ok
    else:
        login_student(page, student_account)
    path = '**/api/admin/lists/overview' if teacher else '**/api/my-exams*'
    writes = []
    page.on('request', lambda r: writes.append(r.url) if r.method != 'GET' else None)
    page.route(path, lambda r: r.fulfill(status=503, json={'detail': 'busy'}))
    page.reload()
    page.wait_for_selector('#retry-boot, #student-login')
    capture_state(page, 'teacher' if teacher else 'student')
    assert not page.locator('#student-login, #teacher-login').count()
    expect(page.locator('#root')).to_contain_text('503')
    assert page.evaluate('Array.from(backgroundJobs.keys())') == ['drafts']
    page.unroute(path)
    page.locator('#retry-boot').click()
    if teacher:
        expect(page.get_by_role('tab', name='Варианты', exact=True)).to_be_visible()
    else:
        expect(page.locator('.student-account')).to_be_visible()
        assert page.evaluate('Array.from(backgroundJobs.keys())') == ['drafts', 'home']
    assert not writes
    browser_context.clear_cookies()
    page.reload()
    expect(page.locator('#student-login')).to_be_visible()
    expect(page.locator('#logout')).to_be_hidden()
    assert not page.locator('#retry-boot,.student-account,[role=tab]').count()
