import json

import pytest

from test_scoring import setup


def test_print_forms_permissions_and_no_reference_in_student_forms(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    secret = 'REFERENCE_SECRET_729'
    task = teacher.post(
        '/api/admin/tasks',
        json={
            'pool': 1,
            'title': 'Печатное задание',
            'body': 'A={a_{0}, a_{1}} <script>bad()</script>',
            'expected': f'{secret} 2 3 4',
            'answer_rows': 2,
            'answer_cols': 2,
        },
        headers=h,
    ).json()['id']
    variant = teacher.post(
        '/api/admin/practice',
        json={'title': 'Печать', 'duration': 20, 'task_ids': [task]},
        headers=h,
    ).json()['id']
    base = f'/api/admin/print/variant/{variant}'
    assert student.get(base).status_code == 403
    for kind in ('tasks', 'answers'):
        response = teacher.get(base, params={'kind': kind})
        assert response.status_code == 200 and 'text/html' in response.headers['content-type']
        assert secret not in response.text and '<script>bad()' not in response.text
    reference = teacher.get(base, params={'kind': 'reference'})
    assert secret in reference.text and 'ТОЛЬКО ДЛЯ УЧИТЕЛЯ' in reference.text
    assert teacher.get('/api/admin/print/report').status_code == 200
    assert teacher.get('/api/admin/print/report?day=20261123').status_code == 422
    assert teacher.get('/api/admin/audit?category=archive').status_code == 200
    assert teacher.get('/api/admin/audit?category=unknown').status_code == 422


def test_audit_commits_only_teacher_changes_without_secrets(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    endpoint = '/api/admin/audit'
    assert student.get(endpoint).status_code == 403
    initial = teacher.get(endpoint).json()['total']
    student.post('/api/start', json={}, headers=h)
    student.put('/api/answers/1', json={'text': 'STUDENT_PRIVATE'}, headers=h)
    assert teacher.get(endpoint).json()['total'] == initial
    teacher.post(
        '/api/admin/tasks',
        json={'pool': 1, 'title': 'Создано', 'body': 'BODY_PRIVATE', 'expected': 'ANSWER_PRIVATE'},
        headers=h,
    )
    rows = teacher.get(endpoint).json()
    assert rows['total'] == initial + 1 and rows['events'][0]['category'] == 'tasks'
    uid = student.get('/api/me').json()['id']
    code = teacher.post(f'/api/admin/students/{uid}/access-code', json={}, headers=h).json()[
        'access_code'
    ]
    text = json.dumps(
        [
            {key: row[key] for key in ('teacher_name', 'category', 'action', 'target')}
            for row in teacher.get(endpoint).json()['events']
        ],
        ensure_ascii=False,
    )
    assert all(
        secret not in text
        for secret in (code, 'BODY_PRIVATE', 'ANSWER_PRIVATE', 'STUDENT_PRIVATE', 'Teacher123!')
    )
    count = teacher.get(endpoint).json()['total']
    assert (
        teacher.post(
            '/api/admin/tasks', json={'pool': 99, 'title': 'Bad', 'body': 'x'}, headers=h
        ).status_code
        == 400
    )
    assert teacher.get(endpoint).json()['total'] == count
    # Use an authenticated request context but force the teacher operation to roll back.
    original = app.task_values

    def fail(values):
        with app.db() as c:
            c.execute('UPDATE settings SET duration=duration+1')
            raise RuntimeError('Test rollback')

    monkeypatch.setattr(app, 'task_values', fail)
    with pytest.raises(RuntimeError, match='Test rollback'):
        teacher.post('/api/admin/tasks', json={'pool': 1, 'title': 'x', 'body': 'x'}, headers=h)
    monkeypatch.setattr(app, 'task_values', original)
    assert teacher.get(endpoint).json()['total'] == count


def test_print_exam_uses_frozen_tasks_and_blank_answer_sheet(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    task = teacher.post(
        '/api/admin/tasks',
        json={
            'pool': 1,
            'title': 'Старое условие',
            'body': 'OLD_CONDITION',
            'expected': 'REFERENCE_ONLY',
        },
        headers=h,
    ).json()['id']
    variant = teacher.post(
        '/api/admin/practice', json={'title': 'Лист', 'duration': 20, 'task_ids': [task]}, headers=h
    ).json()
    eid = student.post(
        '/api/fixed-variants/start', json={'variant_code': variant['variant_code']}, headers=h
    ).json()['exam_id']
    student.put(
        '/api/answers/1', json={'exam_id': eid, 'text': 'PRIVATE_STUDENT_ANSWER'}, headers=h
    )
    teacher.put(
        f'/api/admin/tasks/{task}',
        json={
            'pool': 1,
            'title': 'Новое условие',
            'body': 'NEW_CONDITION',
            'expected': 'NEW_REFERENCE',
        },
        headers=h,
    )
    printed = teacher.get(f'/api/admin/print/exam/{eid}').text
    assert 'OLD_CONDITION' in printed and 'NEW_CONDITION' not in printed
    blank = teacher.get(f'/api/admin/print/exam/{eid}?kind=answers').text
    assert 'PRIVATE_STUDENT_ANSWER' not in blank and 'REFERENCE_ONLY' not in blank
    assert student.get('/api/admin/print/report').status_code == 403
    assert teacher.get(f'/api/admin/print/exam/{eid}?kind=unknown').status_code == 422


def test_audit_concurrent_student_request_dates_and_pagination(tmp_path, monkeypatch):
    import datetime
    from concurrent.futures import ThreadPoolExecutor

    app, teacher, student, h = setup(tmp_path, monkeypatch)
    student.post('/api/start', json={}, headers=h)
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [
            pool.submit(
                teacher.post,
                '/api/admin/tasks',
                json={'pool': 1, 'title': f'Task {n}', 'body': 'Private'},
                headers=h,
            )
            for n in range(2)
        ]
        futures.append(
            pool.submit(student.put, '/api/answers/1', json={'text': 'PRIVATE'}, headers=h)
        )
        assert all(future.result().status_code == 200 for future in futures)
    data = teacher.get(
        '/api/admin/audit', params={'category': 'tasks', 'page_size': 1, 'page': 999}
    ).json()
    assert data['total'] == 2 and data['page'] == 2 and len(data['events']) == 1
    assert teacher.get('/api/admin/audit').json()['total'] == 2
    day = datetime.datetime.fromtimestamp(
        data['events'][0]['created'], datetime.timezone(datetime.timedelta(hours=3))
    ).date()
    assert (
        teacher.get('/api/admin/audit', params={'date_from': str(day), 'date_to': str(day)}).json()[
            'total'
        ]
        == 2
    )
    assert (
        teacher.get(
            '/api/admin/audit', params={'date_from': str(day + datetime.timedelta(days=1))}
        ).json()['total']
        == 0
    )
    assert teacher.get('/api/admin/audit', params={'date_from': '2026-99-99'}).status_code == 422


def test_audit_profile_secrets_and_backup_content_transfer(tmp_path, monkeypatch):
    import sqlite3
    from backups import create_backup, validate_backup
    from export_bank import export_bank

    app, teacher, student, h = setup(tmp_path, monkeypatch)
    response = teacher.post(
        '/api/admin/profile',
        json={'login': 'PRIVATE_LOGIN', 'old': 'Teacher123!', 'new': 'PrivatePassword999!'},
        headers=h,
    )
    assert response.status_code == 200
    data = teacher.get('/api/admin/audit').json()
    assert data['total'] == 1
    encoded = json.dumps(data, ensure_ascii=False)
    assert 'PRIVATE_LOGIN' not in encoded and 'PrivatePassword999!' not in encoded
    archive = create_backup(tmp_path)
    validate_backup(archive, tmp_path / 'restored')
    with sqlite3.connect(tmp_path / 'restored' / 'exam.db') as c:
        assert c.execute('SELECT COUNT(*) FROM teacher_audit').fetchone()[0] == 1
    target = export_bank(tmp_path, tmp_path / 'content-only')
    with sqlite3.connect(target / 'exam.db') as c:
        assert c.execute('SELECT COUNT(*) FROM teacher_audit').fetchone()[0] == 0
