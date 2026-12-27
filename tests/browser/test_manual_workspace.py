import os
import sqlite3
import time

import pytest

if os.getenv('EGE_BROWSER_TESTS') != '1':
    pytest.skip('Включите EGE_BROWSER_TESTS=1', allow_module_level=True)

from playwright.sync_api import expect
from conftest import TEACHER_PASSWORD

pytestmark = pytest.mark.browser


@pytest.fixture
def reviews(page, browser_data, browser_server, student_account):
    path = browser_data / 'data/exam.db'
    ids = []
    tasks = []
    with sqlite3.connect(path) as db:
        uid = db.execute(
            'SELECT id FROM users WHERE last_name=?', (student_account['last_name'],)
        ).fetchone()[0]
        now = time.time()
        for i in range(3):
            eid = db.execute(
                'INSERT INTO exams(user_id,started,deadline,finished) VALUES(?,?,?,?)',
                (uid, now - 90 - i, now - 1, now - 2),
            ).lastrowid
            ids.append(eid)
            for n in [26, 27, 53] if i != 2 else [1]:
                tid = db.execute(
                    "INSERT INTO tasks(pool,title,body,kind,expected,answer_rows,answer_cols,enabled) VALUES(?,?,?,'number',?,1,2,0)",
                    (
                        (n - 1) % 27 + 1,
                        'Проверка',
                        r'<table><tr><td>Условие</td></tr></table> \(x^2\)',
                        f'{12 + i} 34',
                    ),
                ).lastrowid
                tasks.append(tid)
                db.execute(
                    'INSERT INTO answers(exam_id,pool,task_id,text,scratch_code,stdin,program_output) VALUES(?,?,?,?,?,?,?)',
                    (eid, n, tid, '12 34', 'print(input())', '123', '123'),
                )
    try:
        assert page.request.post(
            browser_server + '/api/login', data=dict(login='teacher', password=TEACHER_PASSWORD)
        ).ok
        page.reload()
        panel = page.locator('#admin-panel-works')
        q = panel.locator('[name=q]').first
        q.fill(student_account['last_name'])
        q.press('Enter')
        expect(panel.locator('[data-result]')).to_have_count(3)
        panel.locator(f'[data-result="{ids[0]}"]').click()
        expect(page.locator('#results h3').first).to_be_visible()
        expect(page.locator('[data-manual-open]')).to_have_count(1, timeout=1500)
        page.locator('[data-manual-open]').click()
        yield ids
    finally:
        with sqlite3.connect(path) as db:
            for eid in ids:
                db.execute('DELETE FROM answers WHERE exam_id=?', (eid,))
                db.execute('DELETE FROM exams WHERE id=?', (eid,))
            db.executemany('DELETE FROM tasks WHERE id=?', [(t,) for t in tasks])


