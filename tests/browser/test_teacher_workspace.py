import os
import sqlite3
import time
from pathlib import Path

import pytest

if os.getenv('EGE_BROWSER_TESTS') != '1':
    pytest.skip('Включите EGE_BROWSER_TESTS=1', allow_module_level=True)

from playwright.sync_api import expect
from conftest import TEACHER_PASSWORD

pytestmark = pytest.mark.browser


def capture(page, name):
    if not (folder := os.getenv('E_CAPTURE')):
        return
    original = page.viewport_size
    for width, height in [(1366, 768), (1920, 1080), (1093, 614), (768, 1024), (390, 844)]:
        page.set_viewport_size(dict(width=width, height=height))
        path = Path(folder) / f'{name}-{width}.png'
        assert not path.exists()
        page.screenshot(path=path)
    page.set_viewport_size(original)


def teacher_page(page, url):
    assert page.request.post(
        url + '/api/login',
        data={
            'login': 'teacher',
            'password': TEACHER_PASSWORD,
        },
    ).ok
    page.set_viewport_size(dict(width=1366, height=768))
    page.reload()
    page.locator('#admin-tab-works').wait_for()


def test_e2_first_work(page, browser_server, browser_data):
    with sqlite3.connect(browser_data / 'data/exam.db') as db:
        task = db.execute('SELECT id FROM tasks WHERE pool=26 LIMIT 1').fetchone()[0]
        now = time.time()
        for i in range(16):
            name = f'ГруппаОбзора{i:02} Ученик'
            uid = db.execute(
                "INSERT INTO users(login,name,password,role,last_name,first_name,created_at,access_code) VALUES(?,?,'','student',?,?,?,?)",
                (f'overview{i}', name, name.split()[0], 'Ученик', now, str(91800 + i)),
            ).lastrowid
            exam = db.execute(
                'INSERT INTO exams(user_id,started,deadline,finished) VALUES(?,?,?,?)',
                (uid, now - 100 - i, now, now - 10),
            ).lastrowid
            db.execute(
                'INSERT INTO answers(exam_id,pool,task_id,text) VALUES(?,26,?,?)',
                (exam, task, '12345' * 40),
            )
    teacher_page(page, browser_server)
    panel = page.locator('#admin-panel-works')
    search = panel.locator('[name=q]').first
    search.fill('ГруппаОбзора')
    search.press('Enter')
    rows = panel.locator('[data-result]')
    expect(rows).to_have_count(16)
    page.evaluate('scrollTo(0,0)')
    capture(page, 'works')
    bounds = rows.first.bounding_box()
    print('first', bounds)
    rows.first.click()
    panel.locator('#results h2, #results h3').first.wait_for()
    answer = panel.locator('#results details').first
    answer.evaluate('(item) => item.open = true')
    reference = answer.get_by_text('Верный результат', exact=True)
    reference.evaluate('(item) => item.scrollIntoView({block:"center"})')
    capture(page, 'review')
    for width in (390, 768):
        page.set_viewport_size(dict(width=width, height=844))
        assert reference.bounding_box()['width'] < width
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.set_viewport_size(dict(width=1366, height=768))
    assert bounds['y'] + bounds['height'] <= 768
    assert bounds['x'] + bounds['width'] <= 1366
    panel.get_by_role('button', name='Свернуть', exact=True).first.click()
    expect(rows.first).to_be_focused()
    search.fill('ГруппаОбзора01')
    search.press('Enter')
    expect(rows).to_have_count(1)
    search.fill('ГруппаОбзораXX')
    search.press('Enter')
    expect(rows).to_have_count(0)


def test_e1_signal_subset(page, browser_server):
    teacher_page(page, browser_server)
    page.route(
        '**/api/admin/connection',
        lambda r: r.fulfill(json={'addresses': ['192.0.2.1'], 'port': 8000}),
    )
    page.get_by_role('button', name='Проверить перед уроком').click()
    dialog = page.get_by_role('dialog', name='Проверить перед уроком')
    dialog.wait_for()
    capture(page, 'lesson')
    lesson = dialog.inner_text()
    page.keyboard.press('Escape')
    page.locator('#exam-sessions-section > summary').click()
    panel = page.locator('#session-monitor')
    panel.wait_for(state='attached')
    data = dict(session=dict(title='Пробник', group_name='11А'), students=[])
    page.route('**/api/admin/exam-sessions/99999/monitor', lambda r: r.fulfill(json=data))

    def refresh(count, lost=0, finished=0, waiting=0):
        data['students'] = [
            dict(
                name=f'Ученик {i + 1}',
                exam_id=i + 1 if i < count + finished else None,
                closed=count <= i < count + finished,
                online=lost <= i < count,
                status='В работе'
                if i < count
                else 'Завершена'
                if i < count + finished
                else 'Ожидание',
                remaining=600,
                answered=4,
                total=27,
            )
            for i in range(count + finished + waiting)
        ]
        page.evaluate('() => {selectedExamSession=99999;return refreshSessionMonitor()}')

    refresh(16)
    panel.evaluate('(el)=>el.scrollIntoView()')
    capture(page, 'online')
    refresh(20, 3, 6, 4)
    panel.evaluate('(el)=>el.scrollIntoView()')
    capture(page, 'mixed')
    for key, count in [
        ('all', 30),
        ('working', 20),
        ('offline', 3),
        ('waiting', 4),
        ('finished', 6),
    ]:
        expect(panel.locator(f'[data-monitor-filter={key}]')).to_contain_text(f'· {count}')
    offline = panel.locator('[data-monitor-filter=offline]')
    offline.click()
    expect(panel.locator('tbody tr')).to_have_count(3)
    refresh(16)
    expect(offline).to_be_focused()
    expect(offline).to_have_attribute('aria-pressed', 'true')
    page.route('**/api/admin/exam-sessions/99999/monitor', lambda r: r.abort())
    page.evaluate('() => refreshSessionMonitor().catch(()=>{})')
    expect(panel).to_have_attribute('data-stale', 'true')
    page.unroute('**/api/admin/exam-sessions/99999/monitor')
    page.route('**/api/admin/exam-sessions/99999/monitor', lambda r: r.fulfill(json=data))
    refresh(16)
    assert panel.get_attribute('data-stale') is None
    assert 'входят' in panel.inner_text()
    assert 'с ученического' in lesson


