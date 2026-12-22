import importlib
import io
import concurrent.futures

from fastapi.testclient import TestClient


def student_credentials(values):
    """Fixture helper: obtain a registered code for non-authentication tests."""
    if 'first_name' not in values or 'access_code' in values:
        return values
    import app

    with app.db() as c:
        matches = [
            r
            for r in c.execute("SELECT * FROM users WHERE role='student'")
            if app.name_key(r['first_name']) == app.name_key(values['first_name'])
            and app.name_key(r['last_name']) == app.name_key(values['last_name'])
        ]
    return {
        'last_name': values['last_name'],
        'access_code': matches[0]['access_code'] if matches else '00000',
    }


def test_complete_workflow(tmp_path, monkeypatch):
    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    teacher = TestClient(app.app)
    student = TestClient(app.app)
    other = TestClient(app.app)
    headers = {'X-Requested-With': 'EGE'}

    def post(c, url, v):
        return c.post(
            '/api' + url, json=student_credentials(v) if url == '/login' else v, headers=headers
        )

    assert post(teacher, '/login', {'login': 'missing', 'password': 'dummy'}).status_code == 401
    assert (
        post(teacher, '/login', {'login': 'teacher', 'password': 'Teacher123!'}).status_code == 200
    )
    assert teacher.get('/').status_code == 200
    assert teacher.get('/app.js').status_code == 200
    for c, login in [(student, 'student'), (other, 'other')]:
        assert (
            post(
                c,
                '/register',
                {
                    'login': login,
                    'first_name': login,
                    'last_name': 'Test',
                    'password': 'Password123',
                },
            ).status_code
            == 200
        )
        assert post(c, '/login', {'first_name': login, 'last_name': 'Test'}).status_code == 200
    assert student.get('/api/admin').status_code == 403
    assert post(student, '/start', {}).status_code == 200
    first = student.get('/api/exam').json()
    assert len(first['answers']) == 27
    assert post(student, '/start', {}).status_code == 200
    assert (
        first == student.get('/api/exam').json()
        or first['answers'] == student.get('/api/exam').json()['answers']
    )
    assert student.put('/api/answers/1', json={'text': '2'}, headers=headers).status_code == 200
    assert student.put('/api/answers/2', json={'text': '4'}).status_code == 403
    assert student.get('/api/exam').json()['answers'][0]['text'] == '2'
    upload = student.post(
        '/api/upload?pool=1',
        files={'file': ('answer.py', io.BytesIO(b'print(2)'))},
        headers=headers,
    )
    assert upload.status_code == 200
    fid = upload.json()['id']
    assert student.get('/api/files/' + fid).content == b'print(2)'
    assert other.get('/api/files/' + fid).status_code == 403
    assert teacher.get('/api/files/' + fid).status_code == 200
    assert (
        post(
            teacher, '/admin/import', [{'pool': 1, 'title': 'New', 'body': 'Test', 'kind': 'code'}]
        ).status_code
        == 200
    )
    # Disabling the only task of a pool blocks a new start atomically.
    task2 = next(t for t in teacher.get('/api/admin').json()['tasks'] if t['pool'] == 2)
    assert post(teacher, f'/admin/tasks/{task2["id"]}/toggle', {}).status_code == 200
    assert post(other, '/start', {}).status_code == 400
    assert other.get('/api/exam').json()['exam'] is None
    assert len(student.get('/api/exam').json()['answers']) == 27
    assert post(teacher, f'/admin/tasks/{task2["id"]}/toggle', {}).status_code == 200
    attachment = teacher.post(
        '/api/upload?task_id=' + str(task2['id']),
        files={'file': ('task.txt', b'Task attachment')},
        headers=headers,
    )
    assert attachment.status_code == 200
    assert student.get('/api/files/' + attachment.json()['id']).status_code == 200
    assert other.get('/api/files/' + attachment.json()['id']).status_code == 403
    import base64

    png = base64.b64decode(
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII='
    )
    picture = teacher.post(
        '/api/upload?task_id=' + str(task2['id']),
        files={'file': ('diagram.png', png, 'image/png')},
        headers=headers,
    )
    assert picture.status_code == 200
    picture_id = picture.json()['id']
    inline = student.get('/api/files/' + picture_id + '?inline=true')
    assert inline.status_code == 200 and inline.content == png
    assert inline.headers['content-type'] == 'image/png'
    assert inline.headers['content-disposition'].startswith('inline')
    assert (
        student.get('/api/files/' + picture_id)
        .headers['content-disposition']
        .startswith('attachment')
    )
    assert other.get('/api/files/' + picture_id + '?inline=true').status_code == 403
    assert TestClient(app.app).get('/api/files/' + picture_id + '?inline=true').status_code == 401
    files = student.get('/api/exam').json()['files']
    assert next(f for f in files if f['id'] == picture_id)['image_type'] == 'image/png'
    assert any(f['id'] == picture_id for f in teacher.get('/api/admin').json()['files'])
    spoof = teacher.post(
        '/api/upload?task_id=' + str(task2['id']),
        files={'file': ('fake.png', b'<svg onload="alert(1)"></svg>', 'image/png')},
        headers=headers,
    )
    assert teacher.get('/api/files/' + spoof.json()['id'] + '?inline=true').status_code == 400
    count = len(teacher.get('/api/admin').json()['tasks'])
    assert (
        post(
            teacher, '/admin/import', [{'pool': 1, 'title': 'Good', 'body': 'Test'}, {'pool': 28}]
        ).status_code
        == 400
    )
    assert len(teacher.get('/api/admin').json()['tasks']) == count
    assert post(student, '/finish', {}).status_code == 200
    assert (
        student.put('/api/answers/1', json={'text': 'change'}, headers=headers).status_code == 409
    )
    eid = first['exam']['id']
    assert post(teacher, f'/admin/results/{eid}/1', {'score': 1}).status_code == 200
    assert teacher.get(f'/api/admin/results/{eid}').json()['answers'][0]['score'] == 1
    assert (
        next(
            f
            for f in teacher.get(f'/api/admin/results/{eid}').json()['files']
            if f['id'] == picture_id
        )['image_type']
        == 'image/png'
    )
    assert post(other, '/start', {}).status_code == 200
    with app.db() as c:
        c.execute(
            'UPDATE exams SET deadline=0 WHERE user_id=?', (other.get('/api/me').json()['id'],)
        )
    assert other.get('/api/exam').json()['exam']['closed']
    assert other.get('/api/exam/check/1').status_code == 200
    assert other.put('/api/answers/1', json={'text': 'late'}, headers=headers).status_code == 409
    importlib.reload(app)
    assert student.get('/api/exam').json()['answers'][0]['text'] == '2'
    assert student.delete(f'/api/admin/exams/{eid}', headers=headers).status_code == 403
    assert teacher.delete(f'/api/admin/exams/{eid}').status_code == 403
    assert teacher.delete(f'/api/admin/exams/{eid}', headers=headers).json() == {
        'ok': True,
        'cleanup_failed': 0,
    }
    assert student.get('/api/exam').json()['exam'] is None
    assert student.get('/api/me').status_code == 200
    assert teacher.get('/api/files/' + fid).status_code == 404
    assert not (tmp_path / 'files' / fid).exists()
    assert teacher.get('/api/files/' + attachment.json()['id']).status_code == 200
    assert other.get('/api/exam').json()['exam'] is not None
    with app.db() as c:
        assert not c.execute('SELECT 1 FROM answers WHERE exam_id=?', (eid,)).fetchone()
        assert not c.execute('SELECT 1 FROM files WHERE exam_id=?', (eid,)).fetchone()
    assert teacher.delete(f'/api/admin/exams/{eid}', headers=headers).status_code == 404
    assert post(student, '/start', {}).status_code == 200
    new_exam = student.get('/api/exam').json()
    assert new_exam['exam']['id'] != eid
    assert len(new_exam['answers']) == 27
    assert all(a['text'] == '' for a in new_exam['answers'])
    assert teacher.delete(f'/api/admin/exams/{eid}', headers=headers).status_code == 404
    assert student.get('/api/exam').json()['exam']['id'] == new_exam['exam']['id']

    # Simultaneous starts and writes from sixteen independent sessions.
    def parallel(i):
        c = TestClient(app.app)
        assert (
            post(
                c,
                '/register',
                {
                    'login': f'parallel{i}',
                    'first_name': str(i),
                    'last_name': 'Test',
                    'password': 'Password123',
                },
            ).status_code
            == 200
        )
        assert post(c, '/login', {'first_name': str(i), 'last_name': 'Test'}).status_code == 200
        assert post(c, '/start', {}).status_code == 200
        assert c.put('/api/answers/1', json={'text': str(i)}, headers=headers).status_code == 200
        return c.get('/api/exam').json()['answers'][0]['text']

    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as executor:
        assert list(executor.map(parallel, range(16))) == list(map(str, range(16)))


