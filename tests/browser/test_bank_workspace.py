import os
from pathlib import Path

import pytest

if os.getenv('EGE_BROWSER_TESTS') != '1':
    pytest.skip('Включите EGE_BROWSER_TESTS=1', allow_module_level=True)

from playwright.sync_api import expect
from conftest import TEACHER_PASSWORD

pytestmark = pytest.mark.browser
HEADERS = {'X-Requested-With': 'EGE'}


def open_variants(page, server, theme, request):
    assert page.request.post(
        server + '/api/login', data={'login': 'teacher', 'password': TEACHER_PASSWORD}
    ).ok
    profile = page.request.get(server + '/api/me').json()
    uid = profile['id']
    request.addfinalizer(
        lambda: page.request.put(
            server + '/api/me/theme',
            data={'user_id': uid, 'theme': profile['theme']},
            headers=HEADERS,
        )
    )
    assert page.request.put(
        server + '/api/me/theme', data={'user_id': uid, 'theme': theme}, headers=HEADERS
    ).ok
    page.set_viewport_size({'width': 1366, 'height': 768})
    page.reload()
    page.locator('#admin-tab-variants').click()
    expect(page.locator('html')).to_have_css('color-scheme', theme)


def capture(page, task, step, anchor):
    stage = os.getenv('F_CAPTURE')
    if not stage:
        return
    theme = page.locator('html').get_attribute('data-theme')
    for w, h in [(1920, 1080), (1093, 614), (768, 1024), (390, 844), (1366, 768)]:
        page.set_viewport_size(dict(width=w, height=h))
        anchor.evaluate("e=>e.scrollIntoView({block:'start'})")
        dest = (
            Path('docs/design-review/screenshots/comparison')
            / task
            / theme
            / f'{w}x{h}'
            / f'{step}-{stage}.png'
        )
        assert not dest.exists()
        page.screenshot(path=dest, animations='disabled')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_shared_reference_confirmation(
    page, browser_server, browser_data, student_account, theme, request
):
    import sqlite3
    import time

    open_variants(page, browser_server, theme, request)
    title = 'Проверка эталона ' + theme
    url = browser_server + '/api/admin/tasks'
    tid = page.request.post(
        url,
        headers=HEADERS,
        data=dict(pool=2, title=title, body='Введите число', kind='number', expected='12'),
    ).json()['id']
    with sqlite3.connect(browser_data / 'data/exam.db') as db:
        uid = db.execute(
            'SELECT id FROM users WHERE last_name=?', (student_account['last_name'],)
        ).fetchone()[0]
        now = time.time()
        eid = db.execute(
            'INSERT INTO exams(user_id,started,deadline,finished) VALUES(?,?,?,?)',
            (uid, now - 60, now, now - 1),
        ).lastrowid
        db.execute(
            "INSERT INTO answers(exam_id,pool,task_id,text,score) VALUES(?,2,?,'13',0)", (eid, tid)
        )

    def cleanup():
        with sqlite3.connect(browser_data / 'data/exam.db') as db:
            db.execute('DELETE FROM answers WHERE exam_id=?', (eid,))
            db.execute('DELETE FROM exams WHERE id=?', (eid,))
        page.request.delete(f'{url}/{tid}', headers=HEADERS)

    request.addfinalizer(cleanup)
    q = page.locator('#bank-list-controls [name=q]')
    q.fill('#' + str(tid))
    q.press('Enter')
    entry = page.locator('#variant-panel-bank .task-entry').filter(has_text=title)
    expect(entry).to_have_count(1)
    page.locator('[data-bank-pool="2"] > summary').click()
    entry.locator(':scope > summary').click()
    entry.locator('[data-bank-edit]').click()
    form = entry.locator('form')
    form.locator('[name=expected]').fill('13')
    save = form.get_by_role('button', name='Сохранить изменения')
    seen = []

    def cancel(dialog):
        seen.append(dialog.message)
        dialog.dismiss()

    page.once('dialog', cancel)
    save.click()
    expect(save).to_be_enabled()
    assert 'Ручных оценок будет заменено: 1' in seen[0]
    results = browser_server + f'/api/admin/results/{eid}'
    assert page.request.get(results).json()['answers'][0]['expected'] == '12'
    page.once('dialog', lambda dialog: dialog.accept())
    save.click()
    expect(page.locator('#message')).to_contain_text('Обновлено работ: 1')
    a = page.request.get(results).json()['answers'][0]
    assert a['task_id'] == tid and a['awarded_score'] == 1 and a['score_source'] == 'auto'


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_f1_reference(page, browser_server, theme, request):
    open_variants(page, browser_server, theme, request)
    url = browser_server + '/api/admin/tasks'
    title = 'Матрица переходов ' + theme
    body = r'Вычислите \(x^2\) для каждого значения.<table><tr><td>2</td><td>3</td></tr><tr><td>4</td><td>5</td></tr></table>'
    tid = page.request.post(
        url,
        headers=HEADERS,
        data=dict(
            pool=2,
            title=title,
            body=body,
            kind='number',
            expected='4 9 16 25',
            answer_rows=2,
            answer_cols=2,
        ),
    ).json()['id']
    request.addfinalizer(lambda: page.request.delete(f'{url}/{tid}', headers=HEADERS))
    assert page.request.post(
        browser_server + f'/api/upload?task_id={tid}',
        headers=HEADERS,
        multipart={'file': dict(name='matrix.txt', mimeType='text/plain', buffer=b'2 3\n4 5')},
    ).ok
    q = page.locator('#bank-list-controls [name=q]')
    q.fill('#' + str(tid))
    q.press('Enter')
    entry = page.locator('#variant-panel-bank .task-entry').filter(has_text=title)
    expect(entry).to_have_count(1)
    page.locator('[data-bank-pool="2"] > summary').click()
    entry.locator(':scope > summary').click()
    expect(entry.locator('.card > .body .katex')).to_have_count(1)
    expect(entry.locator('.reference td')).to_have_text(['4', '9', '16', '25'])
    expect(entry.get_by_text('Скачать: matrix.txt')).to_be_visible()
    capture(page, 'F1', 'bank', entry)
    expect(entry).to_contain_text('Тип ответа: Число · Таблица 2 × 2', timeout=1500)
    assert entry.locator('.reference').bounding_box()['width'] < 320
    entry.locator('[data-bank-edit]').click()
    form = entry.locator('form')
    expect(form.locator('[name=body]')).to_have_value(body)
    form.locator('[data-reference-grid] input').nth(1).fill('10')
    with page.expect_response('**/api/me/theme'):
        page.locator('#theme-toggle').click()
    expect(form.locator('[data-reference-grid] input').nth(1)).to_have_value('10')
    expect(form.locator('[name=body]')).to_have_value(body)
    form.get_by_role('button', name='Сохранить изменения').click()
    expect(page.locator('#message')).to_contain_text('Изменения задания сохранены')
    saved = next(
        t for t in page.request.get(browser_server + '/api/admin').json()['tasks'] if t['id'] == tid
    )
    assert saved['body'] == body and saved['expected'].split() == ['4', '10', '16', '25']


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_f1_legacy_reference(page, browser_server, theme, request):
    open_variants(page, browser_server, theme, request)
    samples = page.evaluate("""() => [
        {kind:'code',expected:''},
        {kind:'text',expected:'<img>\\n8 9',answer_rows:2,answer_cols:2},
        {kind:'text',expected:'1'.repeat(500)+' 2',answer_rows:1,answer_cols:2}
    ].map(task=>{
        const node=document.createElement('div');
        node.innerHTML=referenceSummary(task);
        document.querySelector('#root').append(node);
        const scroll=node.querySelector('.scroll');
        const result=[node.innerText,!!node.querySelector('img'),scroll.scrollWidth>scroll.clientWidth,
                      document.documentElement.scrollWidth<=innerWidth+1];
        node.remove();
        return result;
    })""")
    assert 'Код Python' in samples[0][0] and 'не задан' in samples[0][0]
    assert '<img>\n8 9' in samples[1][0] and not samples[1][1]
    assert samples[2][2:] == [True, True]


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_f2_completeness(page, browser_server, theme, request):
    open_variants(page, browser_server, theme, request)
    page.locator('#variant-tab-fixed').click()
    page.get_by_text('Создать фиксированный вариант из банка', exact=True).click()
    form = page.locator('#create-fixed-variant')
    form.locator('[name=title]').fill('Пробный экзамен')
    group = form.locator('[name=linked_group]')
    group.select_option(index=1)
    for n in range(1, 28):
        if n in (19, 20, 21, 26):
            continue
        choice = form.locator(f'[name=task_{n}]')
        choice.focus()
        choice.select_option(index=1, timeout=3500)
    ids = "f=>Array.from({length:27},(_,i)=>f.elements['task_'+(i+1)].value)"
    selected = form.evaluate(ids)
    assert selected.count('') == 1 and not selected[25]
    print('distance', form.locator('[name=task_26]').bounding_box()['y'] - form.bounding_box()['y'])
    capture(page, 'F2', 'missing', form)
    summary = form.locator('.variant-progress')
    expect(summary).to_contain_text('26 из 27', timeout=1500)
    expect(summary).to_contain_text('Не выбрано: 26')
    expect(summary).to_contain_text('19–21 выбрана')
    with page.expect_response('**/api/me/theme'):
        page.locator('#theme-toggle').click()
    assert form.evaluate(ids) == selected
    with page.expect_response('**/api/me/theme'):
        page.locator('#theme-toggle').click()
    missing = form.locator('[name=task_26]')
    with page.expect_response('**/api/admin/lists/tasks?*'):
        summary.get_by_role('button').press('Enter')
    expect(missing).to_be_focused()
    missing.select_option(index=1)
    expect(summary).to_contain_text('27 из 27')
    chosen = form.evaluate(ids)
    search = form.locator('.task-picker input[type=search]').first
    search.fill('ФильтрБезРезультата')
    search.press('Enter')
    expect(form.locator('.task-picker').first).to_contain_text('вне фильтра')
    assert form.evaluate(ids) == chosen
    group.select_option('')
    expect(summary).to_contain_text('24 из 27')
    expect(summary).to_contain_text('19–21 не выбрана')
    summary.get_by_role('button').click()
    expect(group).to_be_focused()
    group.select_option(index=1)
    assert form.evaluate(ids) == chosen
    expect(summary).to_contain_text('27 из 27')
    expect(summary.get_by_role('button')).to_be_hidden()


def test_f2_choice_during_search(page, browser_server, request):
    open_variants(page, browser_server, 'dark', request)
    page.locator('#variant-tab-fixed').click()
    page.get_by_text('Создать фиксированный вариант из банка', exact=True).click()
    form = page.locator('#create-fixed-variant')
    choice = form.locator('[name=task_1]')
    choice.focus()
    choice.select_option(index=1)
    pending = []
    page.route('**/api/admin/lists/tasks?*', lambda route: pending.append(route))
    search = form.locator('.task-picker input[type=search]').first
    search.fill('ФильтрБезРезультата')
    with page.expect_request('**/api/admin/lists/tasks?*'):
        search.press('Enter')
    choice.select_option('')
    assert len(pending) == 1
    pending[0].continue_()
    expect(form.locator('.task-picker').first.locator('span')).to_contain_text('· 0')
    expect(choice).to_have_value('', timeout=1200)
    expect(form.locator('.variant-progress')).to_contain_text('0 из 27')
