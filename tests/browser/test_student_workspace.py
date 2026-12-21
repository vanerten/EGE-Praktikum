import os
from pathlib import Path

import pytest

if os.getenv('EGE_BROWSER_TESTS') != '1':
    pytest.skip('Включите EGE_BROWSER_TESTS=1', allow_module_level=True)

from playwright.sync_api import expect
from conftest import login_student, start_training

pytestmark = pytest.mark.browser


def capture(page, name):
    if not (folder := os.getenv('C_CAPTURE')):
        return
    original = page.viewport_size
    for width, height in [(1366, 768), (1920, 1080), (768, 1024), (390, 844)]:
        page.set_viewport_size(dict(width=width, height=height))
        path = Path(folder) / f'{name}-{width}.png'
        assert not path.exists()
        page.screenshot(path=path)
    page.set_viewport_size(original)


def test_c1_conflict(page, student_account, browser_server):
    login_student(page, student_account)
    start_training(page)
    eid = page.evaluate('examData.exam.id')
    assert page.request.put(
        f'{browser_server}/api/answers/13',
        headers={'X-Requested-With': 'EGE'},
        data=dict(exam_id=eid, text='42'),
    ).ok
    page.locator('#answer').fill('73')
    expect(page.locator('#message')).to_contain_text('другом окне')
    page.reload()
    page.get_by_role('button', name='Продолжить', exact=True).click()
    warning = page.locator('#local-draft-actions')
    warning.scroll_into_view_if_needed()
    capture(page, 'conflict')
    expect(warning).to_contain_text('73')
    expect(warning).to_contain_text('42')
    task = page.locator('[data-pool="13"]')
    expect(task).to_have_attribute('data-mark', '↥')
    page.once('dialog', lambda d: d.accept())
    page.locator('#apply-local-draft').click()
    expect(page.locator('#saved')).to_have_text('Сохранено')
    expect(task).to_have_attribute('data-mark', '●')
    assert (
        page.request.get(f'{browser_server}/api/exam?exam_id={eid}').json()['answers'][0]['text']
        == '73'
    )


def test_c1_export(page, student_account):
    login_student(page, student_account)
    start_training(page, (13, 14))
    button = page.locator('#download-drafts')
    button.click()
    capture(page, 'empty')
    expect(button).to_contain_text('0')
    page.route('**/api/answers/*', lambda r: r.abort())
    page.locator('#answer').fill('73')
    expect(button).to_contain_text('1')
    page.locator('[data-pool="14"]').click()
    page.locator('#answer').fill('74')
    expect(button).to_contain_text('2')
    with page.expect_download() as download:
        button.click()
    import json

    drafts = json.loads(download.value.path().read_text(encoding='utf8'))
    assert [row['draft']['text'] for row in drafts] == ['73', '74']


def test_c1_retry_finish(page, student_account):
    login_student(page, student_account)
    start_training(page)
    page.route('**/api/finish?*', lambda r: r.abort())
    page.locator('#finish').click()
    page.locator('#confirm-finish').click()
    page.wait_for_function(
        "!document.querySelector('#finish-review') || document.querySelector('#finish-review-status').textContent.includes('Не удалось')"
    )
    capture(page, 'retry')
    expect(page.locator('#confirm-finish')).to_contain_text('Повторить сдачу')
    page.unroute('**/api/finish?*')
    page.locator('#confirm-finish').click()
    expect(page.locator('#answer')).to_be_disabled()


def test_c1_live_choice(page, student_account, browser_server):
    login_student(page, student_account)
    start_training(page)
    eid = page.evaluate('examData.exam.id')
    assert page.request.put(
        f'{browser_server}/api/answers/13',
        headers={'X-Requested-With': 'EGE'},
        data=dict(exam_id=eid, text='42'),
    ).ok
    page.locator('#answer').fill('73')
    expect(page.locator('#draft-comparison')).to_contain_text('42')
    expect(page.locator('#answer')).not_to_be_editable()
    page.once('dialog', lambda d: d.accept())
    page.locator('#discard-local-draft').click()
    expect(page.locator('#answer')).to_be_editable()
    expect(page.locator('#answer')).to_have_value('42')
    expect(page.locator('#download-drafts')).to_contain_text('0')
    page.locator('#finish').click()
    page.locator('#confirm-finish').click()
    expect(page.locator('#answer')).to_be_disabled()