def test_program_output_check(tmp_path, monkeypatch):
    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    headers = {'X-Requested-With': 'EGE'}
    teacher = TestClient(app.app)
    student = TestClient(app.app)

    def post(c, path, v):
        return c.post(
            '/api' + path, json=student_credentials(v) if path == '/login' else v, headers=headers
        )

    post(teacher, '/login', {'login': 'teacher', 'password': 'Teacher123!'})
    post(
        student,
        '/register',
        {
            'login': 'output_test',
            'first_name': 'Test',
            'last_name': 'Student',
            'password': 'Password123',
        },
    )
    post(student, '/login', {'first_name': 'Test', 'last_name': 'Student'})
    with app.db() as c:
        c.execute("UPDATE tasks SET kind='code',expected='42 100' WHERE pool=27")
    post(student, '/start', {})
    original = student.get('/api/exam').json()
    eid = original['exam']['id']
    task = original['answers'][26]['task_id']
    assert 'check_result' not in original['answers'][26]
    assert student.get('/api/exam/check/27').status_code == 409
    assert all('expected' not in a for a in original['answers'])

    def save(output):
        return student.put(
            '/api/answers/27',
            json={'text': 'print(42, 100)', 'program_output': output},
            headers=headers,
        )

    def answer():
        return student.get('/api/exam').json()['answers'][26]

    def verdict():
        return teacher.get(f'/api/admin/results/{eid}').json()['answers'][26]['check_result']

    assert save(' 42\r\n100 \n').status_code == 200
    assert verdict() == 'correct'
    assert answer()['text'] == 'print(42, 100)'
    assert save('100 42').status_code == 200
    assert verdict() == 'incorrect'
    assert save('   ').status_code == 200
    assert verdict() == 'empty'
    assert save('42 100').status_code == 200
    importlib.reload(app)
    assert answer()['program_output'] == '42 100'
    assert verdict() == 'correct'
    assert (
        teacher.get(f'/api/admin/results/{eid}').json()['answers'][26]['check_result'] == 'correct'
    )
    path = f'/api/admin/tasks/{task}/expected'
    assert student.put(path, json={'expected': 'hack'}, headers=headers).status_code == 403
    assert teacher.put(path, json={'expected': ''}, headers=headers).status_code == 200
    assert verdict() == 'no_reference'
    teacher.put(path, json={'expected': '42 100'}, headers=headers)
    # Older clients saving only code do not erase the separately saved output.
    student.put('/api/answers/27', json={'text': '# new code'}, headers=headers)
    assert answer()['program_output'] == '42 100'
    assert (
        student.put(
            '/api/answers/27', json={'program_output': 'x' * 200001}, headers=headers
        ).status_code
        == 400
    )
    post(student, '/finish', {})
    assert save('0').status_code == 409
    assert verdict() == 'correct'
    assert student.get('/api/exam/check/27').json()['check_result'] == 'correct'
    assert answer()['check_result'] == 'correct'
    assert 'expected' not in answer()
    assert (
        app.checked_answer(
            {'text': 'Hello', 'program_output': '', 'expected': 'hello', 'kind': 'text'}
        )['check_result']
        == 'incorrect'
    )


def test_student_management(tmp_path, monkeypatch):
    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    h = {'X-Requested-With': 'EGE'}
    teacher, student, other = TestClient(app.app), TestClient(app.app), TestClient(app.app)

    def post(c, path, v):
        return c.post(
            '/api' + path, json=student_credentials(v) if path == '/login' else v, headers=h
        )

    post(teacher, '/login', {'login': 'teacher', 'password': 'Teacher123!'})
    base = {'first_name': ' Иван ', 'last_name': ' Иванов '}
    assert post(student, '/register', base | {'last_name': ' '}).status_code == 400
    assert post(student, '/register', base).status_code == 200
    assert post(student, '/login', base).status_code == 200
    post(other, '/register', {'first_name': 'Пётр', 'last_name': 'Петров'})
    post(other, '/login', {'first_name': 'Пётр', 'last_name': 'Петров'})
    uid = student.get('/api/me').json()['id']
    assert student.get('/api/me').json()['name'] == 'Иванов Иван'
    assert student.get('/api/admin/students').status_code == 403
    rows = teacher.get('/api/admin/students').json()['students']
    assert len(rows) == 2 and all('password' not in r for r in rows)
    assert next(r for r in rows if r['id'] == uid)['status'] == 'Нет работы'
    post(student, '/start', {})
    eid = student.get('/api/exam').json()['exam']['id']
    fid = student.post(
        '/api/upload?pool=1', files={'file': ('solution.txt', b'Solution')}, headers=h
    ).json()['id']
    path = f'/api/admin/students/{uid}'
    assert teacher.post(path + '/password', json={}, headers=h).status_code == 410
    assert student.post('/api/password', json={}, headers=h).status_code == 403
    assert (
        teacher.put(
            path, json={'first_name': 'Алексей', 'last_name': 'Сидоров'}, headers=h
        ).status_code
        == 200
    )
    assert student.get('/api/me').json()['name'] == 'Сидоров Алексей'
    assert post(TestClient(app.app), '/login', base).status_code == 401
    returning = TestClient(app.app)
    assert (
        post(returning, '/login', {'first_name': 'алексей', 'last_name': 'СИДОРОВ'}).status_code
        == 200
    )
    assert returning.get('/api/exam').json()['exam']['id'] == eid
    adminid = teacher.get('/api/me').json()['id']
    assert teacher.delete(f'/api/admin/students/{adminid}', headers=h).status_code == 404
    assert student.delete(path, headers=h).status_code == 403
    assert teacher.delete(path).status_code == 403
    assert teacher.delete(path, headers=h).status_code == 200
    assert returning.get('/api/me').status_code == 401
    assert teacher.get('/api/files/' + fid).status_code == 404
    assert not (tmp_path / 'files' / fid).exists()
    assert other.get('/api/me').status_code == 200
    assert teacher.delete(path, headers=h).status_code == 404


def test_legacy_student_names(tmp_path, monkeypatch):
    import sqlite3

    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    with sqlite3.connect(tmp_path / 'exam.db') as c:
        c.execute(
            'CREATE TABLE users(id INTEGER PRIMARY KEY,login TEXT UNIQUE,name TEXT,password TEXT,role TEXT)'
        )
        c.execute("INSERT INTO users VALUES(1,'legacy','Иванов Иван Иванович','oldhash','student')")
        c.execute("INSERT INTO users VALUES(2,'single','Анна','oldhash','student')")
    import app

    importlib.reload(app)
    app.init()
    with app.db() as c:
        legacy = c.execute("SELECT * FROM users WHERE login='legacy'").fetchone()
        assert legacy['name'] == 'Иванов Иван Иванович'
        assert legacy['last_name'] == 'Иванов' and legacy['first_name'] == 'Иван Иванович'
        assert legacy['password'] == ''
        assert legacy['created_at'] is None
        single = c.execute("SELECT * FROM users WHERE login='single'").fetchone()
        assert single['first_name'] == 'Анна' and single['last_name'] == ''


