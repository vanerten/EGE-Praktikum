import os
from pathlib import Path

import pytest

if os.getenv('EGE_BROWSER_TESTS') != '1':
    pytest.skip('Включите EGE_BROWSER_TESTS=1', allow_module_level=True)

from playwright.sync_api import expect
from conftest import login_student, start_training

pytestmark = [pytest.mark.browser, pytest.mark.usefixtures('python_for_new_work')]


def capture(page, name):
    folder = os.getenv('B2_CAPTURE')
    if not folder:
        return
    for w, h in [(1920, 1080), (1366, 768), (1093, 614), (768, 1024), (390, 844)]:
        page.set_viewport_size(dict(width=w, height=h))
        path = Path(folder) / f'{name}-{w}.png'
        assert not path.exists()
        page.screenshot(path=path)
    page.set_viewport_size(dict(width=1366, height=768))


def test_python_diagnostics(page, student_account):
    page.set_viewport_size(dict(width=1366, height=768))
    login_student(page, student_account)
    start_training(page)
    page.locator('#open-python').click()
    page.locator('#dock-python').click()
    editor = page.locator('#python-code')
    state = page.locator('#runner-state')
    jump = page.locator('#jump-python-error')
    output = page.locator('#program-output')
    run = page.locator('#run-python')
    failures = []
    cases = [
        (
            'ZeroDivisionError',
            '\n'.join('print(1/0)' if i == 40 else '# test' for i in range(1, 46)),
            40,
        ),
        ('SyntaxError', 'if True\n    pass', 1),
        ('IndentationError', 'if True:\npass', 2),
        ('NameError', 'print(missing)', 1),
        ('TypeError', '1+"a"', 1),
        ('ValueError', 'int("a")', 1),
        ('KeyError', '{}["x"]', 1),
        ('IndexError', 'def f():\n    return [][3]\nf()', 2),
        ('JSONDecodeError', 'import json\njson.loads("!")', 2),
        ('RecursionError', 'def f():\n    f()\nf()', 2),
    ]
    for kind, code, line in cases:
        editor.fill(code)
        editor.press('Control+Enter')
        expect(output).to_contain_text(kind, timeout=70000)
        expect(run).to_be_enabled()
        if kind == 'JSONDecodeError':
            expect(state).to_contain_text('В модуле')
        if kind == 'ZeroDivisionError':
            expect(state).to_contain_text('division by zero')
            original = output.text_content()
            page.locator('#expand-python-output').click()
            assert output.text_content() == original and 'Traceback' in original
            page.locator('#expand-python-output').click()
        if kind in ('ZeroDivisionError', 'SyntaxError', 'JSONDecodeError'):
            capture(page, kind)
        if os.getenv('B2_CAPTURE'):
            print(kind, output.inner_text()[-700:])
        if kind not in state.inner_text():
            failures.append(kind)
        expect(jump).to_have_text(f'К строке {line}')
        jump.click()
        expect(editor).to_have_value(code)
        assert editor.evaluate('e=>e.value.slice(0,e.selectionStart).split("\\n").length') == line
        editor.press('Escape')
        editor.press('Tab')
        expect(editor).not_to_be_focused()
        editor.fill('# edit')
        expect(jump).to_be_hidden()
        assert kind not in state.inner_text()
    editor.fill('import sys\nprint(73)\nprint("note",file=sys.stderr)')
    run.click()
    expect(state).to_have_text('Выполнено', timeout=70000)
    expect(output).to_contain_text('73')
    expect(output).to_contain_text('note')
    expect(jump).to_be_hidden()
    capture(page, 'success')
    assert not failures, failures


def test_python_success_fits_narrow_dock(page, student_account):
    page.set_viewport_size(dict(width=768, height=1024))
    login_student(page, student_account)
    start_training(page)
    page.locator('#open-python').click()
    page.locator('#dock-python').click()
    page.locator('#python-code').fill('print(73)')
    page.locator('#run-python').click()
    state = page.locator('#runner-state')
    expect(state).to_have_text('Выполнено', timeout=70000)
    if folder := os.getenv('B2_CAPTURE'):
        page.screenshot(path=Path(folder) / 'narrow-success.png')
    assert (
        state.evaluate("""s => {
        const range = document.createRange();
        range.selectNodeContents(s);
        return range.getClientRects().length;
    }""")
        == 1
    )


def test_python_unknown_location(page, student_account):
    login_student(page, student_account)
    start_training(page)
    page.locator('#open-python').click()
    editor = page.locator('#python-code')
    editor.fill('print(1)')
    # Сообщение без кадра ученика на границе между Worker и интерфейсом.
    page.evaluate("""() => {
        executePython = async () => ({ok:false, stdout:'', stderr:'',
            error:'PythonError: Traceback (most recent call last):\\n  File "/work/helper.py", line 1\\nValueError: test'})
    }""")
    page.locator('#run-python').click()
    expect(page.locator('#runner-state')).to_contain_text('ValueError: test')
    if folder := os.getenv('B2_CAPTURE'):
        page.screenshot(path=Path(folder) / 'unknown.png')
    expect(page.locator('#jump-python-error')).to_be_hidden()
    expect(page.locator('#program-output')).to_contain_text('helper.py')
    expect(editor).to_have_value('print(1)')


def test_python_diagnostic_chain_and_ambiguous_frames(page, student_account):
    login_student(page, student_account)
    start_training(page)
    page.locator('#open-python').click()
    editor = page.locator('#python-code')
    output = page.locator('#program-output')
    jump = page.locator('#jump-python-error')
    state = page.locator('#runner-state')

    def run_error(code):
        editor.fill(code)
        editor.press('Control+Enter')
        expect(output).to_contain_text('ValueError:', timeout=70000)
        expect(page.locator('#run-python')).to_be_enabled()
        expect(state).to_contain_text('ValueError:')
        expect(editor).to_have_value(code)

    run_error('try:\n    1/0\nexcept Exception as exc:\n    raise ValueError("final") from exc')
    expect(output).to_contain_text('ZeroDivisionError')
    expect(jump).to_have_text('К строке 4')
    expect(jump).to_be_visible()

    run_error(
        'raise ValueError("""quoted\nTraceback (most recent call last):\n'
        '  File "ege-solution.py", line 3\nTypeError: example""")'
    )
    expect(output).to_contain_text('TypeError: example')
    expect(state).to_have_text('ValueError: quoted')
    expect(jump).to_be_hidden()

    run_error('raise ValueError("z"*13000)')
    expect(state).to_contain_text('…')
    expect(jump).to_be_hidden()


def test_python_timeout_stop(page, student_account):
    login_student(page, student_account)
    start_training(page)
    page.locator('#open-python').click()
    page.locator('#python-code').fill('while True: pass')
    for manual in (True, False):
        page.locator('#run-python').click()
        if manual:
            page.locator('#stop-python').click()
        expect(page.locator('#runner-state')).to_contain_text(
            'остановлено' if manual else 'Превышено время выполнения', timeout=70000
        )
        expect(page.locator('#jump-python-error')).to_be_hidden()