def test_e3_bank_counts(page, browser_server, browser_data):
    with sqlite3.connect(browser_data / 'data/exam.db') as db:
        db.executemany(
            "INSERT INTO tasks(pool,title,body,kind) VALUES(23,?, 'Условие', 'text')",
            [(f'КонтрольПоиска{i:02}',) for i in range(21)],
        )
        total = db.execute('SELECT COUNT(*) FROM tasks WHERE deleted=0').fetchone()[0]
    teacher_page(page, browser_server)
    page.locator('#admin-tab-variants').click()
    bank = page.locator('#variant-panel-bank')
    controls = bank.locator('#bank-list-controls')
    q = controls.locator('[name=q]')
    q.fill('КонтрольПоиска')
    q.press('Enter')
    expect(bank.locator('.task-entry')).to_have_count(20)
    controls.locator('[data-page-next]').click()
    expect(bank.locator('.task-entry')).to_have_count(1)
    page.evaluate('scrollTo(0,0)')
    capture(page, 'second')
    page.locator('#admin-tab-settings').click()
    page.locator('#admin-tab-variants').click()
    expect(q).to_have_value('КонтрольПоиска')
    expect(controls).to_contain_text('Страница 2')
    summary = controls.inner_text()
    controls.get_by_role('button', name='К заданиям на странице').click(timeout=2500)
    expect(bank.locator('.task-entry > summary')).to_be_focused()
    q.fill('КонтрольПоиска01')
    q.press('Enter')
    expect(controls).to_contain_text('Найдено: 1')
    q.fill('КонтрольПоискаXX')
    q.press('Enter')
    expect(controls).to_contain_text('Найдено: 0')
    capture(page, 'empty')
    assert f'В банке: {total}' in summary
    assert 'Найдено: 21' in summary and 'Показано: 1' in summary
    expect(controls).to_contain_text('Ничего не найдено')
    controls.locator('[data-reset-search]').click()
    expect(controls).to_contain_text(f'Найдено: {total}')


def test_e4_separate_forms(page, browser_server):
    teacher_page(page, browser_server)
    page.locator('#admin-tab-settings').click()
    page.locator('#settings-tab-conduct').click()
    form = page.locator('#settings')
    duration = form.locator('[name=duration]')
    rules = page.locator('#conduct-preferences')
    warnings = rules.locator('[name=warnings]')
    warnings.fill('13, 5')
    duration.fill('75')

    def delayed(route):
        assert route.request.post_data_json['duration'] == 75
        duration.fill('81')
        route.fulfill(json={'ok': True})

    url = '**/api/admin/settings'
    page.route(url, delayed, times=1)
    with page.expect_response(url):
        form.get_by_role('button').click()
    expect(duration).to_have_value('81')
    expect(rules.locator('.settings-unsaved')).to_be_visible()
    form.evaluate('(el)=>el.scrollIntoView({block:"center"})')
    capture(page, 'edited')
    assert 'новые изменения' in form.inner_text()
    page.route(
        url, lambda route: route.fulfill(status=503, json={'detail': 'Сбой записи'}), times=1
    )
    form.get_by_role('button').click()
    expect(form).to_contain_text('Не удалось сохранить')
    expect(duration).to_have_value('81')
    page.route(url, lambda route: route.fulfill(json={'ok': True}), times=1)
    form.get_by_role('button').click()
    expect(form).to_contain_text('Сохранено')
    expect(form.locator('.settings-unsaved')).not_to_be_visible()
    expect(warnings).to_have_value('13, 5')
    expect(rules.locator('.settings-unsaved')).to_be_visible()
    page.locator('#settings-tab-conduct').press('ArrowRight')
    expect(page.locator('#settings-tab-scoring')).to_be_focused()
    expect(page.locator('#settings-tab-conduct')).to_contain_text('1')
