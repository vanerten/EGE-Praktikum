import importlib
import sqlite3
import zipfile

from fastapi.testclient import TestClient

from backups import create_backup
from test_scoring import setup


def test_registration_class_is_saved_and_validated(tmp_path, monkeypatch):
    app, teacher, _, _ = setup(tmp_path, monkeypatch)
    student = TestClient(app.app)
    name = {'first_name': 'Анна', 'last_name': 'Регистрация'}
    for fields in (
        {'class_number': '0', 'class_letter': 'А'},
        {'class_number': '12', 'class_letter': 'А'},
        {'class_number': '8', 'class_letter': 'Е'},
        {'class_number': '8', 'class_letter': 'A'},
        {'class_number': '8'},
        {'class_letter': 'А'},
    ):
        assert student.post('/api/register', json=name | fields).status_code == 400

    assert (
        student.post(
            '/api/register', json=name | {'class_number': '8', 'class_letter': 'Д'}
        ).status_code
        == 200
    )
    result = teacher.get('/api/admin/lists/students', params={'class_name': '8Д'}).json()
    assert result['total'] == 1
    assert result['students'][0]['last_name'] == name['last_name']
    assert result['students'][0]['subgroup'] == ''


def test_assign_placement_permissions_validation_and_clear(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    identity = student.get('/api/me').json()
    endpoint = f'/api/admin/lists/students/{identity["id"]}/placement'
    values = {'class_name': ' 11А ', 'subgroup': ' 2 '}
    assert student.put(endpoint, json=values, headers=h).status_code == 403
    assert teacher.put(endpoint, json=values).status_code == 403
    assert teacher.put(endpoint, json=values, headers=h).json() == {
        'ok': True,
        'class_name': '11А',
        'subgroup': '2',
    }
    for invalid in (
        {'class_name': 'x' * 41, 'subgroup': ''},
        {'class_name': '11\nА', 'subgroup': '1'},
        {'class_name': 11, 'subgroup': '1'},
        {'class_name': '11А'},
    ):
        assert teacher.put(endpoint, json=invalid, headers=h).status_code == 400
    teacher_id = teacher.get('/api/me').json()['id']
    assert (
        teacher.put(
            f'/api/admin/lists/students/{teacher_id}/placement', json=values, headers=h
        ).status_code
        == 404
    )
    assert (
        teacher.put('/api/admin/lists/students/99999/placement', json=values, headers=h).status_code
        == 404
    )
    # Editing names must not reset classification, login code, or issued work.
    student.post('/api/start', json={}, headers=h)
    teacher.put(
        f'/api/admin/students/{identity["id"]}',
        json={'last_name': 'Петрова', 'first_name': 'Анна'},
        headers=h,
    )
    profile = teacher.get(f'/api/admin/lists/students/{identity["id"]}').json()['students'][0]
    assert profile['class_name'] == '11А' and profile['subgroup'] == '2'
    assert profile['access_code'] == identity['access_code'] and profile['started_count'] == 1
    teacher.put(endpoint, json={'class_name': '', 'subgroup': ''}, headers=h)
    unassigned = teacher.get(
        '/api/admin/lists/students', params={'class_name': '', 'subgroup': ''}
    ).json()
    assert unassigned['total'] == 1 and unassigned['students'][0]['class_name'] == ''
    assert student.get('/api/me').status_code == 200


def test_placement_filters_options_sorting_and_pagination(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    with app.db() as c:
        for index, (class_name, subgroup) in enumerate(
            [('10А', '10'), ('2А', '2'), ('11Б', '1'), ('11б', '2'), ('', '1')]
        ):
            c.execute(
                "INSERT INTO users(login,name,password,role,first_name,last_name,class_name,subgroup,created_at) VALUES(?,?,'','student','Ученик',?,?,?,?)",
                (
                    f'placement-{index}',
                    f'Классов{index} Ученик',
                    f'Классов{index}',
                    class_name,
                    subgroup,
                    index + 10,
                ),
            )
    endpoint = '/api/admin/lists/students'
    asc = teacher.get(endpoint, params={'order': 'class-asc', 'q': 'классов'}).json()
    assert [s['class_name'] for s in asc['students']] == ['2А', '10А', '11Б', '11б', '']
    desc = teacher.get(endpoint, params={'order': 'class-desc', 'q': 'классов'}).json()
    assert [s['class_name'] for s in desc['students']][:2] == ['11Б', '11б']
    filtered = teacher.get(endpoint, params={'class_name': '11б'}).json()
    assert filtered['total'] == 2 and filtered['subgroups'] == ['1', '2']
    assert len(filtered['classes']) == 3  # Case variants do not duplicate a filter option.
    combined = teacher.get(
        endpoint, params={'class_name': '11Б', 'subgroup': '2', 'q': 'КЛАССОВ'}
    ).json()
    assert combined['total'] == 1 and combined['students'][0]['last_name'] == 'Классов3'
    assert teacher.get(endpoint, params={'class_name': ''}).json()['total'] == 2
    assert teacher.get(endpoint, params={'subgroup': ''}).json()['total'] == 1
    assert teacher.get(endpoint, params={'subgroup': '%'}).json()['total'] == 0
    first = teacher.get(
        endpoint, params={'q': 'классов', 'page_size': 2, 'order': 'class-asc'}
    ).json()
    second = teacher.get(
        endpoint, params={'q': 'классов', 'page_size': 2, 'page': 2, 'order': 'class-asc'}
    ).json()
    assert first['total'] == 5 and not {s['id'] for s in first['students']} & {
        s['id'] for s in second['students']
    }
    subgroup_order = teacher.get(endpoint, params={'q': 'классов', 'order': 'subgroup-asc'}).json()[
        'students'
    ]
    assert [s['subgroup'] for s in subgroup_order] == ['1', '1', '2', '2', '10']
    dated = teacher.get(endpoint, params={'q': 'классов', 'order': 'date-desc'}).json()['students']
    assert dated[0]['last_name'] == 'Классов4'
    assert teacher.get(endpoint, params={'order': 'DROP TABLE users'}).status_code == 422
    assert teacher.get(endpoint, params={'class_name': 'x' * 41}).status_code == 422
    assert student.get(endpoint).status_code == 403


def test_placement_migration_restart_and_backup(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    identity = student.get('/api/me').json()
    student.post('/api/start', json={}, headers=h)
    # Simulate an older database with real pupil/attempt records but no new columns.
    with app.db() as c:
        c.execute('DROP INDEX idx_users_placement')
        c.execute('ALTER TABLE users DROP COLUMN class_name')
        c.execute('ALTER TABLE users DROP COLUMN subgroup')
    importlib.reload(app)
    teacher = TestClient(app.app)
    teacher.post('/api/login', json={'login': 'teacher', 'password': 'Teacher123!'})
    profile = teacher.get(f'/api/admin/lists/students/{identity["id"]}').json()['students'][0]
    assert profile['class_name'] == profile['subgroup'] == '' and profile['started_count'] == 1
    assert profile['access_code'] == identity['access_code']
    teacher.put(
        f'/api/admin/lists/students/{identity["id"]}/placement',
        json={'class_name': '11В', 'subgroup': 'Профиль'},
        headers=h,
    )
    importlib.reload(app)
    with app.db() as c:
        row = c.execute(
            'SELECT class_name,subgroup FROM users WHERE id=?', (identity['id'],)
        ).fetchone()
        assert tuple(row) == ('11В', 'Профиль')
    archive = create_backup(tmp_path)
    with zipfile.ZipFile(archive) as z:
        snapshot = tmp_path / 'backup-check.sqlite3'
        snapshot.write_bytes(z.read('exam.db'))
    with sqlite3.connect(snapshot) as c:
        assert c.execute(
            'SELECT class_name,subgroup FROM users WHERE id=?', (identity['id'],)
        ).fetchone() == ('11В', 'Профиль')
