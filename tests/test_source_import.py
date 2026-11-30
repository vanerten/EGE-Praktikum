import copy
import io
import json
import time
import zipfile

import httpx
import pytest

from source_import import (
    ImportProblem,
    PublicFetcher,
    asset_url,
    canonical_task_url,
    draft_from_task,
    extract_task,
)
from source_fixtures import FILE, FixtureFetcher, TASK, task_html
from test_scoring import setup


def test_source_parser_and_addresses():
    url = canonical_task_url('880001')
    assert canonical_task_url(url + '?utm_source=test#answer') == url
    assert extract_task(task_html(), '880001')['shortId'] == '880001'
    draft = draft_from_task(TASK, url)
    assert draft['expected'] == '42' and draft['pool'] == 3
    assert (
        '<table>' in draft['body']
        and 'colspan="2"' in draft['body']
        and r'\(a_{0}+2^{10}\)' in draft['body']
    )
    assert len(draft['assets']) == 2
    for value in (
        'http://127.0.0.1/',
        'https://100points.ru.evil.test/bank/ege/informatics/task-1/',
        'https://user@100points.ru/bank/ege/informatics/task-1/',
        'https://100points.ru/bank/ege/informatics/',
    ):
        with pytest.raises((ImportProblem, ValueError)):
            canonical_task_url(value)
    for value in (
        'file:///etc/passwd',
        'https://s3-bank.100points.ru:bad/file',
        'https://storage.yandexcloud.net/other-bucket/file',
        'http://s3-bank.100points.ru/file',
    ):
        with pytest.raises(ImportProblem):
            asset_url(value)
    with pytest.raises(ImportProblem):
        extract_task('<html>Access denied</html>', '880001')
    unknown = copy.deepcopy(TASK)
    unknown['content']['content'].append({'type': 'embeddedWidget'})
    with pytest.raises(ImportProblem):
        draft_from_task(unknown, url)
    # Flight may split a long Unicode string into a byte-length-prefixed record.
    ref = copy.deepcopy(TASK)
    ref['content']['content'][0]['content'][0]['text'] = '$a'
    long = 'Текст π'
    document = task_html(ref).replace(
        '</script>',
        '</script><script>self.__next_f.push('
        + json.dumps([1, f'a:T{len(long.encode()):x},' + long])
        + ')</script>',
    )
    assert long in draft_from_task(extract_task(document, '880001'), url)['body']


