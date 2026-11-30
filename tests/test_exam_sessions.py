from fastapi.testclient import TestClient
from test_scoring import setup


def session_payload(app, student, variant=None):
    now = app.time.time()
    return {
        'title': 'Пробник',
        'group_name': '10А',
        'student_ids': [student.get('/api/me').json()['id']],
        'variant_id': variant,
        'duration': 60,
        'starts_at': now - 60,
        'ends_at': now + 600,
    }


def test_session_lifecycle_and_monitor(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    outsider = TestClient(app.app)
    registered = outsider.post(
        '/api/register', json={'first_name': 'Другой', 'last_name': 'Ученик'}
    ).json()
    outsider.post(
        '/api/login', json={'last_name': 'Ученик', 'access_code': registered['access_code']}
    )
    task = teacher.get('/api/admin').json()['tasks'][12]['id']
    variant = teacher.post(
        '/api/admin/practice', json={'title': 'IP', 'duration': 30, 'task_ids': [task]}, headers=h
    ).json()['id']
    payload = session_payload(app, student, variant)
    assert student.post('/api/admin/exam-sessions', json=payload, headers=h).status_code == 403
    created = teacher.post('/api/admin/exam-sessions', json=payload, headers=h)
    assert created.status_code == 200
    sid = created.json()['id']
    start = f'/api/exam-sessions/{sid}/start'
    assert student.get('/api/my-exams').json()['sessions'] == []
    assert student.post(start, json={}, headers=h).status_code == 409
    assert outsider.post(start, json={}, headers=h).status_code == 404
    launch = teacher.post(f'/api/admin/exam-sessions/{sid}/launch', json={}, headers=h)
    assert launch.status_code == 200
    assert (tmp_path / 'backups' / launch.json()['backup']).is_file()
    assert student.get('/api/my-exams').json()['sessions'][0]['available']
    assert outsider.get('/api/my-sessions').json()['sessions'] == []
    started = student.post(start, json={}, headers=h)
    assert started.status_code == 200
    eid = started.json()['exam_id']
    assert student.post(start, json={}, headers=h).json()['exam_id'] == eid
    exam = student.get('/api/exam').json()
    assert exam['exam']['deadline'] == payload['ends_at']
    assert [a['pool'] for a in exam['answers']] == [13]
    heartbeat = f'/api/exams/{eid}/heartbeat'
    assert outsider.post(heartbeat, json={}, headers=h).status_code == 404
    assert student.post(heartbeat, json={}, headers=h).status_code == 200
    student.put('/api/answers/13', json={'text': '26'}, headers=h)
    monitor = f'/api/admin/exam-sessions/{sid}/monitor'
    assert student.get(monitor).status_code == 403
    row = teacher.get(monitor).json()['students'][0]
    assert (
        row['answered'] == 1
        and row['total'] == 1
        and row['last_saved']
        and row['online']
        and not row['closed']
    )
    assert (
        teacher.post(f'/api/admin/exam-sessions/{sid}/close', json={}, headers=h).status_code == 200
    )
    assert student.put('/api/answers/13', json={'text': 'bad'}, headers=h).status_code == 409
    assert teacher.get(monitor).json()['students'][0]['closed']
    assert student.post(heartbeat, json={}, headers=h).json()['closed']
    assert student.post(start, json={}, headers=h).json()['exam_id'] == eid
    assert (
        teacher.post(f'/api/admin/exam-sessions/{sid}/launch', json={}, headers=h).status_code
        == 409
    )


def test_random_session_windows_and_validation(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    payload = session_payload(app, student)
    assert (
        teacher.post(
            '/api/admin/exam-sessions', json=payload | {'ends_at': payload['starts_at']}, headers=h
        ).status_code
        == 400
    )
    sid = teacher.post(
        '/api/admin/exam-sessions', json=payload | {'starts_at': app.time.time() + 120}, headers=h
    ).json()['id']
    assert (
        teacher.post(f'/api/admin/exam-sessions/{sid}/launch', json={}, headers=h).status_code
        == 200
    )
    assert student.post(f'/api/exam-sessions/{sid}/start', json={}, headers=h).status_code == 409
    with app.db() as c:
        c.execute('UPDATE exam_sessions SET starts_at=? WHERE id=?', (app.time.time() - 1, sid))
    started = student.post(f'/api/exam-sessions/{sid}/start', json={}, headers=h)
    assert started.status_code == 200
    exam = student.get('/api/exam').json()
    assert len(exam['answers']) == 27
    tasks = {a['pool']: a['task_id'] for a in exam['answers']}
    with app.db() as c:
        assert c.execute(
            'SELECT 1 FROM linked_task_groups WHERE task19=? AND task20=? AND task21=?',
            (tasks[19], tasks[20], tasks[21]),
        ).fetchone()
    student.post('/api/finish', json={}, headers=h)
    # Deleting a work clears its session pointer without breaking the database.
    assert (
        teacher.delete('/api/admin/exams/' + str(started.json()['exam_id']), headers=h).status_code
        == 200
    )
    with app.db() as c:
        assert not c.execute('PRAGMA foreign_key_check').fetchall()