def test_scratch_and_closed_checks(tmp_path, monkeypatch):
    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    client = TestClient(app.app)
    h = {'X-Requested-With': 'EGE'}
    client.post(
        '/api/register',
        json={
            'login': 'scratch',
            'first_name': 'Иван',
            'last_name': 'Иванов',
            'password': 'Password123',
        },
    )
    client.post(
        '/api/login', json=student_credentials({'first_name': 'Иван', 'last_name': 'Иванов'})
    )
    client.post('/api/start', json={}, headers=h)
    exam = client.get('/api/exam').json()
    eid = exam['exam']['id']
    assert all('check_result' not in a and 'expected' not in a for a in exam['answers'])
    values = {
        'exam_id': eid,
        'text': '2',
        'scratch_code': 'print(int(input())+1)',
        'stdin': '1\n',
        'program_output': '2\n',
    }
    assert client.put('/api/answers/1', json=values, headers=h).status_code == 200
    assert client.get('/api/exam/check/1').status_code == 409
    assert (
        client.put('/api/answers/1', json=values | {'exam_id': eid + 1}, headers=h).status_code
        == 404
    )
    importlib.reload(app)
    answer = client.get('/api/exam').json()['answers'][0]
    for key in ('text', 'scratch_code', 'stdin', 'program_output'):
        assert answer[key] == values[key]
    assert client.post('/api/finish', json={}, headers=h).status_code == 200
    assert client.get('/api/exam/check/1').json() == {'check_result': 'correct', 'expected': '2'}
    assert client.get('/api/exam').json()['exam']['remaining'] == 0
    assert (
        client.put(
            '/api/answers/1', json=values | {'text': '3', 'scratch_code': 'pass'}, headers=h
        ).status_code
        == 409
    )
    assert client.get('/api/exam').json()['answers'][0]['text'] == '2'
    assert client.get('/api/exam/check/28').status_code == 404
    worker = client.get('/sandbox/python-worker.mjs')
    assert worker.status_code == 200
    csp = worker.headers['content-security-policy']
    assert "worker-src 'none'" in csp and '/vendor/pyodide/' in csp and "default-src 'none'" in csp
    for filename in (
        'pyodide.mjs',
        'pyodide.asm.mjs',
        'pyodide.asm.wasm',
        'python_stdlib.zip',
        'pyodide-lock.json',
    ):
        response = client.get('/vendor/pyodide/' + filename)
        assert response.status_code == 200


def test_interface_refresh(tmp_path, monkeypatch):
    import re

    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    client = TestClient(app.app)
    page = client.get('/')
    assert page.status_code == 200 and page.headers['cache-control'] == 'no-store'
    scripts = re.findall(r'(?:src|href)="(/[^\"]+\?v=[0-9a-f]{16})"', page.text)
    assert len(scripts) == 14
    for url in scripts:
        response = client.get(url)
        assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
    script = client.get(next(u for u in scripts if u.startswith('/app.js'))).text
    assert '<details class="task-entry"><summary>' in script
    assert '<span class="task-number">№${t.id}</span>' in script
    assert '<div class="card"><b>#${t.id}' not in script
    # A new asset version is generated from contents, not from a browser cache.
    fake_root = tmp_path / 'fake'
    (fake_root / 'static').mkdir(parents=True)
    for filename in (
        'index.html',
        'app.js',
        'style.css',
        'python-runner.js',
        'condition-format.js',
        'python-editor.js',
        'python-window.js',
        'notes.js',
        'answer-save.js',
        'student-tools.js',
        'background.js',
        'teacher-lists.js',
        'roster.js',
        'settings.js',
        'source-import.js',
    ):
        (fake_root / 'static' / filename).write_bytes((app.ROOT / 'static' / filename).read_bytes())
    monkeypatch.setattr(app, 'ROOT', fake_root)
    before = client.get('/').text
    for filename in ('app.js', 'answer-save.js'):
        with (fake_root / 'static' / filename).open('a', encoding='utf-8') as out:
            out.write('\n// changed\n')
    after = client.get('/').text
    for filename in ('app.js', 'answer-save.js'):
        pattern = rf'/{re.escape(filename)}\?v=[0-9a-f]+'
        assert re.search(pattern, before)[0] != re.search(pattern, after)[0]


def test_delete_bank_tasks(tmp_path, monkeypatch):
    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    h = {'X-Requested-With': 'EGE'}
    teacher, student, other = TestClient(app.app), TestClient(app.app), TestClient(app.app)
    teacher.post('/api/login', json={'login': 'teacher', 'password': 'Teacher123!'})
    for c, login in ((student, 'student'), (other, 'other')):
        c.post('/api/register', json={'first_name': login, 'last_name': 'Иванов'})
        c.post('/api/login', json=student_credentials({'first_name': login, 'last_name': 'Иванов'}))
    student.post('/api/start', json={}, headers=h)
    original = student.get('/api/exam').json()
    tid = original['answers'][0]['task_id']
    eid = original['exam']['id']
    fid = teacher.post(
        f'/api/upload?task_id={tid}', files={'file': ('condition.txt', b'Condition')}, headers=h
    ).json()['id']
    path = f'/api/admin/tasks/{tid}'
    assert student.delete(path, headers=h).status_code == 403
    assert teacher.delete(path).status_code == 403
    result = teacher.delete(path, headers=h)
    assert result.status_code == 200 and result.json()['retained_in_exams']
    bank = teacher.get('/api/admin').json()
    assert all(t['id'] != tid for t in bank['tasks'])
    assert all(f['id'] != fid for f in bank['files'])
    assert student.get('/api/exam').json()['answers'] == original['answers']
    assert student.get('/api/files/' + fid).content == b'Condition'
    assert teacher.get(f'/api/admin/results/{eid}').json()['answers'][0]['task_id'] == tid
    assert teacher.delete(path, headers=h).status_code == 404
    assert teacher.post(path + '/toggle', json={}, headers=h).status_code == 404
    assert teacher.put(path + '/expected', json={'expected': 'bad'}, headers=h).status_code == 404
    assert (
        teacher.post(
            f'/api/upload?task_id={tid}', files={'file': ('bad.txt', b'bad')}, headers=h
        ).status_code
        == 404
    )
    assert other.post('/api/start', json={}, headers=h).status_code == 400
    assert other.get('/api/exam').json()['exam'] is None
    replacement = teacher.post(
        '/api/admin/tasks',
        json={'pool': 1, 'title': 'Replacement', 'body': 'New', 'expected': '2'},
        headers=h,
    ).json()['id']
    assert other.post('/api/start', json={}, headers=h).status_code == 200
    assert other.get('/api/exam').json()['answers'][0]['task_id'] == replacement
    # The archived condition is removed only when its last assigned exam is removed.
    assert teacher.delete(f'/api/admin/exams/{eid}', headers=h).status_code == 200
    assert teacher.get('/api/files/' + fid).status_code == 404
    assert not (tmp_path / 'files' / fid).exists()
    unused = teacher.post(
        '/api/admin/tasks', json={'pool': 1, 'title': 'Mistake', 'body': 'Remove'}, headers=h
    ).json()['id']
    unused_file = teacher.post(
        f'/api/upload?task_id={unused}', files={'file': ('unused.txt', b'Unused')}, headers=h
    ).json()['id']
    result = teacher.delete(f'/api/admin/tasks/{unused}', headers=h)
    assert result.status_code == 200 and not result.json()['retained_in_exams']
    assert not (tmp_path / 'files' / unused_file).exists()
    importlib.reload(app)
    assert all(t['id'] not in (tid, unused) for t in teacher.get('/api/admin').json()['tasks'])


