import os

import pytest

if os.getenv('EGE_BROWSER_TESTS') != '1':
    pytest.skip('Включите EGE_BROWSER_TESTS=1', allow_module_level=True)

from playwright.sync_api import expect
from conftest import TEACHER_PASSWORD, login_student, start_training

pytestmark = pytest.mark.browser


def test_theme_switch(page, browser_server):
    root = page.locator('html')
    expect(root).to_have_css('color-scheme', 'dark')
    light = page.get_by_role('button', name='Светлая тема', exact=True)
    dark = page.get_by_role('button', name='Тёмная тема', exact=True)
    expect(light).to_be_visible()
    light.press('Enter')
    expect(root).to_have_css('color-scheme', 'light')
    expect(dark).to_be_focused()
    page.reload()
    expect(root).to_have_css('color-scheme', 'light')
    page.set_viewport_size({'width': 390, 'height': 844})
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert page.request.post(
        browser_server + '/api/login', data={'login': 'teacher', 'password': TEACHER_PASSWORD}
    ).ok
    page.reload()
    page.locator('#admin-tab-settings').click()
    expect(root).to_have_css('color-scheme', 'dark')
    with page.expect_response('**/api/me/theme'):
        light.click()
    page.reload()
    page.locator('#admin-tab-settings').click()
    expect(root).to_have_css('color-scheme', 'light')
    with page.expect_response('**/api/me/theme'):
        dark.click()
    expect(page.locator('#admin-panel-settings')).to_be_visible()
    page.reload()
    expect(root).to_have_css('color-scheme', 'dark')
    page.locator('#logout').click()
    expect(page.locator('#student-login')).to_be_visible()
    expect(root).to_have_css('color-scheme', 'light')


def test_student_theme_on_another_pc(page, student_account, browser_engine, browser_server):
    login_student(page, student_account)
    with page.expect_response('**/api/me/theme'):
        page.locator('#theme-toggle').click()
    with browser_engine.new_context() as other:
        second = other.new_page()
        second.goto(browser_server)
        login_student(second, student_account)
        expect(second.locator('html')).to_have_css('color-scheme', 'light')
        second.locator('#logout').click()
        expect(second.locator('#student-login')).to_be_visible()
        expect(second.locator('html')).to_have_css('color-scheme', 'dark')


@pytest.mark.usefixtures('python_for_new_work')
def test_theme_keeps_student_answer(page, student_account):
    login_student(page, student_account)
    start_training(page)
    answer = page.locator('#answer')
    answer.fill('73')
    page.get_by_role('button', name='Светлая тема', exact=True).click()
    expect(answer).to_have_value('73')
    page.locator('#open-python').click()
    expect(page.locator('#python-code')).to_have_css('color-scheme', 'light')


def test_theme_rejected(page, student_account):
    login_student(page, student_account)
    page.route('**/api/me/theme', lambda route: route.fulfill(status=503, json={'detail': 'Сбой'}))
    button = page.locator('#theme-toggle')
    button.press('Enter')
    expect(page.locator('#theme-status')).to_contain_text('Не удалось подтвердить сохранение темы')
    expect(page.locator('html')).to_have_css('color-scheme', 'dark')
    expect(button).to_be_focused()
    page.unroute('**/api/me/theme')
    with page.expect_response('**/api/me/theme'):
        button.press('Enter')
    expect(page.locator('#theme-status')).to_be_empty()
    expect(page.locator('html')).to_have_css('color-scheme', 'light')


def test_theme_without_storage(page):
    page.add_init_script("""Object.defineProperty(window, 'localStorage', {
        get() { throw new DOMException('Storage blocked', 'SecurityError') }
    })""")
    page.reload()
    page.get_by_role('button', name='Светлая тема', exact=True).click()
    expect(page.locator('html')).to_have_css('color-scheme', 'light')
    page.get_by_role('button', name='Тёмная тема', exact=True).click()
    expect(page.locator('html')).to_have_css('color-scheme', 'dark')


@pytest.mark.usefixtures('python_for_new_work')
def test_theme_during_timed_exam(page, student_account, browser_server):
    page.set_viewport_size(dict(width=1366, height=768))
    login_student(page, student_account)
    page.locator('#start-new-exam').click()
    page.locator('#answer').fill('73')
    expect(page.locator('#saved')).to_have_text('Сохранено')
    page.locator('#open-python').click()
    code = page.locator('#python-code')
    program = '\n'.join(f'print({i})' for i in range(45))
    code.fill(program)
    page.locator('#dock-python').press('Enter')
    expect(page.locator('#saved')).to_have_text('Сохранено')
    code.evaluate('e=>{e.setSelectionRange(70,80);e.scrollTop=50}')
    state = 'e=>[e.value,e.selectionStart,e.selectionEnd,e.scrollTop]'
    initial = code.evaluate(state)

    def snapshot():
        exam = page.request.get(browser_server + '/api/exam').json()
        return (exam['exam']['id'], exam['exam']['deadline'], exam['answers'][0])

    before = snapshot()
    requests = []
    page.on('request', lambda r: requests.append((r.method, r.url.removeprefix(browser_server))))
    for theme in ['light', 'dark']:
        with page.expect_response('**/api/me/theme'):
            page.locator('#theme-toggle').click()
        expect(code).to_have_css('color-scheme', theme)
        expect(page.locator('#run-python')).to_be_in_viewport()
        expect(page.locator('#answer')).to_have_value('73')
        assert code.evaluate(state) == initial
    assert snapshot() == before
    assert [r for r in requests if 'heartbeat' not in r[1]] == [('PUT', '/api/me/theme')] * 2
