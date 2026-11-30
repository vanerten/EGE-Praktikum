from test_scoring import setup


def test_comments_publication_and_conflict(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    config = teacher.get('/api/admin/preferences').json()['config']['conduct']
    teacher.put('/api/admin/preferences/conduct', json=config | {'release': 'teacher'}, headers=h)
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    endpoint = f'/api/admin/feedback/exams/{eid}/comments/1'
    values = {'text': 'Проверьте порядок вычислений', 'base_revision': 0}
    assert student.put(endpoint, json=values, headers=h).status_code == 403
    assert teacher.put(endpoint, json=values).status_code == 403
    assert teacher.put(endpoint, json=values, headers=h).json()['revision'] == 1
    assert (
        teacher.put(endpoint, json=values | {'text': 'Другая правка'}, headers=h).status_code == 409
    )
    assert 'teacher_comment' not in student.get(f'/api/exam?exam_id={eid}').json()['answers'][0]
    student.post(f'/api/finish?exam_id={eid}', json={}, headers=h)
    assert 'teacher_comment' not in student.get(f'/api/exam?exam_id={eid}').json()['answers'][0]
    teacher.post(f'/api/admin/exams/{eid}/publication', json={'released': True}, headers=h)
    assert (
        student.get(f'/api/exam?exam_id={eid}').json()['answers'][0]['teacher_comment']
        == values['text']
    )
    assert (
        student.get(f'/api/exam/check-all?exam_id={eid}').json()['answers'][0]['teacher_comment']
        == values['text']
    )
    teacher.post(f'/api/admin/exams/{eid}/resume', json={'minutes': 10}, headers=h)
    assert 'teacher_comment' not in student.get(f'/api/exam?exam_id={eid}').json()['answers'][0]


def test_remedial_preview_assignment_retry_and_stale(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    # All other answers receive full manual credit; only task 1 needs practice.
    with app.db() as c:
        c.execute('UPDATE answers SET score=1 WHERE exam_id=?', (eid,))
        c.execute('UPDATE answers SET score=2 WHERE exam_id=? AND pool IN (26,27)', (eid,))
        c.execute('UPDATE answers SET score=0 WHERE exam_id=? AND pool=1', (eid,))
    new = teacher.post(
        '/api/admin/tasks',
        json={'pool': 1, 'title': 'Новое для разбора', 'body': 'Условие', 'topics': ['Сети']},
        headers=h,
    ).json()['id']
    student.post(f'/api/finish?exam_id={eid}', json={}, headers=h)
    base = f'/api/admin/feedback/exams/{eid}/practice'
    values = {'title': 'Исправляем ошибки', 'duration': 30}
    preview = teacher.post(base + '/preview', json=values, headers=h).json()
    assert [r['task_id'] for r in preview['rows']] == [new]
    assert preview['rows'][0]['repeat'] is False
    confirm = values | {'digest': preview['digest'], 'request_id': preview['request_id']}
    result = teacher.post(base + '/apply', json=confirm, headers=h)
    assert result.status_code == 200, result.text
    assert teacher.post(base + '/apply', json=confirm, headers=h).json() == result.json()
    assignments = student.get('/api/my-exams').json()['assignments']
    assert len(assignments) == 1 and assignments[0]['title'].endswith(values['title'])
    with app.db() as c:
        assert c.execute('SELECT COUNT(*) FROM exams').fetchone()[0] == 1
    stale = teacher.post(base + '/preview', json=values, headers=h).json()
    teacher.post(f'/api/admin/tasks/{stale["rows"][0]["task_id"]}/toggle', json={}, headers=h)
    assert (
        teacher.post(
            base + '/apply',
            json=values | {'digest': stale['digest'], 'request_id': stale['request_id']},
            headers=h,
        ).status_code
        == 409
    )


def full_credit(c, eid):
    c.execute('UPDATE answers SET score=1 WHERE exam_id=?', (eid,))
    c.execute('UPDATE answers SET score=2 WHERE exam_id=? AND pool IN (26,27)', (eid,))


def test_remedial_linked_group_and_missing(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    with app.db() as c:
        full_credit(c, eid)
        c.execute('UPDATE answers SET score=0 WHERE exam_id=? AND pool=19', (eid,))
    ids = [
        teacher.post(
            '/api/admin/tasks',
            json={'pool': pool, 'title': f'Новая игра {pool}', 'body': 'Игра', 'topics': ['Игра']},
            headers=h,
        ).json()['id']
        for pool in (19, 20, 21)
    ]
    group = teacher.post(
        '/api/admin/linked-groups', json={'title': 'Новая игра', 'task_ids': ids}, headers=h
    )
    assert group.status_code == 200
    student.post(f'/api/finish?exam_id={eid}', json={}, headers=h)
    base = f'/api/admin/feedback/exams/{eid}/practice'
    preview = teacher.post(base + '/preview', json={}, headers=h).json()
    assert [r['task_id'] for r in preview['rows']] == ids
    assert preview['failed_pools'] == [19] and preview['warnings']
    with app.db() as c:
        c.execute('UPDATE linked_task_groups SET enabled=0')
    missing = teacher.post(base + '/preview', json={}, headers=h).json()
    assert missing['rows'] == [] and missing['missing'] == [19]
    assert (
        teacher.post(
            base + '/apply',
            json={'digest': missing['digest'], 'request_id': missing['request_id']},
            headers=h,
        ).status_code
        == 400
    )


def test_topic_preference_pending_and_repeat_warning(tmp_path, monkeypatch):
    import json

    app, teacher, student, h = setup(tmp_path, monkeypatch)
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    with app.db() as c:
        full_credit(c, eid)
        c.execute('UPDATE answers SET score=0 WHERE exam_id=? AND pool=1', (eid,))
        c.execute('UPDATE answers SET score=NULL WHERE exam_id=? AND pool=2', (eid,))
        c.execute("UPDATE tasks SET expected='' WHERE pool=2")
        c.execute(
            'UPDATE tasks SET topics=? WHERE id=(SELECT task_id FROM answers WHERE exam_id=? AND pool=1)',
            (json.dumps(['Сети']), eid),
        )
    other = teacher.post(
        '/api/admin/tasks',
        json={'pool': 1, 'title': 'Другая тема', 'body': 'Условие', 'topics': ['Таблицы']},
        headers=h,
    ).json()['id']
    match = teacher.post(
        '/api/admin/tasks',
        json={'pool': 1, 'title': 'Нужная тема', 'body': 'Условие', 'topics': ['Сети']},
        headers=h,
    ).json()['id']
    student.post(f'/api/finish?exam_id={eid}', json={}, headers=h)
    base = f'/api/admin/feedback/exams/{eid}/practice'
    preview = teacher.post(base + '/preview', json={}, headers=h).json()
    assert preview['pending'] == [2] and preview['rows'][0]['task_id'] == match
    with app.db() as c:
        c.execute('UPDATE tasks SET enabled=0 WHERE id IN (?,?)', (other, match))
    repeated = teacher.post(base + '/preview', json={}, headers=h).json()
    assert repeated['rows'][0]['repeat'] and repeated['warnings']
    assert (
        teacher.put(
            f'/api/admin/feedback/exams/{eid}/comments/1',
            json={'text': 'x' * 5001, 'base_revision': 0},
            headers=h,
        ).status_code
        == 400
    )


def test_comment_visibility_hidden_review_training_and_backup(tmp_path, monkeypatch):
    import sqlite3
    from backups import create_backup, validate_backup
    from export_bank import export_bank

    app, teacher, student, h = setup(tmp_path, monkeypatch)
    config = teacher.get('/api/admin/preferences').json()['config']['conduct']
    teacher.put(
        '/api/admin/preferences/conduct',
        json=config | {'show_errors': False, 'show_reference': False},
        headers=h,
    )
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    text = 'Личный комментарий <script>пример</script>'
    teacher.put(
        f'/api/admin/feedback/exams/{eid}/comments/1',
        json={'text': text, 'base_revision': 0},
        headers=h,
    )
    student.post(f'/api/finish?exam_id={eid}', json={}, headers=h)
    assert 'teacher_comment' not in student.get(f'/api/exam?exam_id={eid}').json()['answers'][0]
    assert student.get(f'/api/exam/check-all?exam_id={eid}').status_code == 403
    training = student.post('/api/training/start', json={'pools': [13]}, headers=h).json()[
        'exam_id'
    ]
    teacher.put(
        f'/api/admin/feedback/exams/{training}/comments/13',
        json={'text': 'До завершения скрыт', 'base_revision': 0},
        headers=h,
    )
    assert 'teacher_comment' not in student.get(f'/api/exam/check/13?exam_id={training}').json()
    archive = create_backup(tmp_path)
    validate_backup(archive, tmp_path / 'restored')
    with sqlite3.connect(tmp_path / 'restored' / 'exam.db') as c:
        assert (
            c.execute(
                'SELECT teacher_comment FROM answers WHERE exam_id=? AND pool=1', (eid,)
            ).fetchone()[0]
            == text
        )
    target = export_bank(tmp_path, tmp_path / 'bank-only')
    with sqlite3.connect(target / 'exam.db') as c:
        assert c.execute('SELECT COUNT(*) FROM answers').fetchone()[0] == 0
        assert c.execute('SELECT COUNT(*) FROM feedback_practice_requests').fetchone()[0] == 0