def test_resume_interrupted_exam(tmp_path, monkeypatch):
    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    h = {'X-Requested-With': 'EGE'}
    teacher, student = TestClient(app.app), TestClient(app.app)
    teacher.post('/api/login', json={'login': 'teacher', 'password': 'Teacher123!'})
    student.post(
        '/api/register',
        json={
            'login': 'resume',
            'first_name': 'Иван',
            'last_name': 'Иванов',
            'password': 'Password123',
        },
    )
    student.post(
        '/api/login', json=student_credentials({'first_name': 'Иван', 'last_name': 'Иванов'})
    )
    student.post('/api/start', json={}, headers=h)
    initial = student.get('/api/exam').json()
    eid = initial['exam']['id']
    values = {'text': '2', 'scratch_code': 'print(2)', 'stdin': '', 'program_output': '2\n'}
    student.put('/api/answers/1', json=values, headers=h)
    fid = student.post(
        '/api/upload?pool=1', files={'file': ('answer.py', b'print(2)')}, headers=h
    ).json()['id']
    # A new browser session continues the same running attempt.
    student = TestClient(app.app)
    student.post(
        '/api/login', json=student_credentials({'first_name': 'Иван', 'last_name': 'Иванов'})
    )
    restored = student.get('/api/exam').json()
    assert (
        restored['exam']['id'] == eid
        and restored['exam']['deadline'] == initial['exam']['deadline']
    )
    assert restored['answers'][0]['text'] == '2'
    path = f'/api/admin/exams/{eid}/resume'
    assert student.post(path, json={'minutes': 30}, headers=h).status_code == 403
    assert teacher.post(path, json={'minutes': 30}).status_code == 403
    extended = teacher.post(path, json={'minutes': 30}, headers=h)
    assert extended.status_code == 200
    assert extended.json()['deadline'] == initial['exam']['deadline'] + 1800
    assert student.get('/api/exam').json()['exam']['resume_count'] == 0
    for minutes in (0, 1441, 1.5, True, '30', None):
        assert teacher.post(path, json={'minutes': minutes}, headers=h).status_code == 400
    student.post('/api/finish', json={}, headers=h)
    teacher.post(f'/api/admin/results/{eid}/1', json={'score': 1}, headers=h)
    assert student.get('/api/exam/check/1').json()['check_result'] == 'correct'
    before = app.time.time()
    response = teacher.post(path, json={'minutes': 15}, headers=h)
    assert response.status_code == 200
    reopened = student.get('/api/exam').json()
    assert not reopened['exam']['closed'] and reopened['exam']['finished'] is None
    assert reopened['exam']['started'] == initial['exam']['started']
    assert reopened['exam']['resume_count'] == 1
    assert before + 900 <= reopened['exam']['deadline'] <= app.time.time() + 900
    assert [a['task_id'] for a in reopened['answers']] == [a['task_id'] for a in initial['answers']]
    for key, value in values.items():
        assert reopened['answers'][0][key] == value
    assert student.get('/api/files/' + fid).content == b'print(2)'
    assert student.get('/api/exam/check/1').status_code == 409
    extended = teacher.post(path, json={'minutes': 15}, headers=h)
    assert extended.status_code == 200
    assert extended.json()['deadline'] == reopened['exam']['deadline'] + 900
    # Only a changed answer invalidates its previous manual score.
    student.put('/api/answers/1', json=values | {'scratch_code': '# unchanged answer'}, headers=h)
    assert teacher.get(f'/api/admin/results/{eid}').json()['answers'][0]['score'] == 1
    assert student.put('/api/answers/1', json=values | {'text': '3'}, headers=h).status_code == 200
    assert teacher.get(f'/api/admin/results/{eid}').json()['answers'][0]['score'] is None
    with app.db() as c:
        c.execute(
            'UPDATE exams SET deadline=?,finished=NULL WHERE id=?', (app.time.time() - 60, eid)
        )
    assert student.get('/api/exam').json()['exam']['closed']
    assert student.put('/api/answers/1', json=values, headers=h).status_code == 409
    assert teacher.post(path, json={'minutes': 10}, headers=h).status_code == 200
    importlib.reload(app)
    reopened = student.get('/api/exam').json()
    assert not reopened['exam']['closed'] and reopened['exam']['resume_count'] == 2
    assert student.put('/api/answers/1', json=values, headers=h).status_code == 200
    student.post('/api/finish', json={}, headers=h)
    assert student.get('/api/exam/check/1').json()['check_result'] == 'correct'
    assert student.put('/api/answers/1', json=values, headers=h).status_code == 409
    assert (
        teacher.post('/api/admin/exams/999999/resume', json={'minutes': 10}, headers=h).status_code
        == 404
    )


def test_students_registration_and_works(tmp_path, monkeypatch):
    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    teacher, first, second = TestClient(app.app), TestClient(app.app), TestClient(app.app)
    h = {'X-Requested-With': 'EGE'}
    teacher.post('/api/login', json={'login': 'teacher', 'password': 'Teacher123!'})
    before = app.time.time()
    for c, login, last in ((first, 'first', 'Иванов'), (second, 'second', 'Петров')):
        c.post(
            '/api/register',
            json={
                'login': login,
                'first_name': 'Иван',
                'last_name': last,
                'password': 'Password123',
            },
        )
        c.post('/api/login', json=student_credentials({'first_name': 'Иван', 'last_name': last}))
    rows = teacher.get('/api/admin/students').json()['students']
    assert len(rows) == 2
    dates = {r['id']: r['created_at'] for r in rows}
    assert all(before <= r['created_at'] <= app.time.time() for r in rows)
    assert all(r['exams'] == [] and 'password' not in r for r in rows)
    first.post('/api/start', json={}, headers=h)
    second.post('/api/start', json={}, headers=h)
    first_exam = first.get('/api/exam').json()['exam']['id']
    second_exam = second.get('/api/exam').json()['exam']['id']
    first.put('/api/answers/1', json={'text': '2'}, headers=h)
    first.post('/api/finish', json={}, headers=h)
    rows = {r['last_name']: r for r in teacher.get('/api/admin/students').json()['students']}
    assert [e['id'] for e in rows['Иванов']['exams']] == [first_exam]
    assert rows['Иванов']['exams'][0]['status'] == 'Завершена'
    assert rows['Иванов']['exams'][0]['answered'] == 1
    assert [e['id'] for e in rows['Петров']['exams']] == [second_exam]
    assert rows['Петров']['exams'][0]['status'] == 'В работе'
    first_id = rows['Иванов']['id']
    teacher.put(
        f'/api/admin/students/{first_id}',
        json={'first_name': 'Пётр', 'last_name': 'Сидоров'},
        headers=h,
    )
    importlib.reload(app)
    rows = teacher.get('/api/admin/students').json()['students']
    assert all(r['created_at'] == dates[r['id']] for r in rows)
    assert first.get('/api/admin/students').status_code == 403
    teacher.delete(f'/api/admin/exams/{first_exam}', headers=h)
    rows = {r['last_name']: r for r in teacher.get('/api/admin/students').json()['students']}
    assert rows['Сидоров']['exams'] == [] and rows['Петров']['exams'][0]['id'] == second_exam


def test_my_exam_history(tmp_path, monkeypatch):
    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    teacher, student, other = TestClient(app.app), TestClient(app.app), TestClient(app.app)
    h = {'X-Requested-With': 'EGE'}
    teacher.post('/api/login', json={'login': 'teacher', 'password': 'Teacher123!'})
    for c, name in ((student, 'Первый'), (other, 'Второй')):
        c.post('/api/register', json={'first_name': name, 'last_name': 'Ученик'})
        c.post('/api/login', json=student_credentials({'first_name': name, 'last_name': 'Ученик'}))
    assert student.get('/api/my-exams').json()['exams'] == []
    first = student.post('/api/start?new=true', json={}, headers=h).json()['exam_id']
    assert student.post('/api/start?new=true', json={}, headers=h).json()['exam_id'] == first
    assert 'correct' not in student.get('/api/my-exams').json()['exams'][0]
    student.put('/api/answers/1', json={'exam_id': first, 'text': '2'}, headers=h)
    student.put('/api/answers/2', json={'exam_id': first, 'text': 'wrong'}, headers=h)
    fid = student.post(
        f'/api/upload?pool=1&exam_id={first}', files={'file': ('solution.txt', b'First')}, headers=h
    ).json()['id']
    student.post(f'/api/finish?exam_id={first}', json={}, headers=h)
    history = student.get('/api/my-exams').json()['exams']
    assert history[0]['correct'] == 1 and history[0]['incorrect'] == 1
    assert student.get(f'/api/exam/check/2?exam_id={first}').json() == {
        'check_result': 'incorrect',
        'expected': '4',
    }
    second = student.post('/api/start?new=true', json={}, headers=h).json()['exam_id']
    assert second != first
    history = student.get('/api/my-exams').json()['exams']
    assert [e['id'] for e in history] == [second, first]
    assert not history[0]['closed'] and history[1]['closed']
    assert student.get(f'/api/exam?exam_id={first}').json()['answers'][0]['text'] == '2'
    assert student.get(f'/api/exam?exam_id={second}').json()['answers'][0]['text'] == ''
    assert (
        student.put('/api/answers/1', json={'exam_id': first, 'text': 'bad'}, headers=h).status_code
        == 409
    )
    assert student.get('/api/files/' + fid).content == b'First'
    assert student.get(f'/api/exam/check/1?exam_id={second}').status_code == 409
    assert other.get('/api/my-exams').json()['exams'] == []
    assert other.get(f'/api/exam?exam_id={first}').status_code == 404
    assert other.get(f'/api/exam/check/1?exam_id={first}').status_code == 404
    assert (
        other.put('/api/answers/1', json={'exam_id': first, 'text': 'hack'}, headers=h).status_code
        == 404
    )
    assert other.post(f'/api/finish?exam_id={first}', json={}, headers=h).status_code == 404
    assert (
        other.post(
            f'/api/upload?pool=1&exam_id={first}', files={'file': ('bad.txt', b'Bad')}, headers=h
        ).status_code
        == 404
    )
    uid = student.get('/api/me').json()['id']
    rows = teacher.get('/api/admin/students').json()['students']
    assert len(rows) == 2 and len(next(s for s in rows if s['id'] == uid)['exams']) == 2
    assert (
        teacher.post(
            f'/api/admin/exams/{first}/resume', json={'minutes': 10}, headers=h
        ).status_code
        == 200
    )
    assert (
        next(e for e in student.get('/api/my-exams').json()['exams'] if e['id'] == first)['status']
        == 'Разрешено продолжить'
    )
    assert (
        student.put('/api/answers/2', json={'exam_id': first, 'text': '4'}, headers=h).status_code
        == 200
    )
    student.post(f'/api/finish?exam_id={first}', json={}, headers=h)
    assert not student.get(f'/api/exam?exam_id={second}').json()['exam']['closed']
    assert student.get(f'/api/exam/check/2?exam_id={first}').json()['check_result'] == 'correct'
    importlib.reload(app)
    assert len(student.get('/api/my-exams').json()['exams']) == 2
    assert teacher.delete(f'/api/admin/students/{uid}', headers=h).status_code == 200
    with app.db() as c:
        assert not c.execute('SELECT 1 FROM exams WHERE user_id=?', (uid,)).fetchone()
        assert not c.execute('PRAGMA foreign_key_check').fetchone()
    assert not (tmp_path / 'files' / fid).exists()


