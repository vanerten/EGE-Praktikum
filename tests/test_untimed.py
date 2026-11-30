from test_scoring import setup


def test_untimed_practice_resume_and_finish(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    created = teacher.post(
        '/api/admin/practice',
        json={
            'title': 'Без таймера',
            'duration': 0,
            'task_ids': [13],
        },
        headers=h,
    )
    assert created.status_code == 200, created.text
    code = created.json()['variant_code']
    conduct = teacher.get('/api/admin/preferences').json()['config']['conduct']
    assert (
        teacher.put(
            '/api/admin/preferences/conduct', json=conduct | {'pause_on_logout': True}, headers=h
        ).status_code
        == 200
    )
    start = student.post('/api/fixed-variants/start', json={'variant_code': code}, headers=h)
    assert start.status_code == 200, start.text
    eid = start.json()['exam_id']
    assert student.get('/api/exam').json()['exam']['deadline'] == -1
    assert student.put('/api/answers/13', json={'text': '26'}, headers=h).status_code == 200
    assert student.get(f'/api/exam/check-all?exam_id={eid}').status_code == 409
    student_info = student.get('/api/me').json()
    student.post('/api/logout', json={}, headers=h)
    student.post(
        '/api/login',
        json={'last_name': student_info['last_name'], 'access_code': student_info['access_code']},
    )
    assert student.get('/api/my-exams').json()['exams'][0]['closed'] is False
    assert student.get('/api/exam').json()['answers'][0]['text'] == '26'
    assert student.get('/api/exam').json()['exam']['paused_remaining'] is None
    from exam_clock import closed

    assert not closed(student.get('/api/exam').json()['exam'], now=10**12)
    preview = teacher.post(
        '/api/admin/work-actions/preview',
        json={'exam_ids': [eid], 'action': 'time', 'minutes': 30},
        headers=h,
    )
    assert preview.json()['eligible'] == 0
    assert student.post('/api/start', json={}, headers=h).json()['exam_id'] == eid
    assert teacher.get('/api/admin/analytics').json()['attempts'] == 0
    assert student.post('/api/finish', json={}, headers=h).status_code == 200
    exam = student.get(f'/api/exam?exam_id={eid}').json()['exam']
    assert exam['closed'] is True and exam['finished'] > 0
    assert (
        student.put('/api/answers/13', json={'text': '27', 'exam_id': eid}, headers=h).status_code
        == 409
    )
    assert student.get(f'/api/exam/check-all?exam_id={eid}').status_code == 200
    assert teacher.get('/api/admin/analytics').json()['attempts'] == 1
    assert (
        teacher.post(f'/api/admin/exams/{eid}/resume', json={'minutes': 30}, headers=h).status_code
        == 200
    )
    assert student.get(f'/api/exam?exam_id={eid}').json()['exam']['closed'] is False
    assert student.get(f'/api/exam?exam_id={eid}').json()['exam']['deadline'] == -1


def test_untimed_fixed_edit_and_bank_transfer(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    ids = [t['id'] for t in teacher.get('/api/admin').json()['tasks']]
    created = teacher.post(
        '/api/admin/fixed-variants',
        json={
            'title': 'Полный без таймера',
            'duration': 0,
            'task_ids': ids,
        },
        headers=h,
    )
    assert created.status_code == 200, created.text
    variant = created.json()
    started = student.post(
        '/api/fixed-variants/start', json={'variant_code': variant['variant_code']}, headers=h
    )
    assert started.status_code == 200
    eid = started.json()['exam_id']
    assert student.get('/api/exam').json()['exam']['deadline'] == -1
    edited = teacher.put(
        f'/api/admin/fixed-variants/{variant["id"]}',
        json={
            'revision': 1,
            'title': 'С таймером',
            'duration': 60,
            'task_ids': ids,
        },
        headers=h,
    )
    assert edited.status_code == 200 and edited.json()['versioned']
    assert student.get(f'/api/exam?exam_id={eid}').json()['exam']['deadline'] == -1
    archive = teacher.get('/api/admin/bank/export')
    assert archive.status_code == 200
    imported = teacher.post(
        '/api/admin/bank/import', files={'file': ('bank.zip', archive.content)}, headers=h
    )
    assert imported.status_code == 200, imported.text
    variants = teacher.get('/api/admin/fixed-variants').json()['variants']
    assert sum(v['duration'] == 0 for v in variants) == 2
    html = teacher.get(f'/api/admin/print/variant/{variant["id"]}').text
    assert 'Без ограничения времени' in html


def test_session_keeps_own_timer_for_untimed_variant(tmp_path, monkeypatch):
    from test_exam_sessions import session_payload

    app, teacher, student, h = setup(tmp_path, monkeypatch)
    variant = teacher.post(
        '/api/admin/practice',
        json={
            'title': 'Без таймера',
            'duration': 0,
            'task_ids': [13],
        },
        headers=h,
    ).json()['id']
    payload = session_payload(app, student, variant)
    session = teacher.post('/api/admin/exam-sessions', json=payload, headers=h).json()['id']
    assert (
        teacher.post(f'/api/admin/exam-sessions/{session}/launch', json={}, headers=h).status_code
        == 200
    )
    assert (
        student.post(f'/api/exam-sessions/{session}/start', json={}, headers=h).status_code == 200
    )
    exam = student.get('/api/exam').json()['exam']
    assert exam['deadline'] == payload['ends_at'] and exam['remaining'] > 0
