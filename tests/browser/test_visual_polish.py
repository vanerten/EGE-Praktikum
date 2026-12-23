import os
import re

import pytest

if os.getenv('EGE_BROWSER_TESTS') != '1':
    pytest.skip('Включите EGE_BROWSER_TESTS=1', allow_module_level=True)

pytestmark = pytest.mark.browser


def contrast(first, second, opacity=1, surface=None):
    def rgb(value):
        return [int(n) for n in re.findall(r'\d+', value)]

    def luminance(value):
        channels = [
            (x * opacity + y * (1 - opacity)) / 255
            for x, y in zip(rgb(value), rgb(surface or value))
        ]
        linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in channels]
        return sum(x * y for x, y in zip(linear, (0.2126, 0.7152, 0.0722))) + 0.05

    a, b = luminance(first), luminance(second)
    return max(a, b) / min(a, b)


@pytest.mark.parametrize('target', ['light', 'dark'])
def test_theme_first_frames(page, target):
    field = page.locator('#student-login input').first
    field.fill('Тест')
    samples = field.evaluate(
        """async (field, target) => {
        const toggle = document.querySelector('#theme-toggle');
        const button = document.querySelector('#student-login button');
        const read = () => {
            const s = getComputedStyle(field), b = getComputedStyle(button);
            return [s.color, s.backgroundColor, s.borderLeftColor,
                    getComputedStyle(field.closest('section')).backgroundColor,
                    b.color, b.backgroundColor];
        };
        const settle = async () => {
            read();
            await Promise.all([field,button].flatMap(e=>e.getAnimations()).map(a=>a.finished));
        };
        if (target === 'dark') toggle.click();
        await settle();
        toggle.click();
        const frames = [read()];
        for (let i=0; i<3; i++) {
            await new Promise(requestAnimationFrame);
            frames.push(read());
        }
        await settle();
        return [...frames,read()];
    }""",
        target,
    )
    assert page.locator('html').get_attribute('data-theme') == target
    assert field.input_value() == 'Тест'
    assert field.evaluate('e=>document.activeElement===e')
    for frame, (ink, fill, edge, panel, label, button) in enumerate(samples):
        assert contrast(ink, fill) >= 4.5, (target, frame, ink, fill)
        assert min(contrast(edge, bg) for bg in (panel, fill)) >= 3, (target, frame, edge)
        assert contrast(label, button) >= 4.5, (target, frame, label, button)


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_field_edges(page, theme):
    field = page.locator('#student-login input').first
    field.wait_for()
    if theme == 'light':
        page.locator('#theme-toggle').click()
    field.evaluate(
        'e=>{getComputedStyle(e).borderColor;return Promise.all(e.getAnimations().map(a=>a.finished))}'
    )
    panel, inside, left, bottom = field.evaluate("""e=>{
        const s=getComputedStyle(e)
        return [getComputedStyle(e.closest('section')).backgroundColor,s.backgroundColor,s.borderLeftColor,s.borderBottomColor]
    }""")
    assert panel.startswith('rgb(')
    assert min(contrast(edge, bg) for edge in (left, bottom) for bg in (panel, inside)) >= 3


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_unavailable_action(page, browser_server, theme, request):
    from conftest import TEACHER_PASSWORD

    assert page.request.post(
        browser_server + '/api/login', data={'login': 'teacher', 'password': TEACHER_PASSWORD}
    ).ok
    page.reload()
    page.locator('#admin-tab-students').click()
    if page.locator('html').get_attribute('data-theme') != theme:
        profile = page.request.get(browser_server + '/api/me').json()
        request.addfinalizer(
            lambda: page.request.put(
                browser_server + '/api/me/theme',
                data={'user_id': profile['id'], 'theme': profile['theme']},
                headers={'X-Requested-With': 'EGE'},
            )
        )
        with page.expect_response('**/api/me/theme'):
            page.locator('#theme-toggle').click()
    button = page.locator('#admin-panel-students button:disabled:visible').first
    button.wait_for()
    button.evaluate(
        'e=>{getComputedStyle(e).color;return Promise.all(e.getAnimations().map(a=>a.finished))}'
    )
    text, fill, opacity, panel = button.evaluate("""e=>{
        const s=getComputedStyle(e)
        let parent=e.parentElement
        while(getComputedStyle(parent).backgroundColor==='rgba(0, 0, 0, 0)')parent=parent.parentElement
        return [s.color,s.backgroundColor,Number(s.opacity),getComputedStyle(parent).backgroundColor]
    }""")
    assert contrast(text, fill, opacity, panel) >= 4.5


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_bank_table_edges(page, browser_server, theme, request):
    from pathlib import Path
    from test_bank_workspace import HEADERS, open_variants

    open_variants(page, browser_server, theme, request)
    url = browser_server + '/api/admin/tasks'
    task = dict(
        pool=2,
        title='Проверка сетки',
        kind='number',
        expected='4 9 16 25',
        answer_rows=2,
        answer_cols=2,
        body=r'Вычислите \(x^2\).<table><tr><td>2</td><td>3</td></tr><tr><td>4</td><td>5</td></tr></table>',
    )
    tid = page.request.post(url, headers=HEADERS, data=task).json()['id']
    request.addfinalizer(lambda: page.request.delete(f'{url}/{tid}', headers=HEADERS))
    q = page.locator('#bank-list-controls [name=q]')
    q.fill(f'#{tid}')
    q.press('Enter')
    entry = page.locator('#variant-panel-bank .task-entry').filter(has_text=task['title'])
    entry.wait_for(state='attached')
    entry.evaluate("e=>{e.closest('[data-bank-pool]').open=true;e.open=true}")
    if stage := os.getenv('G_CAPTURE'):
        for w, h in [(1920, 1080), (1366, 768)]:
            page.set_viewport_size(dict(width=w, height=h))
            entry.evaluate("e=>e.scrollIntoView({block:'start',behavior:'instant'})")
            path = (
                Path('docs/design-review/screenshots/comparison/G1')
                / theme
                / f'{w}x{h}'
                / f'reference-{stage}.png'
            )
            assert not path.exists()
            page.screenshot(path=path, animations='disabled')
    values = {}
    for selector in ('.body td', '.reference td'):
        edge, fill = entry.locator(selector).first.evaluate("""e=>{
            let parent=e
            while(getComputedStyle(parent).backgroundColor==='rgba(0, 0, 0, 0)')parent=parent.parentElement
            return [getComputedStyle(e).borderLeftColor,getComputedStyle(parent).backgroundColor]
        }""")
        values[selector] = contrast(edge, fill)
    assert min(values.values()) >= 3, values


@pytest.mark.usefixtures('python_for_new_work')
def test_theme_preserves_conflict_and_modal(page, student_account, browser_server):
    from conftest import login_student, start_training
    from playwright.sync_api import expect

    login_student(page, student_account)
    start_training(page)
    eid = page.evaluate('examData.exam.id')
    assert page.request.put(
        browser_server + '/api/answers/13',
        headers={'X-Requested-With': 'EGE'},
        data=dict(exam_id=eid, text='42'),
    ).ok
    page.locator('#answer').fill('73')
    expect(page.locator('#message')).to_contain_text('другом окне')
    draft = page.evaluate('readDraft(examData.exam.id,13)')
    assert draft['text'] == '73'
    for theme in ['dark', 'light', 'dark']:
        if page.locator('html').get_attribute('data-theme') != theme:
            with page.expect_response('**/api/me/theme'):
                page.locator('#theme-toggle').click()
        page.locator('#open-python').click()
        expect(page.locator('#python-code')).to_have_css('color-scheme', theme)
        page.locator('#close-python').click()
        assert page.evaluate('readDraft(examData.exam.id,13)') == draft
        expect(page.locator('#answer')).to_have_value('73')
