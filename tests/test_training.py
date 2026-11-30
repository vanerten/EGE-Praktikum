from fastapi.testclient import TestClient
from test_scoring import setup


def test_training_without_timer_and_early_check(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    assert student.post('/api/training/start', json={'pools': []}, headers=h).status_code == 400
    assert teacher.post('/api/training/start', json={'pools': [13]}, headers=h).status_code == 403
    started = student.post('/api/training/start', json={'pools': [13, 23]}, headers=h)
    assert started.status_code == 200
    eid = started.json()['exam_id']
    with app.db() as c:
        c.execute('UPDATE exams SET deadline=? WHERE id=?', (app.time.time() - 60, eid))
    exam = student.get('/api/exam?exam_id=' + str(eid)).json()
    assert exam['exam']['mode'] == 'training' and not exam['exam']['closed']
    assert [a['pool'] for a in exam['answers']] == [13, 23]
    assert (
        student.put('/api/answers/13', json={'exam_id': eid, 'text': '26'}, headers=h).status_code
        == 200
    )
    checked = student.get('/api/exam/check/13?exam_id=' + str(eid))
    assert checked.json()['check_result'] == 'correct'
    assert (
        student.get('/api/exam?exam_id=' + str(eid)).json()['answers'][0]['check_result']
        == 'correct'
    )
    student.put('/api/answers/13', json={'exam_id': eid, 'text': 'wrong'}, headers=h)
    assert 'check_result' not in student.get('/api/exam?exam_id=' + str(eid)).json()['answers'][0]
    assert len(student.get('/api/exam/check-all?exam_id=' + str(eid)).json()['answers']) == 2
    # A training work does not block an ordinary exam or expose its answers.
    other = student.post('/api/start?new=true', json={}, headers=h).json()['exam_id']
    assert other != eid
    assert student.get('/api/exam/check/1?exam_id=' + str(other)).status_code == 409
    assert teacher.get('/api/admin/analytics?include_running=true').json()['attempts'] == 1
    assert (
        teacher.get('/api/admin/analytics?mode=training&include_running=true').json()['attempts']
        == 1
    )
    assert teacher.get('/api/admin/analytics?mode=training').json()['attempts'] == 0
    student.post('/api/finish?exam_id=' + str(eid), json={}, headers=h)
    summary = teacher.get('/api/admin/analytics?mode=training').json()['rows'][0]['scoring']
    assert summary['test'] is None and summary['maximum'] == 2
    assert (
        student.put('/api/answers/13', json={'exam_id': eid, 'text': '26'}, headers=h).status_code
        == 409
    )
    stranger = TestClient(app.app)
    assert stranger.get('/api/exam/check/13?exam_id=' + str(eid)).status_code == 401