def test_migrate_unique_exam_history(tmp_path, monkeypatch):
    import sqlite3

    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    with sqlite3.connect(tmp_path / 'exam.db') as c:
        c.executescript("""
        CREATE TABLE users(id INTEGER PRIMARY KEY,login TEXT UNIQUE,name TEXT,password TEXT,role TEXT);
        CREATE TABLE tasks(id INTEGER PRIMARY KEY,pool INTEGER,title TEXT,body TEXT,kind TEXT,expected TEXT);
        CREATE TABLE exams(id INTEGER PRIMARY KEY,user_id INTEGER UNIQUE REFERENCES users(id),started REAL NOT NULL,deadline REAL NOT NULL,finished REAL);
        CREATE TABLE answers(exam_id INTEGER REFERENCES exams(id),pool INTEGER,task_id INTEGER REFERENCES tasks(id),text TEXT NOT NULL DEFAULT '',score REAL,PRIMARY KEY(exam_id,pool));
        CREATE TABLE files(id TEXT PRIMARY KEY,name TEXT,size INTEGER,task_id INTEGER REFERENCES tasks(id),exam_id INTEGER REFERENCES exams(id),pool INTEGER);
        INSERT INTO users VALUES(1,'old','Иванов Иван','oldhash','student');
        INSERT INTO tasks VALUES(1,1,'Old task','Old condition','number','2');
        INSERT INTO exams VALUES(17,1,100,200,180);
        INSERT INTO answers VALUES(17,1,1,'2',1);
        INSERT INTO files VALUES('oldfile','old.txt',3,NULL,17,1);
        """)
    (tmp_path / 'files').mkdir()
    (tmp_path / 'files' / 'oldfile').write_bytes(b'Old')
    import app

    importlib.reload(app)
    student = TestClient(app.app)
    student.post(
        '/api/login', json=student_credentials({'first_name': 'Иван', 'last_name': 'Иванов'})
    )
    assert student.get('/api/my-exams').json()['exams'][0]['id'] == 17
    assert student.get('/api/me').json()['theme'] == 'dark'
    assert student.get('/api/exam?exam_id=17').json()['answers'][0]['text'] == '2'
    assert student.get('/api/files/oldfile').content == b'Old'
    backups = list((tmp_path / 'backups').glob('before-exam-history-*.sqlite3'))
    assert len(backups) == 1
    with app.db() as c:
        assert not c.execute('PRAGMA foreign_key_check').fetchone()
        c.execute('INSERT INTO exams(id,user_id,started,deadline) VALUES(18,1,300,400)')
    app.init()
    assert len(student.get('/api/my-exams').json()['exams']) == 2
    assert len(list((tmp_path / 'backups').glob('before-exam-history-*.sqlite3'))) == 1


def test_surname_and_five_digit_code(tmp_path, monkeypatch):
    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    h = {'X-Requested-With': 'EGE'}
    teacher = TestClient(app.app)
    assert (
        teacher.post('/api/login', json={'login': 'teacher', 'password': 'Teacher123!'}).status_code
        == 200
    )
    registered = []
    # Same names can now represent different pupils; the codes distinguish them.
    for _ in range(16):
        c = TestClient(app.app)
        response = c.post('/api/register', json={'first_name': 'Иван', 'last_name': 'Иванов'})
        assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
        data = response.json()
        code = data['access_code']
        assert (
            isinstance(code, str)
            and len(code) == 5
            and code.isascii()
            and code.isdigit()
            and code[0] != '0'
        )
        assert c.get('/api/me').status_code == 401  # registration and sign-in are separate
        assert (
            c.post('/api/login', json={'last_name': ' иВаНоВ ', 'access_code': code}).status_code
            == 200
        )
        registered.append((c, code, c.get('/api/me').json()['id']))
    assert len({r[1] for r in registered}) == 16
    c, code, uid = registered[0]
    c.post('/api/start', json={}, headers=h)
    eid = c.get('/api/exam').json()['exam']['id']
    c.put('/api/answers/1', json={'text': '2', 'exam_id': eid}, headers=h)
    assert c.get('/api/admin/students').status_code == 403
    bad = TestClient(app.app)
    assert (
        bad.post('/api/login', json={'last_name': 'Другая', 'access_code': code}).status_code == 401
    )
    for bad_code in ('', '1234', '123456', 'abcde', 12345, '１２３４５'):
        assert (
            bad.post(
                '/api/login', json={'last_name': 'Иванов', 'access_code': bad_code}
            ).status_code
            == 400
        )
    assert (
        bad.post('/api/login', json={'first_name': 'Иван', 'last_name': 'Иванов'}).status_code
        == 400
    )
    assert (
        bad.post('/api/login', json={'last_name': 'teacher', 'access_code': code}).status_code
        == 401
    )
    assert (
        bad.post('/api/login', json={'last_name': 'Иванов', 'access_code': '00000'}).status_code
        == 401
    )
    rows = teacher.get('/api/admin/students').json()['students']
    assert next(r for r in rows if r['id'] == uid)['access_code'] == code
    assert c.post(f'/api/admin/students/{uid}/access-code', json={}, headers=h).status_code == 403
    assert teacher.post(f'/api/admin/students/{uid}/access-code', json={}).status_code == 403
    replacement = teacher.post(f'/api/admin/students/{uid}/access-code', json={}, headers=h).json()[
        'access_code'
    ]
    assert replacement != code and replacement not in {r[1] for r in registered}
    assert c.get('/api/me').status_code == 401
    assert (
        c.post('/api/login', json={'last_name': 'Иванов', 'access_code': code}).status_code == 401
    )
    assert (
        c.post('/api/login', json={'last_name': 'Иванов', 'access_code': replacement}).status_code
        == 200
    )
    assert c.get('/api/exam').json()['answers'][0]['text'] == '2'
    importlib.reload(app)
    assert c.get('/api/me').json()['access_code'] == replacement
    assert teacher.delete(f'/api/admin/students/{uid}', headers=h).status_code == 200
    with app.db() as con:
        assert con.execute(
            'SELECT 1 FROM issued_student_codes WHERE code=?', (replacement,)
        ).fetchone()
    assert (
        bad.post('/api/login', json={'last_name': 'Иванов', 'access_code': replacement}).status_code
        == 401
    )


