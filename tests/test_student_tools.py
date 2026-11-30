from test_scoring import setup


def test_answer_revision_retry_and_bookmarks(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    initial = student.get('/api/exam').json()['answers'][0]
    assert initial['answer_revision'] == 0 and not initial['flagged']
    values = {'exam_id': eid, 'text': '2', 'base_revision': 0, 'request_id': 'first-offline-save'}
    first = student.put('/api/answers/1', json=values, headers=h)
    assert first.status_code == 200 and first.json()['answer_revision'] == 1
    # Retry after a lost acknowledgement is idempotent.
    repeated = student.put('/api/answers/1', json=values, headers=h)
    assert repeated.status_code == 200 and repeated.json()['answer_revision'] == 1
    changed = student.put(
        '/api/answers/1',
        json=values | {'text': '4', 'base_revision': 1, 'request_id': 'second-window'},
        headers=h,
    )
    assert changed.status_code == 200
    assert student.put('/api/answers/1', json=values, headers=h).status_code == 409
    assert student.get('/api/exam').json()['answers'][0]['text'] == '4'
    endpoint = f'/api/exams/{eid}/flags/1'
    assert teacher.put(endpoint, json={'flagged': True}, headers=h).status_code == 404
    assert student.put(endpoint, json={'flagged': True}).status_code == 403
    assert student.put(endpoint, json={'flagged': True}, headers=h).status_code == 200
    answer = student.get('/api/exam').json()['answers'][0]
    assert answer['flagged'] and answer['answer_revision'] == 2
    student.post('/api/finish', json={}, headers=h)
    assert (
        student.put('/api/answers/1', json=values | {'base_revision': 2}, headers=h).status_code
        == 409
    )
    assert student.put(endpoint, json={'flagged': False}, headers=h).status_code == 200