def test_source_preview_commit_duplicates_export_and_cancel(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    monkeypatch.setattr('routes_source_import.PublicFetcher', FixtureFetcher)
    endpoint = '/api/admin/source-import'
    assert student.post(endpoint + '/preview', json={'url': '880001'}, headers=h).status_code == 403
    assert teacher.post(endpoint + '/preview', json={'url': '880001'}).status_code == 403
    assert (
        teacher.post(
            endpoint + '/preview', json={'url': 'https://127.0.0.1/'}, headers=h
        ).status_code
        == 400
    )
    preview = teacher.post(endpoint + '/preview', json={'url': '880001'}, headers=h).json()
    token = preview['token']
    with app.db() as c:
        assert c.execute('SELECT COUNT(*) FROM tasks').fetchone()[0] == 27
        assert c.execute('SELECT COUNT(*) FROM files').fetchone()[0] == 0
    assert student.get(preview['assets'][0]['preview_url']).status_code == 403
    assert (
        teacher.get(preview['assets'][0]['preview_url'] + '?inline=true').headers['content-type']
        == 'image/png'
    )
    assert teacher.get(f'{endpoint}/{token}/files/-1').status_code == 404
    assert teacher.get(f'{endpoint}/{token}/files/1?inline=true').status_code == 400
    invalid = teacher.post(f'{endpoint}/{token}/commit', json=preview | {'pool': 28}, headers=h)
    assert invalid.status_code == 400
    saved = teacher.post(
        f'{endpoint}/{token}/commit',
        json=preview | {'expected': '43', 'source_url': 'https://evil.test/'},
        headers=h,
    ).json()
    assert saved['files'] == 2
    with app.db() as c:
        task = dict(c.execute('SELECT * FROM tasks WHERE id=?', (saved['id'],)).fetchone())
        assert task['source_url'] == canonical_task_url('880001') and task['source_id'] == '880001'
        assert task['expected'] == '43'
    bank = teacher.get('/api/admin/lists/tasks?q=' + str(saved['id'])).json()
    assert len(bank['files']) == 2
    assert all(teacher.get('/api/files/' + f['id']).status_code == 200 for f in bank['files'])
    assert teacher.post(f'{endpoint}/{token}/commit', json=preview, headers=h).status_code == 404
    again = teacher.post(endpoint + '/preview', json={'url': '880001'}, headers=h).json()
    assert again['duplicates'][0]['id'] == saved['id']
    assert (
        teacher.post(f'{endpoint}/{again["token"]}/commit', json=again, headers=h).status_code
        == 409
    )
    assert teacher.delete(f'{endpoint}/{again["token"]}', headers=h).status_code == 200
    assert not any((tmp_path / 'import-previews').iterdir())
    exported = teacher.get('/api/admin/bank/export')
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        document = json.loads(archive.read('bank.json'))
        assert next(t for t in document['tasks'] if t['id'] == saved['id'])['source_id'] == '880001'
    imported = teacher.post(
        '/api/admin/bank/import',
        files={'file': ('bank.zip', exported.content, 'application/zip')},
        headers=h,
    )
    assert imported.status_code == 200
    with app.db() as c:
        assert c.execute("SELECT COUNT(*) FROM tasks WHERE source_id='880001'").fetchone()[0] == 2


def test_source_failure_atomicity_expiration_and_revision(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    import routes_source_import

    class FailedFetcher(FixtureFetcher):
        def download(self, url, destination, limit=0):
            if url == FILE:
                raise ImportProblem('Ошибка скачивания данных')
            return super().download(url, destination, limit)

    monkeypatch.setattr(routes_source_import, 'PublicFetcher', FailedFetcher)
    endpoint = '/api/admin/source-import'
    assert teacher.post(endpoint + '/preview', json={'url': '880001'}, headers=h).status_code == 400
    assert not any((tmp_path / 'import-previews').iterdir())
    monkeypatch.setattr(routes_source_import, 'PublicFetcher', FixtureFetcher)
    preview = teacher.post(endpoint + '/preview', json={'url': '880001'}, headers=h).json()
    path = tmp_path / 'import-previews' / preview['token'] / 'manifest.json'
    manifest = json.loads(path.read_text(encoding='utf-8'))
    manifest['created'] = time.time() - 4000
    path.write_text(json.dumps(manifest), encoding='utf-8')
    assert (
        teacher.post(f'{endpoint}/{preview["token"]}/commit', json=preview, headers=h).status_code
        == 410
    )
    manifest['created'] = time.time()
    path.write_text(json.dumps(manifest), encoding='utf-8')
    # Missing staged file rolls back both the task and already copied attachments.
    asset = path.parent / '1'
    asset.unlink()
    assert (
        teacher.post(f'{endpoint}/{preview["token"]}/commit', json=preview, headers=h).status_code
        == 409
    )
    with app.db() as c:
        assert c.execute('SELECT COUNT(*) FROM tasks').fetchone()[0] == 27
        assert c.execute('SELECT COUNT(*) FROM files').fetchone()[0] == 0
    assert not list((tmp_path / 'files').iterdir())
    asset.write_bytes(b'value\n42\n')
    saved = teacher.post(f'{endpoint}/{preview["token"]}/commit', json=preview, headers=h).json()
    # Protect the task with an issued answer; edits must copy source metadata to its revision.
    student.post('/api/start', json={}, headers=h)
    with app.db() as c:
        eid = c.execute('SELECT id FROM exams LIMIT 1').fetchone()[0]
        c.execute('UPDATE answers SET task_id=? WHERE exam_id=? AND pool=3', (saved['id'], eid))
    revised = teacher.put(
        '/api/admin/tasks/' + str(saved['id']),
        json=preview | {'title': 'Новая редакция'},
        headers=h,
    ).json()
    assert revised['versioned']
    with app.db() as c:
        assert (
            c.execute('SELECT source_id FROM tasks WHERE id=?', (revised['id'],)).fetchone()[0]
            == '880001'
        )


def test_fetcher_limits_redirects_and_timeouts(tmp_path):
    fetcher = PublicFetcher()
    fetcher.client.close()
    fetcher.client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(302, headers={'location': 'http://127.0.0.1/'})
        )
    )
    with pytest.raises(ImportProblem):
        fetcher.download('https://100points.ru/', tmp_path / 'page')
    fetcher.client.close()
    fetcher.client = httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, content=b'12345'))
    )
    with pytest.raises(ImportProblem):
        fetcher.download('https://100points.ru/', tmp_path / 'page', limit=4)
    fetcher.close()