def test_fixed_variant_assignment(tmp_path, monkeypatch):
    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    h = {'X-Requested-With': 'EGE'}
    teacher, first, second, stranger = (
        TestClient(app.app),
        TestClient(app.app),
        TestClient(app.app),
        TestClient(app.app),
    )
    teacher.post('/api/login', json={'login': 'teacher', 'password': 'Teacher123!'})
    uids = []
    for i, c in enumerate((first, second, stranger)):
        code = c.post('/api/register', json={'first_name': str(i), 'last_name': 'Ученик'}).json()[
            'access_code'
        ]
        c.post('/api/login', json={'last_name': 'Ученик', 'access_code': code})
        uids.append(c.get('/api/me').json()['id'])
    bank = teacher.get('/api/admin').json()['tasks']
    ids = [next(t['id'] for t in bank if t['pool'] == n) for n in range(1, 28)]
    payload = {'title': 'Пробный ЕГЭ — фиксированный №1', 'duration': 120, 'task_ids': ids}
    assert first.post('/api/admin/fixed-variants', json=payload, headers=h).status_code == 403
    assert first.get('/api/admin/fixed-variants').status_code == 403
    assert (
        teacher.post(
            '/api/admin/fixed-variants', json=payload | {'task_ids': ids[:-1]}, headers=h
        ).status_code
        == 400
    )
    assert (
        teacher.post(
            '/api/admin/fixed-variants', json=payload | {'task_ids': list(reversed(ids))}, headers=h
        ).status_code
        == 400
    )
    assert teacher.get('/api/admin/fixed-variants').json()['variants'] == []
    vid = teacher.post('/api/admin/fixed-variants', json=payload, headers=h).json()['id']
    fid = teacher.post(
        f'/api/upload?task_id={ids[0]}', files={'file': ('data.csv', b'a,b\n1,2')}, headers=h
    ).json()['id']
    assign = f'/api/admin/fixed-variants/{vid}/assign'
    assert (
        teacher.post(assign, json={'student_ids': [uids[0], 999999]}, headers=h).status_code == 400
    )
    assert teacher.get('/api/admin/fixed-variants').json()['variants'][0]['assignments'] == []
    assert first.post(assign, json={'all_students': True}, headers=h).status_code == 403
    assert teacher.post(assign, json={'student_ids': uids[:2]}, headers=h).json() == {
        'created': 2,
        'already_assigned': 0,
    }
    assert teacher.post(assign, json={'student_ids': uids[:2]}, headers=h).json() == {
        'created': 0,
        'already_assigned': 2,
    }
    a1 = first.get('/api/my-exams').json()['assignments'][0]
    a2 = second.get('/api/my-exams').json()['assignments'][0]
    assert a1['title'] == payload['title'] and a1['duration'] == 120 and 'task_ids' not in a1
    assert first.get('/api/my-exams').json()['exams'] == []
    assert stranger.get('/api/my-exams').json()['assignments'] == []
    assert (
        stranger.post(f'/api/assignments/{a1["id"]}/start', json={}, headers=h).status_code == 404
    )
    # Closing random starts does not revoke an explicit teacher assignment.
    teacher.post(
        '/api/admin/settings',
        json={'duration': 235, 'registration': True, 'exam_open': False},
        headers=h,
    )
    assert stranger.post('/api/start?new=true', json={}, headers=h).status_code == 403
    # Removing a bank task does not damage an already compiled fixed variant.
    deleted = teacher.delete(f'/api/admin/tasks/{ids[0]}', headers=h)
    assert deleted.json()['retained_in_variants'] and (tmp_path / 'files' / fid).exists()
    exams = []
    for c, a in ((first, a1), (second, a2)):
        before = app.time.time()
        started = c.post(f'/api/assignments/{a["id"]}/start', json={}, headers=h)
        assert started.status_code == 200
        eid = started.json()['exam_id']
        exams.append(eid)
        assert (
            c.post(f'/api/assignments/{a["id"]}/start', json={}, headers=h).json()['exam_id'] == eid
        )
        work = c.get(f'/api/exam?exam_id={eid}').json()
        assert [t['task_id'] for t in work['answers']] == ids
        assert (
            work['exam']['fixed_variant_id'] == vid
            and work['exam']['variant_title'] == payload['title']
        )
        assert before + 120 * 60 <= work['exam']['deadline'] <= app.time.time() + 120 * 60
        assert c.get('/api/files/' + fid).content == b'a,b\n1,2'
        assert c.get('/api/my-exams').json()['assignments'] == []
    assert exams[0] != exams[1]
    first.put('/api/answers/1', json={'exam_id': exams[0], 'text': '2'}, headers=h)
    assert second.get('/api/exam').json()['answers'][0]['text'] == ''
    first.post(f'/api/finish?exam_id={exams[0]}', json={}, headers=h)
    assert (
        first.post(f'/api/assignments/{a1["id"]}/start', json={}, headers=h).json()['exam_id']
        == exams[0]
    )
    importlib.reload(app)
    assert (
        teacher.get('/api/admin/fixed-variants').json()['variants'][0]['tasks'][0]['id'] == ids[0]
    )
    assert teacher.delete(f'/api/admin/exams/{exams[0]}', headers=h).status_code == 200
    assert first.get('/api/my-exams').json()['assignments'][0]['id'] == a1['id']
    assert teacher.delete(f'/api/admin/students/{uids[1]}', headers=h).status_code == 200
    with app.db() as c:
        assert not c.execute('PRAGMA foreign_key_check').fetchone()


def test_fixed_variant_import_atomic(tmp_path, monkeypatch):
    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    h = {'X-Requested-With': 'EGE'}
    teacher = TestClient(app.app)
    teacher.post('/api/login', json={'login': 'teacher', 'password': 'Teacher123!'})
    tasks = [
        {
            'pool': n,
            'title': f'Fixed {n}',
            'body': 'Condition',
            'kind': 'number',
            'expected': str(n),
        }
        for n in range(1, 28)
    ]
    before = len(teacher.get('/api/admin').json()['tasks'])
    invalid = tasks[:-1] + [tasks[0]]
    assert (
        teacher.post(
            '/api/admin/fixed-variants', json={'title': 'Bad', 'tasks': invalid}, headers=h
        ).status_code
        == 400
    )
    assert len(teacher.get('/api/admin').json()['tasks']) == before
    result = teacher.post(
        '/api/admin/fixed-variants',
        json={'title': 'Imported', 'duration': 90, 'tasks': list(reversed(tasks))},
        headers=h,
    )
    assert result.status_code == 200
    assert len(teacher.get('/api/admin').json()['tasks']) == before + 27
    variant = teacher.get('/api/admin/fixed-variants').json()['variants'][0]
    assert variant['duration'] == 90 and [t['pool'] for t in variant['tasks']] == list(range(1, 28))
    assert [t['title'] for t in variant['tasks']] == [t['title'] for t in tasks]


