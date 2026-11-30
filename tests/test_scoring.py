import importlib
from fastapi.testclient import TestClient


def setup(tmp_path, monkeypatch):
    monkeypatch.setenv('EGE_DATA', str(tmp_path))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    teacher, student = TestClient(app.app), TestClient(app.app)
    teacher.post('/api/login', json={'login': 'teacher', 'password': 'Teacher123!'})
    registered = student.post(
        '/api/register', json={'first_name': 'Анна', 'last_name': 'Иванова'}
    ).json()
    student.post(
        '/api/login', json={'last_name': 'Иванова', 'access_code': registered['access_code']}
    )
    return app, teacher, student, {'X-Requested-With': 'EGE'}


def test_teacher_profile(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    endpoint = '/api/admin/profile'
    values = {'login': 'new_teacher', 'old': 'Teacher123!', 'new': ''}
    assert student.post(endpoint, json=values, headers=h).status_code == 403
    assert teacher.post(endpoint, json=values).status_code == 403
    assert teacher.post(endpoint, json=values | {'old': 'wrong'}, headers=h).status_code == 400
    assert teacher.post(endpoint, json=values | {'new': 'short'}, headers=h).status_code == 400
    assert teacher.post(endpoint, json=values, headers=h).status_code == 200
    assert teacher.get('/api/me').json()['login'] == 'new_teacher'
    assert (
        teacher.post(endpoint, json=values | {'new': 'Changed123!'}, headers=h).status_code == 200
    )
    teacher.post('/api/logout', json={}, headers=h)
    assert (
        teacher.post('/api/login', json={'login': 'teacher', 'password': 'Teacher123!'}).status_code
        == 401
    )
    assert (
        teacher.post(
            '/api/login', json={'login': 'new_teacher', 'password': 'Changed123!'}
        ).status_code
        == 200
    )


def test_scoring_configuration_and_results(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    config = teacher.get('/api/admin').json()['scoring']
    assert sum(t['points'] for t in config['tasks']) == 29
    assert config['scale'][6] == 40 and config['scale'][21] == 80 and config['scale'][29] == 100
    assert student.post('/api/admin/scoring', json=config, headers=h).status_code == 403
    assert (
        teacher.post('/api/admin/scoring', json=config | {'scale': [0]}, headers=h).status_code
        == 400
    )
    assert teacher.get('/api/admin').json()['scoring'] == config
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    student.put('/api/answers/1', json={'text': '2'}, headers=h)
    assert teacher.get(f'/api/admin/results/{eid}').json()['scoring']['test'] is None
    student.post('/api/finish', json={}, headers=h)
    result = teacher.get(f'/api/admin/results/{eid}').json()
    assert result['answers'][0]['awarded_score'] == 1
    assert result['answers'][0]['score_source'] == 'auto'
    assert result['scoring']['pending'] == 2 and result['scoring']['test'] is None
    listed = next(e for e in teacher.get('/api/admin').json()['exams'] if e['id'] == eid)
    assert listed['closed'] and listed['scoring'] == result['scoring']
    for pool in (26, 27):
        assert (
            teacher.post(
                f'/api/admin/results/{eid}/{pool}', json={'score': 1}, headers=h
            ).status_code
            == 200
        )
    result = teacher.get(f'/api/admin/results/{eid}').json()
    assert result['scoring'] == {
        'primary': 3,
        'maximum': 29,
        'test': 20,
        'pending': 0,
        'complete': True,
    }
    assert student.get('/api/my-exams').json()['exams'][0]['scoring'] == result['scoring']
    assert (
        next(e for e in teacher.get('/api/admin').json()['exams'] if e['id'] == eid)['scoring']
        == result['scoring']
    )
    assert (
        teacher.post(f'/api/admin/results/{eid}/1', json={'score': 2}, headers=h).status_code == 400
    )
    assert (
        teacher.post(f'/api/admin/results/{eid}/1', json={'score': 0.5}, headers=h).status_code
        == 400
    )
    config['tasks'][0]['mode'] = 'manual'
    assert teacher.post('/api/admin/scoring', json=config, headers=h).status_code == 200
    # Existing attempts retain their snapshot until an explicit, previewed recalculation.
    assert teacher.get(f'/api/admin/results/{eid}').json()['scoring']['pending'] == 0
    preview = teacher.post(
        '/api/admin/scoring/recalculate/preview', json={'exam_ids': [eid]}, headers=h
    ).json()
    assert (
        teacher.post(
            '/api/admin/scoring/recalculate/apply',
            json={'exam_ids': [eid], 'digest': preview['digest']},
            headers=h,
        ).status_code
        == 200
    )
    assert teacher.get(f'/api/admin/results/{eid}').json()['scoring']['pending'] == 1
    assert (
        teacher.post(f'/api/admin/results/{eid}/1', json={'score': 0}, headers=h).status_code == 200
    )
    assert teacher.get(f'/api/admin/results/{eid}').json()['scoring']['test'] == 14
    importlib.reload(app)
    assert teacher.get('/api/admin').json()['scoring'] == config


def test_missing_reference_code_output_and_scale_validation():
    import scoring

    config = scoring.default_scoring()
    # Checked code uses the program output; absent reference needs manual grading.
    import app

    answers = [
        app.checked_answer(
            {
                'pool': 1,
                'kind': 'code',
                'text': 'print(42)',
                'program_output': '42\n',
                'expected': '42',
                'score': None,
            }
        ),
        app.checked_answer(
            {
                'pool': 2,
                'kind': 'text',
                'text': '',
                'program_output': '',
                'expected': '',
                'score': None,
            }
        ),
    ]
    result = scoring.evaluate(answers, config)
    assert answers[0]['awarded_score'] == 1 and answers[1]['awarded_score'] is None
    assert result['pending'] == 1 and result['test'] is None
    import pytest
    from fastapi import HTTPException

    for bad in (
        config | {'scale': list(reversed(config['scale']))},
        config | {'scale': [True] * 30},
        config | {'tasks': []},
    ):
        with pytest.raises(HTTPException):
            scoring.validate_scoring(bad)


def test_recheck_uses_latest_reference(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    task = student.get('/api/exam').json()['answers'][0]
    endpoint = f'/api/admin/exams/{eid}/recheck'
    assert student.post(endpoint, json={}, headers=h).status_code == 403
    assert teacher.post(endpoint, json={}).status_code == 403
    assert teacher.post(endpoint, json={}, headers=h).status_code == 409
    student.put('/api/answers/1', json={'text': '5'}, headers=h)
    student.post('/api/finish', json={}, headers=h)
    teacher.post(f'/api/admin/results/{eid}/1', json={'score': 1}, headers=h)
    teacher.post(f'/api/admin/results/{eid}/26', json={'score': 1}, headers=h)
    original = next(
        t for t in teacher.get('/api/admin').json()['tasks'] if t['id'] == task['task_id']
    )
    edited = teacher.put(
        '/api/admin/tasks/' + str(original['id']), json=original | {'expected': '5'}, headers=h
    )
    assert edited.status_code == 200
    latest = edited.json()['id']
    assert teacher.post(endpoint, json={}, headers=h).status_code == 200
    result = teacher.get(f'/api/admin/results/{eid}').json()
    assert result['answers'][0]['expected'] == '5'
    assert result['answers'][0]['awarded_score'] == 1 and result['answers'][0]['score'] is None
    assert result['answers'][25]['score'] == 1
    assert result['answers'][0]['task_id'] == original['id']
    assert student.get('/api/exam/check/1').json() == {'check_result': 'correct', 'expected': '5'}
    teacher.put(f'/api/admin/tasks/{latest}/expected', json={'expected': '9'}, headers=h)
    teacher.post(endpoint, json={}, headers=h)
    result = teacher.get(f'/api/admin/results/{eid}').json()
    assert result['answers'][0]['expected'] == '9' and result['answers'][0]['awarded_score'] == 0
    assert student.get('/api/my-exams').json()['exams'][0]['incorrect_pools'] == [1]
    assert teacher.post('/api/admin/exams/999999/recheck', json={}, headers=h).status_code == 404


def test_exam_notes(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    endpoint = f'/api/notes/{eid}'
    assert student.get(endpoint).json() == {'text': '', 'drawing': ''}
    values = {'text': 'Черновик 2⁴', 'drawing': 'data:image/png;base64,iVBORw0KGgo='}
    assert student.put(endpoint, json=values).status_code == 403
    assert teacher.get(endpoint).status_code == 404
    assert student.put(endpoint, json=values, headers=h).status_code == 200
    assert student.get(endpoint).json() == values
    assert (
        student.put(endpoint, json=values | {'drawing': 'javascript:bad'}, headers=h).status_code
        == 400
    )
    assert student.put(endpoint, json=values | {'text': 'x' * 200001}, headers=h).status_code == 400
    assert student.get(endpoint).json() == values
    student.post('/api/finish', json={}, headers=h)
    importlib.reload(app)
    assert student.get(endpoint).json() == values
    assert teacher.delete(f'/api/admin/exams/{eid}', headers=h).status_code == 200
    assert student.get(endpoint).status_code == 404
    with app.db() as c:
        assert c.execute('SELECT COUNT(*) FROM exam_notes').fetchone()[0] == 0


def test_table_answer(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    task = teacher.get('/api/admin').json()['tasks'][0]
    task.update(answer_rows=2, answer_cols=2, expected='1 2\n3 4')
    assert (
        teacher.put('/api/admin/tasks/' + str(task['id']), json=task, headers=h).status_code == 200
    )
    student.post('/api/start', json={}, headers=h)
    answer = student.get('/api/exam').json()['answers'][0]
    assert (answer['answer_rows'], answer['answer_cols']) == (2, 2)
    assert student.get('/api/exam/check-all').status_code == 409
    assert (
        teacher.get(
            '/api/exam/check-all?exam_id=' + str(student.get('/api/exam').json()['exam']['id'])
        ).status_code
        == 404
    )
    student.put('/api/answers/1', json={'text': '1\t2\n3\t4'}, headers=h)
    student.post('/api/finish', json={}, headers=h)
    assert student.get('/api/exam/check/1').json()['check_result'] == 'correct'
    all_results = student.get('/api/exam/check-all').json()['answers']
    assert len(all_results) == 27 and all_results[0]['check_result'] == 'correct'
    task = next(t for t in teacher.get('/api/admin').json()['tasks'] if t['id'] == task['id'])
    changed = teacher.put(
        '/api/admin/tasks/' + str(task['id']),
        json=task | {'answer_rows': 1, 'answer_cols': 4},
        headers=h,
    )
    assert changed.json()['versioned']
    assert student.get('/api/exam').json()['answers'][0]['answer_rows'] == 2
    assert (
        teacher.post(
            '/api/admin/tasks', json=task | {'answer_rows': 0, 'answer_cols': 2}, headers=h
        ).status_code
        == 400
    )
