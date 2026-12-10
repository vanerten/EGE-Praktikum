import json
import pytest
from fastapi import HTTPException
from test_scoring import setup
from answer_rules import compare_answer, validate_rules


def test_preparation_export_filters_variants_and_keeps_tasks_separate(tmp_path, monkeypatch):
    _, teacher, student, headers = setup(tmp_path, monkeypatch)
    tasks = [
        teacher.post(
            '/api/admin/tasks',
            json={'pool': 13, 'title': title, 'body': 'Условие', 'expected': '2'},
            headers=headers,
        ).json()['id']
        for title in ('Первое задание', 'Второе задание')
    ]
    variants = [
        teacher.post(
            '/api/admin/practice',
            json={'title': title, 'task_ids': tasks, 'duration': 0},
            headers=headers,
        ).json()
        for title in ('Первая подборка', 'Вторая подборка')
    ]
    for variant in variants:
        response = student.post(
            '/api/fixed-variants/start',
            json={'variant_code': variant['variant_code']},
            headers=headers,
        )
        assert response.is_success
        assert student.post('/api/finish', json={}, headers=headers).is_success
    student.post('/api/start', json={}, headers=headers)
    student.post('/api/finish', json={}, headers=headers)
    assert teacher.get('/api/admin/analytics', params={'mode': 'practice'}).json()['attempts'] == 2
    filters = {'mode': 'practice', 'variant_id': variants[0]['id']}
    report = teacher.get('/api/admin/analytics', params=filters).json()
    assert report['attempts'] == 1
    assert [row['task_id'] for row in report['statistics']] == tasks
    assert [row['assigned'] for row in report['statistics']] == [1, 1]
    csv = teacher.get('/api/admin/analytics/export', params=filters | {'kind': 'details'}).text
    assert 'Первая подборка' in csv and 'Вторая подборка' not in csv
    assert 'Первое задание' in csv and 'Второе задание' in csv
    assert teacher.get('/api/admin/print/report', params=filters).is_success


def answer(text, expected, rules=None, **kwargs):
    return {
        'text': text,
        'expected': expected,
        'program_output': '',
        'kind': 'text',
        'grading_rules': json.dumps(rules or {}),
        **kwargs,
    }


def test_rules():
    assert json.loads(validate_rules({'alternative_answers': 'A\r\n---\r\nB'}))['alternatives'] == [
        'A',
        'B',
    ]
    assert compare_answer(answer('B', 'A', {'alternatives': ['B']}))[0] == 'correct'
    assert compare_answer(answer('2 1', '1 2', {'unordered': True}))[0] == 'correct'
    assert compare_answer(answer('2 2', '1 2', {'unordered': True}))[0] == 'incorrect'
    assert (
        compare_answer(answer('0.1 -0.1', '0 0.1', {'unordered': True, 'tolerance': 0.1}))[0]
        == 'correct'
    )
    assert compare_answer(answer('1,005', '1', {'tolerance': 0.01}))[0] == 'correct'
    assert compare_answer(answer('NaN', '1', {'tolerance': 0.01}))[0] == 'incorrect'
    assert compare_answer(answer('x', '', {'alternatives': ['x']}))[0] == 'correct'
    assert compare_answer(
        answer('1\t9', '1 2', {'cell_points': [1, 1]}, answer_rows=1, answer_cols=2)
    ) == ('incorrect', 1)
    assert compare_answer(
        answer('1\t', '1 2', {'cell_points': [1, 1]}, answer_rows=1, answer_cols=2)
    ) == ('incorrect', 1)
    assert compare_answer(
        answer('', '1 2', {'cell_points': [1, 1]}, answer_rows=1, answer_cols=2)
    ) == ('empty', 0)
    with pytest.raises(HTTPException):
        validate_rules({'grading_rules': {'tolerance': -1}})
    with pytest.raises(HTTPException):
        validate_rules(
            {'grading_rules': {'cell_points': [1, 1]}, 'answer_rows': 1, 'answer_cols': 1}
        )