def test_manual_workspace(page, reviews, browser_server):
    d = page.locator('#manual-review')
    fields = d.locator('[data-score]')
    expect(fields).to_have_count(3)
    expect(d.locator('#review-person option')).to_have_count(3, timeout=1400)
    expect(d.locator('progress')).to_have_attribute('max', '3')
    expect(fields.first.locator('option')).to_have_text(['— / 2', '0 / 2', '1 / 2', '2 / 2'])
    expect(d.locator('#review-slot')).to_be_hidden(timeout=1000)
    expect(d).to_contain_text('26 · 2')
    expand = d.locator('[data-expand-grade]').first
    expand.press('Enter')
    expect(d.locator('.body .katex')).to_have_count(1)
    expect(d.locator('.body td')).to_have_text('Условие')
    expect(d.locator('.body')).not_to_contain_text('<table>')
    expect(d.locator('[data-full]')).to_contain_text('print(input())')
    expect(d.locator('[data-full] .answer-grid')).to_have_count(2)
    expand.press('Enter')
    expect(expand).to_be_focused()
    fields.first.select_option('0')
    page.once('dialog', lambda dialog: dialog.dismiss())
    d.locator('#review-person').select_option(str(reviews[1]))
    expect(d.locator('#review-person')).to_have_value(str(reviews[0]))
    expect(fields.first).to_have_value('0')
    expect(d.locator('progress')).to_have_attribute('value', '0')
    fields.nth(1).select_option('1')
    page.once('dialog', lambda dialog: dialog.dismiss())
    d.locator('[data-next]').click()
    expect(fields.first).to_have_value('0')
    fail = f'**/api/admin/results/{reviews[0]}/27'
    page.route(fail, lambda route: route.abort())
    d.locator('[data-save]').click()
    expect(d).to_contain_text('Не сохранено')
    expect(d).to_contain_text('Сохранено')
    expect(fields.nth(1)).to_have_value('1')
    page.unroute(fail)
    d.locator('[data-save]').click()
    expect(d).to_contain_text('Осталось: 1')
    expect(d.locator('progress')).to_have_attribute('value', '2')
    fields.last.select_option('2')
    d.locator('[data-save-next]').click()
    expect(d).to_contain_text(f'Работа №{reviews[1]}')
    answers = page.request.get(browser_server + f'/api/admin/results/{reviews[0]}').json()[
        'answers'
    ]
    assert [a['score'] for a in answers] == [0, 1, 2]
    d.locator('#review-person').select_option(str(reviews[0]))
    expect(d).to_contain_text('Нет заданий')
    expect(d.locator('progress')).to_have_attribute('value', '3')
    d.get_by_role('button', name='Все ручные', exact=True).click()
    expect(fields).to_have_count(3)
    d.get_by_role('button', name='Требуют проверки', exact=True).click()
    d.locator('[data-next]').click()
    expect(d).to_contain_text(f'Работа №{reviews[1]}')
    d.locator('[data-next]').click()
    expect(d).to_contain_text('Нет заданий')
    d.get_by_role('button', name='Все задания', exact=True).click()
    expect(fields).to_have_count(1)
    d.get_by_role('button', name='По заданиям', exact=True).click()
    expect(d.locator('[data-next]')).to_be_hidden(timeout=1000)
    d.locator('#review-slot').select_option('26')
    expect(fields).to_have_count(2)
    expect(d).to_contain_text('Разные задания')
    expect(fields.first).to_have_value('0')
    fields.last.select_option('2')
    d.locator('[data-save]').click()
    expect(d).to_contain_text('Сохранено')
    assert (
        page.request.get(browser_server + f'/api/admin/results/{reviews[1]}').json()['answers'][0][
            'score'
        ]
        == 2
    )


def test_manual_restart_and_conflict(page, reviews, browser_server):
    d = page.locator('#manual-review')
    field = d.locator('[data-score]').first
    field.select_option('1')
    browser_server.stop()
    try:
        d.locator('[data-save]').click()
        expect(d.locator('[data-state=error]')).to_contain_text('Не сохранено')
    finally:
        browser_server.start()
    expect(field).to_have_value('1')
    d.locator('[data-save]').click()
    expect(d.locator('[data-state=saved]')).to_have_count(1)
    expect(d.locator('[data-reload]')).to_be_enabled()
    path = browser_server + f'/api/admin/results/{reviews[0]}/26'
    assert page.request.post(path, data=dict(score=2), headers={'X-Requested-With': 'EGE'}).ok
    field.select_option('0')
    d.locator('[data-save]').click()
    expect(d.locator('[data-state=error]')).to_contain_text('изменились')
    expect(field).to_have_value('0')
    assert page.request.get(path.rsplit('/', 1)[0]).json()['answers'][0]['score'] == 2


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_forced_active_tab(page, browser_server, theme):
    assert page.request.post(
        browser_server + '/api/login', data=dict(login='teacher', password=TEACHER_PASSWORD)
    ).ok
    page.reload()
    page.locator('#admin-tab-works').wait_for()
    if page.locator('html').get_attribute('data-theme') != theme:
        with page.expect_response('**/api/me/theme'):
            page.locator('#theme-toggle').click()
    page.emulate_media(forced_colors='active')
    try:
        for section in ['settings', 'students', 'works', 'variants']:
            tab = page.locator('#admin-tab-' + section)
            tab.click()
            expect(tab).to_have_attribute('aria-selected', 'true')
            page.keyboard.press('Tab')
            tab.focus()
            expect(tab).to_be_focused()
            assert tab.evaluate('e=>getComputedStyle(e).textDecorationLine') == 'underline'
            assert tab.evaluate('e=>getComputedStyle(e).outlineStyle') != 'none'
    finally:
        if theme == 'light':
            with page.expect_response('**/api/me/theme'):
                page.locator('#theme-toggle').click()
