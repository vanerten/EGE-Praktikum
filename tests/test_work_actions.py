import time

from test_scoring import setup


def test_bulk_time_preview_apply_and_retry(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    with app.db() as c:
        deadline = c.execute('SELECT deadline FROM exams WHERE id=?', (eid,)).fetchone()[0]
        uid = student.get('/api/me').json()['id']
        paused = c.execute(
            'INSERT INTO exams(user_id,started,deadline,paused_remaining) VALUES(?,?,?,120)',
            (uid, time.time(), time.time() - 10),
        ).lastrowid
        finished = c.execute(
            'INSERT INTO exams(user_id,started,deadline,finished) VALUES(?,?,?,?)',
            (uid, time.time() - 20, time.time() - 10, time.time() - 10),
        ).lastrowid
    values = {'exam_ids': [eid, paused, finished, 999999], 'action': 'time', 'minutes': 10}
    base = '/api/admin/work-actions'
    assert student.post(base + '/preview', json=values, headers=h).status_code == 403
    assert teacher.post(base + '/preview', json=values).status_code == 403
    preview = teacher.post(base + '/preview', json=values, headers=h).json()
    assert len(preview['rows']) == 3 and preview['missing'] == [999999]
    assert preview['eligible'] == 3
    confirmed = values | {'digest': preview['digest']}
    assert teacher.post(base + '/apply', json=confirmed, headers=h).json()['changed'] == 3
    assert teacher.post(base + '/apply', json=confirmed, headers=h).status_code == 409
    assert '№999999' not in teacher.get('/api/admin/audit').json()['events'][0]['target']
    with app.db() as c:
        assert (
            c.execute('SELECT deadline FROM exams WHERE id=?', (eid,)).fetchone()[0]
            == deadline + 600
        )
        assert (
            c.execute('SELECT paused_remaining FROM exams WHERE id=?', (paused,)).fetchone()[0]
            == 720
        )
        row = c.execute('SELECT * FROM exams WHERE id=?', (finished,)).fetchone()
        assert row['finished'] is None and row['resume_count'] == 1
    assert student.get(f'/api/exam?exam_id={eid}').json()['answers'][0]['text'] == ''


def test_bulk_publication_and_stale_confirmation(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    config = teacher.get('/api/admin/preferences').json()['config']['conduct']
    teacher.put('/api/admin/preferences/conduct', json=config | {'release': 'teacher'}, headers=h)
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    base = '/api/admin/work-actions'
    values = {'exam_ids': [eid], 'action': 'publish'}
    before = teacher.post(base + '/preview', json=values, headers=h).json()
    assert before['eligible'] == 0
    student.post(f'/api/finish?exam_id={eid}', json={}, headers=h)
    assert (
        teacher.post(
            base + '/apply', json=values | {'digest': before['digest']}, headers=h
        ).status_code
        == 409
    )
    preview = teacher.post(base + '/preview', json=values, headers=h).json()
    assert preview['eligible'] == 1
    assert student.get('/api/my-exams').json()['exams'][0]['results_available'] is False
    assert (
        teacher.post(
            base + '/apply', json=values | {'digest': preview['digest']}, headers=h
        ).json()['changed']
        == 1
    )
    assert student.get('/api/my-exams').json()['exams'][0]['results_available'] is True
    again = teacher.post(base + '/preview', json=values, headers=h).json()
    assert again['eligible'] == 0
    for invalid in (
        {'exam_ids': [], 'action': 'publish'},
        {'exam_ids': [True], 'action': 'publish'},
        {'exam_ids': [eid, eid], 'action': 'publish'},
        {'exam_ids': [eid], 'action': 'time', 'minutes': 0},
    ):
        assert teacher.post(base + '/preview', json=invalid, headers=h).status_code == 400


def test_bulk_time_rollback_and_training_skip(tmp_path, monkeypatch):
    import pytest
    import routes_work_actions

    app, teacher, student, h = setup(tmp_path, monkeypatch)
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    training = student.post('/api/training/start', json={'pools': [13]}, headers=h).json()[
        'exam_id'
    ]
    with app.db() as c:
        original = dict(c.execute('SELECT * FROM exams WHERE id=?', (eid,)).fetchone())
        other = c.execute(
            'INSERT INTO exams(user_id,started,deadline) VALUES(?,?,?)',
            (original['user_id'], time.time(), time.time() + 1000),
        ).lastrowid
    base = '/api/admin/work-actions'
    values = {'exam_ids': [eid, other, training], 'action': 'time', 'minutes': 5}
    preview = teacher.post(base + '/preview', json=values, headers=h).json()
    assert preview['eligible'] == 2 and not preview['rows'][2]['eligible']
    actual_extend = routes_work_actions.extend

    def fail_second(c, exam, minutes, now):
        if exam['id'] == other:
            raise RuntimeError('Test rollback')
        return actual_extend(c, exam, minutes, now)

    monkeypatch.setattr(routes_work_actions, 'extend', fail_second)
    with pytest.raises(RuntimeError, match='Test rollback'):
        teacher.post(base + '/apply', json=values | {'digest': preview['digest']}, headers=h)
    with app.db() as c:
        assert (
            c.execute('SELECT deadline FROM exams WHERE id=?', (eid,)).fetchone()[0]
            == original['deadline']
        )
    monkeypatch.setattr(routes_work_actions, 'extend', actual_extend)
    assert teacher.post(
        base + '/apply', json=values | {'digest': preview['digest']}, headers=h
    ).json()['skipped'] == [training]


def test_publication_keeps_visibility_rules_and_deleted_preview_is_stale(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    config = teacher.get('/api/admin/preferences').json()['config']['conduct']
    teacher.put(
        '/api/admin/preferences/conduct',
        json=config
        | {
            'release': 'teacher',
            'show_score': False,
            'show_errors': False,
            'show_reference': False,
        },
        headers=h,
    )
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    student.post(f'/api/finish?exam_id={eid}', json={}, headers=h)
    base = '/api/admin/work-actions'
    values = {'exam_ids': [eid], 'action': 'publish'}
    preview = teacher.post(base + '/preview', json=values, headers=h).json()
    assert (
        teacher.post(
            base + '/apply', json=values | {'digest': preview['digest']}, headers=h
        ).status_code
        == 200
    )
    work = student.get('/api/my-exams').json()['exams'][0]
    assert work['results_available'] and 'scoring' not in work and 'correct' not in work
    assert student.get(f'/api/exam/check-all?exam_id={eid}').status_code == 403
    values = {'exam_ids': [eid], 'action': 'time', 'minutes': 5}
    preview = teacher.post(base + '/preview', json=values, headers=h).json()
    teacher.delete(f'/api/admin/exams/{eid}', headers=h)
    assert (
        teacher.post(
            base + '/apply', json=values | {'digest': preview['digest']}, headers=h
        ).status_code
        == 409
    )