def test_partial_grading_analytics_and_csv(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    task = teacher.get('/api/admin').json()['tasks'][25]
    update = task | {
        'answer_rows': 1,
        'answer_cols': 2,
        'expected': '1 2',
        'grading_rules': {'alternatives': ['3 4'], 'tolerance': 0.01, 'cell_points': [1, 1]},
    }
    assert (
        teacher.put('/api/admin/tasks/' + str(task['id']), json=update, headers=h).status_code
        == 200
    )
    config = teacher.get('/api/admin').json()['scoring']
    config['tasks'][25]['mode'] = 'auto'
    teacher.post('/api/admin/scoring', json=config, headers=h)
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    student.put('/api/answers/26', json={'text': '1.005\t9'}, headers=h)
    assert student.get('/api/exam').json()['answers'][25].get('grading_rules') is None
    assert student.get('/api/admin/analytics').status_code == 403
    assert teacher.get('/api/admin/analytics').json()['attempts'] == 0
    assert teacher.get('/api/admin/analytics?include_running=true').json()['attempts'] == 1
    student.post('/api/finish', json={}, headers=h)
    detailed = teacher.get(f'/api/admin/results/{eid}').json()
    assert detailed['answers'][25]['awarded_score'] == 1
    report = teacher.get('/api/admin/analytics').json()
    row = report['rows'][0]
    cell = row['cells']['26']
    assert cell['score'] == 1 and cell['status'] == 'partial' and cell['maximum'] == 2
    assert row['scoring'] == detailed['scoring']
    stat = report['statistics'][25]
    assert stat['partial'] == 1 and stat['checked'] == 1 and stat['points_percent'] == 50
    assert teacher.get('/api/admin/analytics?day=2000-01-01').json()['attempts'] == 0
    assert teacher.get('/api/admin/analytics?day=not-a-date').status_code == 400
    assert teacher.get('/api/admin/analytics?session_id=999999').status_code == 404
    uid = student.get('/api/me').json()['id']
    with app.db() as c:
        c.execute(
            'UPDATE users SET name=?,class_name=?,subgroup=? WHERE id=?',
            ('=UNSAFE()', '11А', 'Первая', uid),
        )
    exported = teacher.get('/api/admin/analytics/export?kind=matrix')
    assert exported.status_code == 200 and exported.content.startswith(b'\xef\xbb\xbf')
    assert "'=UNSAFE()" in exported.content.decode('utf-8-sig')
    placement = {'class_name': '11а', 'subgroup': 'ПЕРВАЯ'}
    assert teacher.get('/api/admin/analytics', params=placement).json()['attempts'] == 1
    placement['subgroup'] = 'Вторая'
    assert teacher.get('/api/admin/analytics', params=placement).json()['attempts'] == 0
    assert '=UNSAFE()' not in teacher.get('/api/admin/analytics/export', params=placement).text
    assert teacher.get('/api/admin/analytics/export?kind=details').status_code == 200
    assert teacher.get('/api/admin/analytics/export?kind=statistics').status_code == 200
    assert student.get('/api/admin/analytics/export').status_code == 403
    # New rules remain fixed for the old attempt until explicit recheck.
    current = next(t for t in teacher.get('/api/admin').json()['tasks'] if t['id'] == task['id'])
    assert (
        teacher.put(
            '/api/admin/tasks/' + str(task['id']),
            json=current | {'expected': '8 9', 'grading_rules': {}},
            headers=h,
        ).status_code
        == 200
    )
    teacher.post(f'/api/admin/exams/{eid}/recheck', json={}, headers=h)
    assert teacher.get(f'/api/admin/results/{eid}').json()['answers'][25]['awarded_score'] == 0
    assert teacher.get('/api/admin/analytics').json()['rows'][0]['cells']['26']['score'] == 0


def test_analytics_session_filter_and_json_rules(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    uid = student.get('/api/me').json()['id']
    now = app.time.time()
    sid = teacher.post(
        '/api/admin/exam-sessions',
        json={
            'title': 'Analytics',
            'group_name': '11А',
            'student_ids': [uid],
            'variant_id': None,
            'duration': 30,
            'starts_at': now - 60,
            'ends_at': now + 3600,
        },
        headers=h,
    ).json()['id']
    assert (
        teacher.post(f'/api/admin/exam-sessions/{sid}/launch', json={}, headers=h).status_code
        == 200
    )
    student.post(f'/api/exam-sessions/{sid}/start', json={}, headers=h)
    assert teacher.get(f'/api/admin/analytics?session_id={sid}').json()['attempts'] == 0
    assert (
        teacher.get(f'/api/admin/analytics?session_id={sid}&include_running=true').json()[
            'attempts'
        ]
        == 1
    )
    student.post('/api/finish', json={}, headers=h)
    assert teacher.get(f'/api/admin/analytics?session_id={sid}').json()['attempts'] == 1
    payload = [
        {
            'pool': 1,
            'title': 'Import rules',
            'body': 'Condition',
            'kind': 'number',
            'expected': '1',
            'grading_rules': {'alternatives': ['2'], 'tolerance': 0.1},
        }
    ]
    assert teacher.post('/api/admin/import', json=payload, headers=h).status_code == 200
    task = next(
        t for t in teacher.get('/api/admin').json()['tasks'] if t['title'] == 'Import rules'
    )
    assert json.loads(task['grading_rules'])['alternatives'] == ['2']
