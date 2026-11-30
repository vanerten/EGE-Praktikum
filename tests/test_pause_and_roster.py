import time
import sqlite3

from fastapi.testclient import TestClient

from test_scoring import setup
from backups import create_backup, validate_backup


def test_logout_pause_resume_and_old_settings(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    config = teacher.get('/api/admin/preferences').json()['config']['conduct']
    assert (
        teacher.put(
            '/api/admin/preferences/conduct', json=config | {'pause_on_logout': True}, headers=h
        ).status_code
        == 200
    )
    student.post('/api/start', json={}, headers=h)
    work = student.get('/api/exam').json()['exam']
    identity = student.get('/api/me').json()
    eid = work['id']
    other = TestClient(app.app)
    other.post(
        '/api/login',
        json={'last_name': identity['last_name'], 'access_code': identity['access_code']},
    )
    assert student.post('/api/logout', json={}, headers=h).status_code == 200
    assert other.get('/api/me').status_code == 401
    with app.db() as c:
        paused = dict(c.execute('SELECT * FROM exams WHERE id=?', (eid,)).fetchone())
        assert paused['paused_remaining'] > 0
        c.execute('UPDATE exams SET deadline=? WHERE id=?', (time.time() - 100, eid))
    student.post(
        '/api/login',
        json={'last_name': identity['last_name'], 'access_code': identity['access_code']},
    )
    listing = student.get('/api/my-exams').json()['exams'][0]
    assert not listing['closed'] and listing['status'] == 'Приостановлена'
    assert (
        teacher.post(f'/api/admin/exams/{eid}/resume', json={'minutes': 10}, headers=h).status_code
        == 200
    )
    paused['paused_remaining'] += 600
    app.init()
    archive = create_backup(tmp_path)
    validate_backup(archive, tmp_path / 'restored')
    with sqlite3.connect(tmp_path / 'restored' / 'exam.db') as c:
        assert (
            c.execute('SELECT paused_remaining FROM exams WHERE id=?', (eid,)).fetchone()[0]
            == paused['paused_remaining']
        )
    assert teacher.post(f'/api/admin/exams/{eid}/recheck', json={}, headers=h).status_code == 409
    assert student.get(f'/api/exam/check/1?exam_id={eid}').status_code == 409
    assert student.post('/api/start?new=true', json={}, headers=h).json()['exam_id'] == eid
    teacher_rows = teacher.get(f'/api/admin/lists/students/{identity["id"]}').json()['students'][0]
    assert (
        teacher_rows['completed_count'] == 0
        and teacher_rows['exams'][0]['status'] == 'Приостановлена'
    )
    assert (
        student.put(f'/api/answers/1?exam_id={eid}', json={'text': '2'}, headers=h).status_code
        == 409
    )
    assert teacher.post(f'/api/exams/{eid}/continue', json={}, headers=h).status_code == 404
    resumed = student.post(f'/api/exams/{eid}/continue', json={}, headers=h)
    assert resumed.status_code == 200
    after = student.get(f'/api/exam?exam_id={eid}').json()['exam']
    assert not after['closed'] and after['paused_remaining'] is None
    assert abs(after['remaining'] - paused['paused_remaining']) < 2
    deadline = after['deadline']
    student.post(f'/api/exams/{eid}/continue', json={}, headers=h)
    assert student.get(f'/api/exam?exam_id={eid}').json()['exam']['deadline'] == deadline


def test_pause_snapshot_expired_session_and_training_exclusions(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    config = teacher.get('/api/admin/preferences').json()['config']['conduct']
    # Existing works retain their original policy.
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    teacher.put(
        '/api/admin/preferences/conduct', json=config | {'pause_on_logout': True}, headers=h
    )
    identity = student.get('/api/me').json()
    student.post('/api/logout', json={}, headers=h)
    with app.db() as c:
        assert (
            c.execute('SELECT paused_remaining FROM exams WHERE id=?', (eid,)).fetchone()[0] is None
        )

    student.post(
        '/api/login',
        json={'last_name': identity['last_name'], 'access_code': identity['access_code']},
    )
    student.post(f'/api/finish?exam_id={eid}', json={}, headers=h)
    eid = student.post('/api/start?new=true', json={}, headers=h).json()['exam_id']
    with app.db() as c:
        c.execute('UPDATE exams SET deadline=? WHERE id=?', (time.time() - 1, eid))
    student.post('/api/logout', json={}, headers=h)
    with app.db() as c:
        assert (
            c.execute('SELECT paused_remaining FROM exams WHERE id=?', (eid,)).fetchone()[0] is None
        )
    student.post(
        '/api/login',
        json={'last_name': identity['last_name'], 'access_code': identity['access_code']},
    )
    eid = student.post('/api/start?new=true', json={}, headers=h).json()['exam_id']
    with app.db() as c:
        sid = c.execute(
            "INSERT INTO exam_sessions(title,group_name,duration,starts_at,ends_at,created) VALUES('Общая','11А',30,?,?,?)",
            (time.time() - 1, time.time() + 1800, time.time()),
        ).lastrowid
        c.execute('UPDATE exams SET session_id=? WHERE id=?', (sid, eid))
    student.post('/api/logout', json={}, headers=h)
    with app.db() as c:
        assert (
            c.execute('SELECT paused_remaining FROM exams WHERE id=?', (eid,)).fetchone()[0] is None
        )


def test_default_logout_does_not_pause(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    student.post('/api/start', json={}, headers=h)
    work = student.get('/api/exam').json()['exam']
    student.post('/api/logout', json={}, headers=h)
    with app.db() as c:
        row = c.execute('SELECT * FROM exams WHERE id=?', (work['id'],)).fetchone()
        assert row['paused_remaining'] is None and row['deadline'] == work['deadline']


def test_roster_preview_atomic_apply_duplicates_and_bulk(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    endpoint = '/api/admin/roster'
    values = {
        'csv': 'Фамилия;Имя;Класс;Подгруппа\nПетров;Иван;11А;1\nПетров;Иван;11А;1\nСидорова;Ольга;11А;2\n'
    }
    assert student.post(endpoint + '/preview', json=values, headers=h).status_code == 403
    preview = teacher.post(endpoint + '/preview', json=values, headers=h).json()
    assert [r['status'] for r in preview['rows']] == ['new', 'duplicate', 'new']
    apply = values | {'digest': preview['digest']}
    assert teacher.post(endpoint + '/import', json=apply).status_code == 403
    result = teacher.post(endpoint + '/import', json=apply, headers=h)
    assert result.status_code == 200, result.text
    created = result.json()['students']
    assert len(created) == 2 and all(len(s['access_code']) == 5 for s in created)
    assert teacher.post(endpoint + '/import', json=apply, headers=h).status_code == 409
    ids = [s['id'] for s in created]
    payload = {'student_ids': ids, 'action': 'placement', 'class_name': '11Б', 'subgroup': ''}
    assert (
        teacher.post(
            endpoint + '/bulk', json=payload | {'student_ids': ids + [999999]}, headers=h
        ).status_code
        == 404
    )
    assert (
        teacher.get(f'/api/admin/lists/students/{ids[0]}').json()['students'][0]['class_name']
        == '11А'
    )
    assert teacher.post(endpoint + '/bulk', json=payload, headers=h).status_code == 200
    login = TestClient(app.app)
    login.post(
        '/api/login',
        json={'last_name': created[0]['last_name'], 'access_code': created[0]['access_code']},
    )
    login.post('/api/start', json={}, headers=h)
    archive = {'student_ids': ids, 'action': 'archive', 'label': 'Выпуск'}
    archived = teacher.post(endpoint + '/bulk', json=archive, headers=h).json()
    assert archived['changed'] == 1 and archived['skipped'] == [ids[0]]
    assert (
        teacher.post(
            endpoint + '/bulk', json={'student_ids': ids, 'action': 'restore'}, headers=h
        ).json()['changed']
        == 2
    )
    assert login.get('/api/me').status_code == 200
    for invalid in ('Имя;Фамилия\nИван;Петров', 'Фамилия;Имя;Класс;Подгруппа\nПетров;;11А;1'):
        assert (
            teacher.post(endpoint + '/preview', json={'csv': invalid}, headers=h).status_code == 400
        )


def test_roster_stale_preview_and_invalid_csv_do_not_partially_import(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    endpoint = '/api/admin/roster'
    values = {'csv': 'Фамилия,Имя,Класс,Подгруппа\nИванова,Анна,,\nНовая,Ученица,10А,1'}
    preview = teacher.post(endpoint + '/preview', json=values, headers=h).json()
    assert preview['rows'][0]['status'] == 'existing'
    teacher.put(
        f'/api/admin/lists/students/{student.get("/api/me").json()["id"]}/placement',
        json={'class_name': '11А', 'subgroup': ''},
        headers=h,
    )
    assert (
        teacher.post(
            endpoint + '/import', json=values | {'digest': preview['digest']}, headers=h
        ).status_code
        == 409
    )
    assert teacher.get('/api/admin/lists/students').json()['total'] == 1
    for text in (
        'Фамилия;Имя;Класс;Подгруппа\nНовая;Ученица;10А;1\nПлохая;;10А;1',
        'Фамилия;Имя;Класс;Подгруппа\n' + 'Повтор;Имя;;\n' * 501,
    ):
        assert teacher.post(endpoint + '/preview', json={'csv': text}, headers=h).status_code == 400
    assert teacher.get('/api/admin/lists/students').json()['total'] == 1