def test_fixed_variant_six_digit_code_start(tmp_path, monkeypatch):
    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    h = {'X-Requested-With': 'EGE'}
    teacher, first, second = TestClient(app.app), TestClient(app.app), TestClient(app.app)
    teacher.post('/api/login', json={'login': 'teacher', 'password': 'Teacher123!'})
    for name, c in (('Первый', first), ('Второй', second)):
        code = c.post('/api/register', json={'first_name': name, 'last_name': 'Ученик'}).json()[
            'access_code'
        ]
        c.post('/api/login', json={'last_name': 'Ученик', 'access_code': code})
    bank = teacher.get('/api/admin').json()['tasks']
    ids = [next(t['id'] for t in bank if t['pool'] == n) for n in range(1, 28)]
    variants = [
        teacher.post(
            '/api/admin/fixed-variants',
            json={'title': f'Вариант {n}', 'duration': 90, 'task_ids': ids},
            headers=h,
        ).json()
        for n in (1, 2)
    ]
    codes = [v['variant_code'] for v in variants]
    assert len(set(codes)) == 2 and all(
        len(code) == 6 and code.isascii() and code.isdigit() and code[0] != '0' for code in codes
    )
    path = '/api/fixed-variants/start'
    assert (
        TestClient(app.app).post(path, json={'variant_code': codes[0]}, headers=h).status_code
        == 401
    )
    assert teacher.post(path, json={'variant_code': codes[0]}, headers=h).status_code == 403
    for invalid in ('12345', '1234567', 'abcdef', 123456, '１２３４５６', ''):
        assert first.post(path, json={'variant_code': invalid}, headers=h).status_code == 400
    assert first.post(path, json={'variant_code': '000000'}, headers=h).status_code == 404
    assert first.get('/api/admin/fixed-variants').status_code == 403
    assert first.get('/api/my-exams').json()['assignments'] == []
    teacher.post(
        '/api/admin/settings',
        json={'duration': 235, 'registration': True, 'exam_open': False},
        headers=h,
    )
    assert first.post('/api/start?new=true', json={}, headers=h).status_code == 403
    a = first.post(path, json={'variant_code': codes[0]}, headers=h).json()['exam_id']
    before = first.get('/api/exam').json()
    assert [t['task_id'] for t in before['answers']] == ids
    assert before['exam']['fixed_variant_id'] == variants[0]['id']
    first.put('/api/answers/1', json={'exam_id': a, 'text': '2'}, headers=h)
    assert first.post(path, json={'variant_code': codes[0]}, headers=h).json()['exam_id'] == a
    assert first.get('/api/exam').json()['exam']['deadline'] == before['exam']['deadline']
    assert first.post(path, json={'variant_code': codes[1]}, headers=h).status_code == 409
    assert first.get('/api/my-exams').json()['assignments'] == []
    b = second.post(path, json={'variant_code': codes[0]}, headers=h).json()['exam_id']
    assert b != a and second.get('/api/exam').json()['answers'][0]['text'] == ''
    first.post(f'/api/finish?exam_id={a}', json={}, headers=h)
    assert first.post(path, json={'variant_code': codes[0]}, headers=h).json()['exam_id'] == a
    c = first.post(path, json={'variant_code': codes[1]}, headers=h).json()['exam_id']
    assert c != a
    assert first.get(f'/api/exam?exam_id={a}').json()['answers'][0]['text'] == '2'
    importlib.reload(app)
    assert [
        v['variant_code']
        for v in reversed(teacher.get('/api/admin/fixed-variants').json()['variants'])
    ] == codes
    assert first.post(path, json={'variant_code': codes[1]}, headers=h).json()['exam_id'] == c


def test_existing_fixed_variants_receive_codes(tmp_path, monkeypatch):
    import sqlite3

    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    with sqlite3.connect(tmp_path / 'exam.db') as con:
        con.execute(
            'CREATE TABLE fixed_variants(id INTEGER PRIMARY KEY,title TEXT,duration INTEGER,created REAL)'
        )
        con.executemany(
            'INSERT INTO fixed_variants VALUES(?,?,?,?)',
            [(1, 'Old A', 235, 100), (2, 'Old B', 235, 100)],
        )
    import app

    importlib.reload(app)
    with app.db() as con:
        rows = con.execute('SELECT id,variant_code FROM fixed_variants ORDER BY id').fetchall()
        values = [r['variant_code'] for r in rows]
        assert len(set(values)) == 2 and all(len(v) == 6 for v in values)
    app.init()
    with app.db() as con:
        assert [
            r[0] for r in con.execute('SELECT variant_code FROM fixed_variants ORDER BY id')
        ] == values


def test_linked_game_tasks_are_selected_together(tmp_path, monkeypatch):
    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    h = {'X-Requested-With': 'EGE'}
    teacher, student = TestClient(app.app), TestClient(app.app)
    teacher.post('/api/login', json={'login': 'teacher', 'password': 'Teacher123!'})
    code = student.post('/api/register', json={'first_name': 'Иван', 'last_name': 'Иванов'}).json()[
        'access_code'
    ]
    student.post('/api/login', json={'last_name': 'Иванов', 'access_code': code})
    assert student.get('/api/admin/linked-groups').status_code == 403
    for g in teacher.get('/api/admin/linked-groups').json()['groups']:
        teacher.post(f'/api/admin/linked-groups/{g["id"]}/toggle', json={}, headers=h)
    bundles = []
    for title in ('Игра A', 'Игра B'):
        ids = [
            teacher.post(
                '/api/admin/tasks',
                json={
                    'pool': n,
                    'title': f'{title} — {n}',
                    'body': f'Общая игровая ситуация {title}. Вопрос {n}.',
                    'expected': '1',
                },
                headers=h,
            ).json()['id']
            for n in (19, 20, 21)
        ]
        payload = {'title': title, 'task_ids': ids}
        assert student.post('/api/admin/linked-groups', json=payload, headers=h).status_code == 403
        group = teacher.post('/api/admin/linked-groups', json=payload, headers=h)
        assert group.status_code == 200
        gid = group.json()['id']
        assert teacher.post('/api/admin/linked-groups', json=payload, headers=h).status_code == 409
        bundles.append((gid, ids))
    assert (
        teacher.post(
            '/api/admin/linked-groups',
            json={'title': 'Wrong', 'task_ids': list(reversed(bundles[0][1]))},
            headers=h,
        ).status_code
        == 400
    )
    teacher.post(
        '/api/admin/tasks',
        json={'pool': 19, 'title': 'Несвязанный вопрос 19', 'body': 'Не должен попасть в вариант'},
        headers=h,
    )
    allowed = {tuple(ids) for gid, ids in bundles}
    for _ in range(12):
        response = student.post('/api/start?new=true', json={}, headers=h)
        assert response.status_code == 200
        eid = response.json()['exam_id']
        triple = tuple(
            a['task_id'] for a in student.get(f'/api/exam?exam_id={eid}').json()['answers'][18:21]
        )
        assert triple in allowed
        student.post(f'/api/finish?exam_id={eid}', json={}, headers=h)
    # A partially disabled group is excluded even when its other tasks remain active.
    teacher.post(f'/api/admin/tasks/{bundles[0][1][1]}/toggle', json={}, headers=h)
    student.post('/api/start?new=true', json={}, headers=h)
    assert [a['task_id'] for a in student.get('/api/exam').json()['answers'][18:21]] == bundles[1][
        1
    ]
    student.post('/api/finish', json={}, headers=h)
    teacher.post(f'/api/admin/linked-groups/{bundles[1][0]}/toggle', json={}, headers=h)
    count = len(student.get('/api/my-exams').json()['exams'])
    assert student.post('/api/start?new=true', json={}, headers=h).status_code == 400
    assert len(student.get('/api/my-exams').json()['exams']) == count
    teacher.post(f'/api/admin/tasks/{bundles[0][1][1]}/toggle', json={}, headers=h)
    student.post('/api/start?new=true', json={}, headers=h)
    original = student.get('/api/exam').json()
    assert [a['task_id'] for a in original['answers'][18:21]] == bundles[0][1]
    teacher.delete(f'/api/admin/tasks/{bundles[0][1][0]}', headers=h)
    assert student.get('/api/exam').json()['answers'] == original['answers']
    # Fixed variants cannot mix game tasks, even if each individual task exists.
    ids = [
        next(
            t['id']
            for t in teacher.get('/api/admin').json()['tasks']
            if t['pool'] == n and t['enabled']
        )
        for n in range(1, 28)
    ]
    ids[18:21] = bundles[1][1]
    good = teacher.post(
        '/api/admin/fixed-variants', json={'title': 'Fixed B', 'task_ids': ids}, headers=h
    )
    assert good.status_code == 200  # group disabled for random use is still a coherent trio
    replacement19 = teacher.post(
        '/api/admin/tasks', json={'pool': 19, 'title': 'Other 19', 'body': 'Other game'}, headers=h
    ).json()['id']
    ids[18] = replacement19
    assert (
        teacher.post(
            '/api/admin/fixed-variants', json={'title': 'Mixed', 'task_ids': ids}, headers=h
        ).status_code
        == 400
    )
    importlib.reload(app)
    state = next(
        g
        for g in teacher.get('/api/admin/linked-groups').json()['groups']
        if g['id'] == bundles[1][0]
    )
    assert not state['enabled'] and not state['available']


