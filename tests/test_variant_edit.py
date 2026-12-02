from test_scoring import setup


def variant(teacher, h):
    tasks = [{'pool': n, 'title': f'Задание {n}', 'body': 'Условие'} for n in range(1, 28)]
    return teacher.post(
        '/api/admin/fixed-variants',
        json={'title': 'Пробный', 'duration': 60, 'tasks': tasks},
        headers=h,
    ).json()


def test_edit_unused_variant_and_retire(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    created = variant(teacher, h)
    row = teacher.get('/api/admin/fixed-variants').json()['variants'][0]
    values = {
        'title': 'Исправленный',
        'duration': 45,
        'task_ids': [t['id'] for t in row['tasks']],
        'revision': row.get('revision', 1),
    }
    endpoint = f'/api/admin/fixed-variants/{created["id"]}'
    assert student.put(endpoint, json=values, headers=h).status_code == 403
    assert teacher.put(endpoint, json=values).status_code == 403
    edited = teacher.put(endpoint, json=values, headers=h)
    assert edited.status_code == 200, edited.text
    assert (
        edited.json()['id'] == created['id']
        and edited.json()['variant_code'] == created['variant_code']
    )

    assert teacher.put(endpoint, json=values, headers=h).status_code == 409
    current = teacher.get('/api/admin/fixed-variants').json()['variants'][0]
    assert (
        teacher.request(
            'DELETE', endpoint, json={'revision': current['revision']}, headers=h
        ).status_code
        == 200
    )
    assert teacher.get('/api/admin/fixed-variants').json()['variants'] == []
    assert (
        student.post(
            '/api/fixed-variants/start', json={'variant_code': created['variant_code']}, headers=h
        ).status_code
        == 404
    )


def test_deleted_task_attachment_released_with_last_variant(tmp_path, monkeypatch):
    app, teacher, _, headers = setup(tmp_path, monkeypatch)
    created = variant(teacher, headers)
    row = teacher.get('/api/admin/fixed-variants').json()['variants'][0]
    task = row['tasks'][0]['id']
    attachment = teacher.post(
        f'/api/upload?task_id={task}', files={'file': ('data.txt', b'2')}, headers=headers
    ).json()['id']
    file_path = tmp_path / 'files' / attachment
    assert teacher.delete(f'/api/admin/tasks/{task}', headers=headers).status_code == 200
    assert file_path.exists()
    response = teacher.request(
        'DELETE',
        f'/api/admin/fixed-variants/{created["id"]}',
        json={'revision': row['revision']},
        headers=headers,
    )
    assert response.status_code == 200
    assert not file_path.exists()
    with app.db() as c:
        assert not c.execute('SELECT 1 FROM files WHERE id=?', (attachment,)).fetchone()


def test_edit_used_creates_revision_and_delete_keeps_work(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    created = variant(teacher, h)
    eid = student.post(
        '/api/fixed-variants/start', json={'variant_code': created['variant_code']}, headers=h
    ).json()['exam_id']
    before = student.get(f'/api/exam?exam_id={eid}').json()
    student.put('/api/answers/1', json={'exam_id': eid, 'text': 'Мой ответ'}, headers=h)
    row = teacher.get('/api/admin/fixed-variants').json()['variants'][0]
    replacement = teacher.post(
        '/api/admin/tasks', json={'pool': 1, 'title': 'Новое условие', 'body': 'Новое'}, headers=h
    ).json()['id']
    ids = [replacement] + [t['id'] for t in row['tasks'][1:]]
    result = teacher.put(
        f'/api/admin/fixed-variants/{row["id"]}',
        json={
            'title': 'Редакция',
            'duration': 30,
            'task_ids': ids,
            'revision': row.get('revision', 1),
        },
        headers=h,
    )
    assert result.status_code == 200, result.text
    assert result.json()['versioned'] and result.json()['variant_code'] != created['variant_code']
    after = student.get(f'/api/exam?exam_id={eid}').json()
    assert after['exam']['deadline'] == before['exam']['deadline']
    assert (
        after['answers'][0]['task_id'] == before['answers'][0]['task_id']
        and after['answers'][0]['text'] == 'Мой ответ'
    )
    old = next(
        v
        for v in teacher.get('/api/admin/fixed-variants').json()['variants']
        if v['id'] == created['id']
    )
    assert (
        teacher.request(
            'DELETE',
            f'/api/admin/fixed-variants/{old["id"]}',
            json={'revision': old['revision']},
            headers=h,
        ).status_code
        == 200
    )
    assert student.get(f'/api/exam?exam_id={eid}').status_code == 200
    assert (
        student.put(
            '/api/answers/1', json={'exam_id': eid, 'text': 'Продолжение'}, headers=h
        ).status_code
        == 200
    )


def test_pending_assignments_and_session_guard(tmp_path, monkeypatch):
    from test_exam_sessions import session_payload

    app, teacher, student, h = setup(tmp_path, monkeypatch)
    created = variant(teacher, h)
    uid = student.get('/api/me').json()['id']
    teacher.post(
        f'/api/admin/fixed-variants/{created["id"]}/assign', json={'student_ids': [uid]}, headers=h
    )
    assignment = student.get('/api/my-exams').json()['assignments'][0]
    row = teacher.get('/api/admin/fixed-variants').json()['variants'][0]
    result = teacher.put(
        f'/api/admin/fixed-variants/{row["id"]}',
        json={
            'title': 'Новая редакция',
            'duration': 30,
            'task_ids': [t['id'] for t in row['tasks']],
            'revision': row['revision'],
        },
        headers=h,
    ).json()
    assert result['versioned']
    assert student.get('/api/my-exams').json()['assignments'][0]['id'] == assignment['id']
    old = next(
        v
        for v in teacher.get('/api/admin/fixed-variants').json()['variants']
        if v['id'] == row['id']
    )
    assert (
        teacher.request(
            'DELETE',
            f'/api/admin/fixed-variants/{old["id"]}',
            json={'revision': old['revision']},
            headers=h,
        ).status_code
        == 200
    )
    assert student.get('/api/my-exams').json()['assignments'] == []
    assert (
        student.post(f'/api/assignments/{assignment["id"]}/start', json={}, headers=h).status_code
        == 404
    )
    sid = teacher.post(
        '/api/admin/exam-sessions', json=session_payload(app, student, result['id']), headers=h
    ).json()['id']
    delete = f'/api/admin/fixed-variants/{result["id"]}'
    assert teacher.request('DELETE', delete, json={'revision': 1}, headers=h).status_code == 409
    teacher.post(f'/api/admin/exam-sessions/{sid}/close', json={}, headers=h)
    assert teacher.request('DELETE', delete, json={'revision': 1}, headers=h).status_code == 200


def test_variant_validation_and_transfer_preserves_deleted(tmp_path, monkeypatch):
    from bank_transfer import export_zip, read_zip, import_zip

    app, teacher, student, h = setup(tmp_path, monkeypatch)
    variant(teacher, h)
    row = teacher.get('/api/admin/fixed-variants').json()['variants'][0]
    ids = [t['id'] for t in row['tasks']]
    endpoint = f'/api/admin/fixed-variants/{row["id"]}'
    values = {'title': 'Правка', 'duration': 40, 'task_ids': ids, 'revision': row['revision']}
    for invalid in ({'task_ids': ids[:-1]}, {'task_ids': ids[:-1] + [ids[0]]}, {'duration': -1}):
        assert teacher.put(endpoint, json=values | invalid, headers=h).status_code == 400
    other = teacher.post(
        '/api/admin/tasks', json={'pool': 20, 'title': 'Другая игра', 'body': 'Другое'}, headers=h
    ).json()['id']
    broken = ids.copy()
    broken[19] = other
    assert teacher.put(endpoint, json=values | {'task_ids': broken}, headers=h).status_code == 400
    assert (
        teacher.request('DELETE', endpoint, json={'revision': row['revision']}).status_code == 403
    )
    assert (
        student.request(
            'DELETE', endpoint, json={'revision': row['revision']}, headers=h
        ).status_code
        == 403
    )
    assert (
        teacher.request(
            'DELETE', endpoint, json={'revision': row['revision']}, headers=h
        ).status_code
        == 200
    )
    archive = tmp_path / 'bank.zip'
    export_zip(tmp_path, archive)
    document = read_zip(archive, app.task_values, app.answer_layout, app.validate_rules)
    assert document['fixed_variants'][0]['deleted'] == 1
    with app.db() as c:
        import_zip(c, archive, document, tmp_path, app.issue_variant_code)
    assert teacher.get('/api/admin/fixed-variants').json()['variants'] == []


def test_edit_partial_practice_and_keep_old_task(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    created = teacher.post(
        '/api/admin/practice',
        json={'title': 'Частичная', 'duration': 20, 'task_ids': [1, 2]},
        headers=h,
    ).json()
    teacher.delete('/api/admin/tasks/2', headers=h)
    row = teacher.get('/api/admin/fixed-variants').json()['variants'][0]
    edited = teacher.put(
        f'/api/admin/fixed-variants/{created["id"]}',
        json={
            'revision': row['revision'],
            'title': 'Частичная исправлена',
            'duration': 25,
            'task_ids': [2],
        },
        headers=h,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()['variant_code'] == created['variant_code']
    current = teacher.get('/api/admin/fixed-variants').json()['variants'][0]
    assert current['practice'] == 1 and [t['pool'] for t in current['tasks']] == [2]
