"""Изолированный сервер и браузер: никакого доступа к рабочей базе."""

import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
TEACHER_PASSWORD = 'BrowserTestOnly123!'


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    setattr(item, 'rep_' + report.when, report)


@pytest.fixture(scope='session')
def browser_data(tmp_path_factory):
    return tmp_path_factory.mktemp('ege-browser-server')


class BrowserServerURL(str):
    def __new__(cls, value, start, stop):
        instance = super().__new__(cls, value)
        instance.start = start
        instance.stop = stop
        return instance


@pytest.fixture(scope='session')
def browser_server(browser_data):
    data = browser_data
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    environment = os.environ | {
        'EGE_DATA': str(data / 'data'),
        'EGE_PORT': str(port),
        'EGE_ADMIN_PASSWORD': TEACHER_PASSWORD,
        'PYTHONUTF8': '1',
    }
    with (data / 'server.log').open('wb') as output:
        server = None

        def stop():
            if server is not None and server.poll() is None:
                server.terminate()
                server.wait(timeout=15)

        def start():
            nonlocal server
            if server is not None and server.poll() is None:
                return
            server = subprocess.Popen(
                [sys.executable, str(ROOT / 'tests' / 'browser' / 'server.py')],
                cwd=ROOT,
                env=environment,
                stdout=output,
                stderr=output,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0,
            )
            for _ in range(100):
                if server.poll() is not None:
                    raise RuntimeError((data / 'server.log').read_text(encoding='utf-8'))
                try:
                    if httpx.get(url, timeout=0.5, trust_env=False).status_code == 200:
                        return
                except httpx.TransportError:
                    pass
                time.sleep(0.1)
            raise RuntimeError('Тестовый сервер не запустился')

        url = BrowserServerURL(f'http://127.0.0.1:{port}', start, stop)
        try:
            start()
            yield url
        finally:
            stop()


@pytest.fixture(scope='session')
def browser_engine():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as engine:
        channel = os.environ.get('EGE_BROWSER_CHANNEL')
        if not channel and sys.platform == 'win32':
            channel = (
                'chrome'
                if Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe').exists()
                else 'msedge'
            )
        browser = engine.chromium.launch(headless=True, **({'channel': channel} if channel else {}))
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture
def browser_context(browser_engine, browser_server, request):
    context = browser_engine.new_context(locale='ru-RU', viewport={'width': 1440, 'height': 1000})
    context.set_default_timeout(15000)
    context.tracing.start(screenshots=True, snapshots=True, sources=True)
    external = []

    def local_only(route):
        if route.request.url.startswith(browser_server + '/'):
            route.continue_()
        else:
            external.append(route.request.url)
            route.abort()

    context.route('**/*', local_only)
    artifacts = ROOT / '.pytest_cache' / 'browser'
    artifacts.mkdir(parents=True, exist_ok=True)
    try:
        yield context
    finally:
        if getattr(request.node, 'rep_call', None) and request.node.rep_call.failed:
            for index, page in enumerate(context.pages):
                page.screenshot(
                    path=str(artifacts / f'{request.node.name}-{index}.png'), full_page=True
                )
        context.tracing.stop(path=str(artifacts / f'{request.node.name}.zip'))
        context.close()
    assert not external, f'Обнаружены внешние запросы: {external}'


@pytest.fixture
def page(browser_context, browser_server):
    page = browser_context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(browser_server)
    yield page
    assert not errors, f'Ошибки JavaScript: {errors}'


@pytest.fixture
def student_account(browser_context, browser_server, request):
    last_name = 'Браузер_' + request.node.name
    response = browser_context.request.post(
        browser_server + '/api/register',
        data={'first_name': 'Ученик', 'last_name': last_name},
    )
    assert response.ok, response.text()
    return response.json()


@pytest.fixture
def python_for_new_work(browser_server):
    # Другие сценарии меняют правила новых работ на общем тестовом сервере.
    with httpx.Client(base_url=browser_server, trust_env=False) as teacher:
        teacher.post(
            '/api/login', json={'login': 'teacher', 'password': TEACHER_PASSWORD}
        ).raise_for_status()
        conduct = (
            teacher.get('/api/admin/preferences').raise_for_status().json()['config']['conduct']
        )
        if conduct['python']:
            yield
            return

        def apply(rules):
            teacher.put(
                '/api/admin/preferences/conduct', json=rules, headers={'X-Requested-With': 'EGE'}
            ).raise_for_status()

        apply(conduct | {'python': True})
        try:
            yield
        finally:
            apply(conduct)


def login_student(page, account):
    form = page.locator('#student-login')
    form.locator('[name=last_name]').fill(account['last_name'])
    form.locator('[name=access_code]').fill(account['access_code'])
    form.get_by_role('button', name='Войти', exact=True).click()
    page.locator('.student-account').wait_for()


def start_training(page, pools=(13,)):
    page.get_by_text('Самостоятельная тренировка без таймера', exact=True).click()
    for pool in pools:
        page.locator(f'#start-training input[value="{pool}"]').check()
    page.get_by_role('button', name='Начать тренировку', exact=True).click()
    page.locator('#answer').wait_for()