@pytest.mark.usefixtures('python_for_new_work')
def test_c2_navigation(page, student_account):
    page.set_viewport_size(dict(width=1366, height=768))
    login_student(page, student_account)
    page.get_by_role('button', name='Начать случайный вариант', exact=True).click()
    page.locator('#answer').wait_for()
    page.evaluate("""() => {
        for(const a of examData.answers.filter(a=>[1,27].includes(a.pool)))
            a.body='Начало условия. '+a.body+'\\n'+'Продолжение условия. '.repeat(450);
        renderExam()
    }""")
    title = page.locator('#exam-task-title')
    page.locator('#flag-task').click()
    page.locator('#answer').fill('73')
    page.evaluate('scrollTo(0, document.body.scrollHeight)')
    page.locator('[data-pool="27"]').click()
    expect(title).to_contain_text('№ 27.')
    capture(page, 'task27')
    expect(title).to_be_focused()
    expect(title).to_be_in_viewport()
    page.locator('[data-pool="2"]').click()
    expect(title).to_contain_text('№ 2.')
    page.locator('#open-python').click()
    page.locator('#dock-python').click()
    page.locator('#toggle-exam-pools').click()
    page.locator('[data-pool="1"]').click()
    expect(title).to_contain_text('№ 1.')
    expect(page.locator('#answer')).to_have_value('73')
    expect(page.locator('#flag-task')).to_have_attribute('aria-pressed', 'true')
    expect(page.locator('#python-window')).to_be_visible()
    page.locator('#finish').click()
    page.locator('[data-review-task="27"]').first.click()
    expect(title).to_contain_text('№ 27.')
    expect(title).to_be_focused()
    assert title.bounding_box()['y'] >= page.locator('.exam-navigation').bounding_box()['height']
    page.evaluate('scrollBy(0, 200)')
    before = page.evaluate('scrollY')
    page.evaluate('toolsStatus(); updateTaskColors()')
    assert page.evaluate('scrollY') == before


def test_c3_keys(page, student_account):
    page.set_viewport_size(dict(width=1366, height=768))
    login_student(page, student_account)
    page.get_by_role('button', name='Начать случайный вариант', exact=True).click()
    first = page.locator('[data-pool="1"]')
    first.focus()
    page.keyboard.press('ArrowRight')
    expect(page.locator('[data-pool="2"]')).to_be_focused()
    capture(page, 'keys')
    expect(page.locator('[data-pool][tabindex="0"]')).to_have_count(1)
    # The compact layout collapses the grid when taking the 390px screenshot.
    page.locator('[data-pool][tabindex="0"]').focus()
    expect(first).to_have_attribute('aria-current', 'true')
    page.keyboard.press('ArrowLeft')
    for index in range(1, 28):
        expect(page.locator(f'[data-pool="{index}"]')).to_be_focused()
        if index < 27:
            page.keyboard.press('ArrowRight')
    page.keyboard.press('Home')
    page.keyboard.press('ArrowDown')
    expect(first).not_to_be_focused()
    page.keyboard.press('ArrowUp')
    page.keyboard.press('Space')
    expect(page.locator('#exam-task-title')).to_be_focused()
    page.keyboard.press('Tab')
    page.keyboard.press('Enter')
    expect(page.locator('#answer')).to_be_focused()
    page.locator('#answer').fill('73')
    expect(first).to_have_attribute('data-mark', '…')
    expect(first).to_have_attribute('data-mark', '●')
    page.locator('#flag-task').click()
    expect(first).to_have_accessible_name('Задание 1, ответ сохранён, вернуться позже')
    page.route('**/api/answers/*', lambda r: r.abort())
    page.locator('#answer').fill('81')
    expect(page.locator('#saved')).to_contain_text('Ошибка')
    expect(first).to_have_attribute('data-mark', '↥')
    page.evaluate('examData.answers[0].check_result="correct"; updateTaskColors()')
    assert 'верно' not in first.get_attribute('aria-label')


def test_c3_results(page, student_account):
    login_student(page, student_account)
    page.get_by_role('button', name='Начать случайный вариант', exact=True).click()
    page.locator('#answer').wait_for()
    page.evaluate("""() => {
        Object.assign(examData.exam,{closed:true,review_available:true,review_show_errors:true});
        ['correct','incorrect','empty','no_reference'].forEach((check_result,i)=>{
            Object.assign(examData.answers[i],{check_result,text:i===2?'':'7'})
        });
        renderExam()
    }""")
    capture(page, 'results')
    for i, status in enumerate(['верно', 'неверно', 'нет ответа', 'ожидает проверки'], 1):
        expect(page.locator(f'[data-pool="{i}"]')).to_have_accessible_name(f'Задание {i}, {status}')
    page.evaluate('examData.exam.review_show_errors=false;updateTaskColors()')
    assert 'верно' not in page.locator('[data-pool="1"]').get_attribute('aria-label')