def test_edit_tasks_preserves_issued_versions(tmp_path, monkeypatch):
    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    h = {'X-Requested-With': 'EGE'}
    teacher, first, second = TestClient(app.app), TestClient(app.app), TestClient(app.app)
    teacher.post('/api/login', json={'login': 'teacher', 'password': 'Teacher123!'})
    for i, c in enumerate((first, second)):
        code = c.post('/api/register', json={'first_name': str(i), 'last_name': 'Ученик'}).json()[
            'access_code'
        ]
        c.post('/api/login', json={'last_name': 'Ученик', 'access_code': code})
    bank = teacher.get('/api/admin').json()['tasks']
    ids = [next(t['id'] for t in bank if t['pool'] == n) for n in range(1, 28)]
    old = next(t for t in bank if t['pool'] == 19)
    vid = teacher.post(
        '/api/admin/fixed-variants', json={'title': 'Fixed before edit', 'task_ids': ids}, headers=h
    ).json()['id']
    first.post('/api/start', json={}, headers=h)
    original = first.get('/api/exam').json()
    fid = teacher.post(
        f'/api/upload?task_id={old["id"]}',
        files={'file': ('data.txt', b'Original data')},
        headers=h,
    ).json()['id']
    values = {
        'pool': 19,
        'title': 'Исправленная версия',
        'body': 'Условие 2<sup>10</sup>',
        'kind': 'number',
        'expected': '1024',
        'revision': old['revision'],
    }
    path = f'/api/admin/tasks/{old["id"]}'
    assert first.put(path, json=values, headers=h).status_code == 403
    assert teacher.put(path, json=values).status_code == 403
    assert teacher.put(path, json=values | {'pool': 20}, headers=h).status_code == 400
    response = teacher.put(path, json=values, headers=h)
    assert response.status_code == 200 and response.json()['versioned']
    newid = response.json()['id']
    assert newid != old['id']
    updated = teacher.get('/api/admin').json()
    assert all(t['id'] != old['id'] for t in updated['tasks'])
    new = next(t for t in updated['tasks'] if t['id'] == newid)
    assert new['body'] == values['body'] and new['expected'] == '1024'
    assert first.get('/api/exam').json()['answers'] == original['answers']
    fixed = next(
        v for v in teacher.get('/api/admin/fixed-variants').json()['variants'] if v['id'] == vid
    )
    assert fixed['tasks'][18]['id'] == old['id'] and fixed['tasks'][18]['body'] == old['body']
    assert fixed['linked_group_valid']
    assert first.get('/api/files/' + fid).content == b'Original data'
    newfile = next(f for f in updated['files'] if f['task_id'] == newid)
    assert (
        newfile['id'] != fid
        and teacher.get('/api/files/' + newfile['id']).content == b'Original data'
    )
    assert first.get('/api/files/' + newfile['id']).status_code == 403
    second.post('/api/start', json={}, headers=h)
    second_exam = second.get('/api/exam').json()
    assert second_exam['answers'][18]['task_id'] == newid
    assert second.get('/api/files/' + newfile['id']).content == b'Original data'
    assert teacher.put(path, json=values, headers=h).status_code == 404
    assert teacher.put(
        f'/api/admin/tasks/{newid}', json=values | {'revision': new['revision']}, headers=h
    ).json()['unchanged']
    # An unused task can be edited in place, preserving its id and checking revision.
    unused = teacher.post(
        '/api/admin/tasks', json={'pool': 1, 'title': 'Draft', 'body': 'Draft'}, headers=h
    ).json()['id']
    edit = {
        'pool': 1,
        'title': 'Ready',
        'body': 'New',
        'kind': 'text',
        'expected': 'Answer',
        'revision': 1,
    }
    response = teacher.put(f'/api/admin/tasks/{unused}', json=edit, headers=h)
    assert response.json() == {'id': unused, 'versioned': False}
    assert teacher.put(f'/api/admin/tasks/{unused}', json=edit, headers=h).status_code == 409
    assert (
        teacher.put(
            f'/api/admin/tasks/{unused}', json=edit | {'body': '', 'revision': 2}, headers=h
        ).status_code
        == 400
    )
    with app.db() as c:
        assert not c.execute('PRAGMA foreign_key_check').fetchone()


def test_edit_task_rolls_back_missing_file(tmp_path, monkeypatch):
    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    h = {'X-Requested-With': 'EGE'}
    teacher, student = TestClient(app.app), TestClient(app.app)
    teacher.post('/api/login', json={'login': 'teacher', 'password': 'Teacher123!'})
    code = student.post('/api/register', json={'first_name': 'Иван', 'last_name': 'Иванов'}).json()[
        'access_code'
    ]
    student.post('/api/login', json={'last_name': 'Иванов', 'access_code': code})
    student.post('/api/start', json={}, headers=h)
    task = next(t for t in teacher.get('/api/admin').json()['tasks'] if t['pool'] == 1)
    files = [
        teacher.post(
            f'/api/upload?task_id={task["id"]}', files={'file': (f'{i}.txt', b'Data')}, headers=h
        ).json()['id']
        for i in (1, 2)
    ]
    (tmp_path / 'files' / files[1]).unlink()
    disk_before = set((tmp_path / 'files').iterdir())
    count_before = len(teacher.get('/api/admin').json()['tasks'])
    response = teacher.put(
        f'/api/admin/tasks/{task["id"]}',
        json={k: task[k] for k in ('pool', 'title', 'kind', 'expected', 'revision')}
        | {'body': 'Changed'},
        headers=h,
    )
    assert response.status_code == 409
    assert set((tmp_path / 'files').iterdir()) == disk_before
    bank = teacher.get('/api/admin').json()['tasks']
    assert (
        len(bank) == count_before
        and next(t for t in bank if t['id'] == task['id'])['body'] == task['body']
    )


def test_delete_linked_group_keeps_tasks_and_works(tmp_path, monkeypatch):
    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    h = {'X-Requested-With': 'EGE'}
    teacher, student = TestClient(app.app), TestClient(app.app)
    teacher.post('/api/login', json={'login': 'teacher', 'password': 'Teacher123!'})
    code = student.post('/api/register', json={'first_name': 'Иван', 'last_name': 'Иванов'}).json()[
        'access_code'
    ]
    student.post('/api/login', json={'last_name': 'Иванов', 'access_code': code})
    group = teacher.get('/api/admin/linked-groups').json()['groups'][0]
    gid = group['id']
    bank = teacher.get('/api/admin').json()['tasks']
    ids = [next(t['id'] for t in bank if t['pool'] == n) for n in range(1, 28)]
    fixed = teacher.post(
        '/api/admin/fixed-variants', json={'title': 'Saved fixed', 'task_ids': ids}, headers=h
    ).json()
    student.post('/api/start', json={}, headers=h)
    original = student.get('/api/exam').json()
    path = f'/api/admin/linked-groups/{gid}'
    assert student.delete(path, headers=h).status_code == 403
    assert teacher.delete(path).status_code == 403
    assert teacher.delete(path, headers=h).status_code == 200
    assert teacher.get('/api/admin/linked-groups').json()['groups'] == []
    assert len(teacher.get('/api/admin').json()['tasks']) == len(bank)
    assert student.get('/api/exam').json()['answers'] == original['answers']
    assert teacher.delete(path, headers=h).status_code == 404
    assert teacher.post(path + '/toggle', json={}, headers=h).status_code == 404
    student.post('/api/finish', json={}, headers=h)
    assert student.post('/api/start?new=true', json={}, headers=h).status_code == 400
    assert (
        teacher.post(
            '/api/admin/fixed-variants', json={'title': 'New blocked', 'task_ids': ids}, headers=h
        ).status_code
        == 400
    )
    importlib.reload(app)
    assert teacher.get('/api/admin/linked-groups').json()['groups'] == []
    # Existing fixed variants remain unchanged and usable after unlinking.
    started = student.post(
        '/api/fixed-variants/start', json={'variant_code': fixed['variant_code']}, headers=h
    )
    assert started.status_code == 200
    assert [a['task_id'] for a in student.get('/api/exam').json()['answers']] == ids
    student.post('/api/finish', json={}, headers=h)
    recreated = teacher.post(
        '/api/admin/linked-groups',
        json={'title': 'Исправленное название', 'task_ids': ids[18:21]},
        headers=h,
    )
    assert recreated.status_code == 200
    assert (
        teacher.get('/api/admin/linked-groups').json()['groups'][0]['title']
        == 'Исправленное название'
    )
    assert student.post('/api/start?new=true', json={}, headers=h).status_code == 200