def test_c4_content(page, student_account):
    login_student(page, student_account)
    start_training(page)
    # Примеры L1 из baseline_lab.py плюс длинные последовательности.
    rows = [
        ['', 'A', 'B', 'C', 'D'],
        ['A', '', 12, 5, 24],
        ['B', 12, '', 3, 4],
        ['C', 5, 3, '', 15],
        ['D', 24, 4, 15, ''],
    ]
    matrix = (
        '<table>'
        + ''.join('<tr>' + ''.join(f'<td>{x}</td>' for x in row) + '</tr>' for row in rows)
        + '</table>'
    )
    source = (
        r'Определите число наборов.\[F=((x\land\neg y)\lor(z\rightarrow x))\land((w\rightarrow y)\lor(z\land\neg w))\]'
        + '<table><tr>'
        + ''.join(f'<td>{i:04b}</td>' for i in range(1, 11))
        + '</tr></table>Матрица дорог'
        + matrix
        + r'\(L=\sum_{i=1}^{n}d_i\)'
        + '\n'
        + '010001' * 24
        + '\n'
        + '1234567890' * 10
    )
    page.evaluate('body=>{examData.answers[0].body=body;renderExam()}', source)
    page.set_viewport_size(dict(width=390, height=844))
    body = page.locator('.exam-layout .body').first
    body.evaluate('e=>e.scrollIntoView()')
    capture(page, 'content')
    body.evaluate('e=>e.scrollIntoView()')
    assert (
        body.locator('td').first.evaluate("""e=>{
        const r=document.createRange(); r.selectNodeContents(e);
        return r.getClientRects().length
    }""")
        == 1
    )
    expect(body.locator('td').first).to_have_text('0001')
    expect(body.locator('tr')).to_have_count(6)
    assert page.evaluate('examData.answers[0].body') == source
    for width in (390, 768, 1366, 1920):
        page.set_viewport_size(dict(width=width, height=844))
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.set_viewport_size(dict(width=390, height=844))
    for selector in ('.katex-display', '.condition-table'):
        region = body.locator(selector).first
        assert region.evaluate('e=>e.scrollWidth>e.clientWidth')
        region.focus()
        expect(region).to_be_focused()
        for _ in range(15):
            page.keyboard.press('ArrowRight')
        page.wait_for_function(
            'e=>e.scrollLeft+e.clientWidth>=e.scrollWidth-1', arg=region.element_handle()
        )
    expect(body.locator('.katex-error')).to_have_count(0)


@pytest.mark.parametrize('school_class', ['10Д', ''])
def test_c5_registration(page, school_class):
    form = page.locator('#student-register')
    form.get_by_label('Фамилия').fill('Учебная')
    form.get_by_label('Имя').fill('Анна')
    if school_class:
        form.get_by_label('Номер класса').fill('10')
        form.get_by_label('Буква класса').select_option('Д')
    page.evaluate("Object.defineProperty(navigator,'clipboard',{value:undefined})")
    form.get_by_role('button', name='Зарегистрироваться').click()
    page.locator('#copy-registration-code').click()
    expect(page.locator('#registration-copy-status')).to_contain_text('Ctrl+C')
    page.locator('#registration-result').scroll_into_view_if_needed()
    capture(page, 'class' if school_class else 'no-class')
    expect(page.locator('#registration-result')).to_contain_text(school_class or 'Класс не указан')


def test_c5_sessions(page, student_account, browser_data, browser_server):
    import sqlite3
    import time

    now = int(time.time())
    with sqlite3.connect(browser_data / 'data' / 'exam.db') as db:
        uid = db.execute(
            'SELECT id FROM users WHERE access_code=?', (student_account['access_code'],)
        ).fetchone()[0]
        for title, offset in [('Позже', 3600), ('Сейчас', -300), ('Ранее', -7200)]:
            sid = db.execute(
                "INSERT INTO exam_sessions(title,group_name,duration,starts_at,ends_at,status,created) VALUES(?,'',30,?,?,'running',?)",
                (title, now + offset, now + offset + 1800, now),
            ).lastrowid
            db.execute(
                'INSERT INTO exam_session_members(session_id,user_id) VALUES(?,?)', (sid, uid)
            )
    page.evaluate('Date.now=()=>0')
    login_student(page, student_account)
    page.locator('[data-start-session]').scroll_into_view_if_needed()
    capture(page, 'sessions')
    early = page.locator('.card').filter(has=page.get_by_role('heading', name='Позже', exact=True))
    late = page.locator('.card').filter(has=page.get_by_role('heading', name='Ранее', exact=True))
    expect(early).to_contain_text('ещё не началась')
    expect(late).to_contain_text('Время доступа истекло')
    expect(page.locator('[data-start-session]')).to_have_count(1)
    sessions = page.request.get(browser_server + '/api/my-exams').json()['sessions']
    assert [s.get('unavailable_reason') for s in sessions] == ['early', None, 'expired']


def test_c5_context(page, student_account):
    login_student(page, student_account)
    start_training(page)
    capture(page, 'training')
    expect(page.locator('#time')).to_have_text('Без таймера')
    expect(page.locator('.exam-layout')).to_contain_text('Пояснение недоступно')
    expect(page.locator('.task-explanation')).to_have_count(0)
