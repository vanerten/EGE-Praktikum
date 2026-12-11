import datetime
import json
import time

from scoring import default_scoring
from test_scoring import setup


def seed_history(app, student, headers, count=31):
    student.post('/api/start', json={}, headers=headers)
    with app.db() as c:
        original = dict(c.execute('SELECT * FROM exams LIMIT 1').fetchone())
        task = c.execute(
            'SELECT task_id FROM answers WHERE exam_id=? AND pool=1', (original['id'],)
        ).fetchone()[0]
        for _ in range(count - 1):
            eid = c.execute(
                'INSERT INTO exams(user_id,started,deadline,finished) VALUES(?,?,?,?)',
                (original['user_id'], original['started'], time.time() - 10, time.time()),
            ).lastrowid
            c.execute(
                'INSERT INTO answers(exam_id,pool,task_id,text) VALUES(?,1,?,?)', (eid, task, '2')
            )
    return original


def test_bounded_lists_and_student_history(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    original = seed_history(app, student, h)
    endpoint = '/api/admin/lists'
    first = teacher.get(endpoint + '/exams?page_size=10').json()
    second = teacher.get(endpoint + '/exams?page_size=10&page=2').json()
    assert first['total'] == 31 and first['pages'] == 4
    assert len(first['exams']) == len(second['exams']) == 10
    assert not {e['id'] for e in first['exams']} & {e['id'] for e in second['exams']}
    assert all('scoring' in e and 'answers' not in e for e in first['exams'])
    assert teacher.get(endpoint + '/exams?q=ИВАНОВА').json()['total'] == 31
    assert teacher.get(endpoint + '/exams?q=несуществующая').json()['total'] == 0
    profile = teacher.get(endpoint + f'/students/{original["user_id"]}?page_size=10&page=4').json()
    assert len(profile['students'][0]['exams']) == 1
    assert profile['students'][0]['started_count'] == 31
    assert profile['students'][0]['completed_count'] == 30
    students = teacher.get(endpoint + '/students?q=ИВАНОВА').json()
    assert students['total'] == 1
    assert 'exams' not in students['students'][0]
    assert students['students'][0]['access_code'] == student.get('/api/me').json()['access_code']
    # Page after deletions is clamped; old work stays accessible by its original ID.
    last = teacher.get(endpoint + '/exams?page=999&page_size=10').json()
    assert last['page'] == 4
    assert teacher.get(f'/api/admin/results/{last["exams"][0]["id"]}').status_code == 200
    assert teacher.get(endpoint + '/overview').json().keys() == {'settings', 'scoring'}
    for route in ('/overview', '/exams', '/students', '/tasks', f'/students/{original["user_id"]}'):
        assert student.get(endpoint + route).status_code == 403
    for query in ('page=0', 'page_size=101', 'order=sql', 'day=invalid'):
        assert teacher.get(endpoint + '/exams?' + query).status_code == 422


def test_student_history_pages_preserve_active_work_and_draft_cleanup(tmp_path, monkeypatch):
    app, _, student, h = setup(tmp_path, monkeypatch)
    original = seed_history(app, student, h, count=13)
    with app.db() as c:
        oldest = c.execute('SELECT MIN(id) FROM exams WHERE finished IS NOT NULL').fetchone()[0]
        c.execute('UPDATE exams SET finished=? WHERE id=?', (time.time() - 17 * 86400, oldest))

    first = student.get('/api/my-exams?history_page=1').json()
    last = student.get('/api/my-exams?history_page=99').json()
    assert first['history'] == {
        'page': 1,
        'pages': 2,
        'started': 13,
        'completed': 12,
        'expired_exam_ids': [oldest],
    }
    assert last['history']['page'] == 2
    active = original['id']
    first_ids = {e['id'] for e in first['exams']}
    last_ids = {e['id'] for e in last['exams']}
    assert len(first_ids) == 11 and len(last_ids) == 3
    assert first_ids & last_ids == {active}
    assert oldest in last_ids
    all_exams = student.get('/api/my-exams').json()['exams']
    for page, page_ids in ((first, first_ids), (last, last_ids)):
        actual = [{k: v for k, v in e.items() if k != 'remaining'} for e in page['exams']]
        expected = [
            {k: v for k, v in e.items() if k != 'remaining'}
            for e in all_exams
            if e['id'] in page_ids
        ]
        assert actual == expected


def test_answered_counts_accept_code_output_only_for_code_tasks(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    exam_id = student.post('/api/start', json={}, headers=h).json()['exam_id']
    with app.db() as c:
        for pool, kind, output in ((1, 'code', '42'), (2, 'short', '42'), (3, 'code', '\t\u2003')):
            c.execute(
                'UPDATE tasks SET kind=? WHERE id=(SELECT task_id FROM answers WHERE exam_id=? AND pool=?)',
                (kind, exam_id, pool),
            )
            c.execute(
                'UPDATE answers SET program_output=? WHERE exam_id=? AND pool=?',
                (output, exam_id, pool),
            )
    assert student.get('/api/my-exams').json()['exams'][0]['answered'] == 1
    assert teacher.get('/api/admin').json()['exams'][0]['answered'] == 1
    assert teacher.get('/api/admin/lists/exams').json()['exams'][0]['answered'] == 1


def test_work_filters_class_subgroup_and_pagination(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    original = seed_history(app, student, h, count=12)
    student_id = original['user_id']
    teacher.put(
        f'/api/admin/lists/students/{student_id}/placement',
        json={'class_name': '10Д', 'subgroup': 'Профиль'},
        headers=h,
    ).raise_for_status()
    endpoint = '/api/admin/lists/exams'
    day = (
        datetime.datetime.fromtimestamp(
            original['started'], datetime.timezone(datetime.timedelta(hours=3))
        )
        .date()
        .isoformat()
    )
    params = {
        'class_name': ' 10д ',
        'subgroup': 'профиль',
        'day': day,
        'q': 'ИВАНОВА',
        'page_size': 10,
        'page': 2,
    }
    result = teacher.get(endpoint, params=params).raise_for_status().json()
    assert result['classes'] == ['10Д']
    assert result['subgroups'] == ['Профиль']
    assert result['total'] == 12 and result['page'] == 2 and len(result['exams']) == 2
    assert teacher.get(endpoint, params=params | {'subgroup': ''}).json()['total'] == 0
    assert teacher.get(endpoint, params=params | {'class_name': '9А'}).json()['total'] == 0
    assert teacher.get(endpoint, params={'class_name': 'x' * 41}).status_code == 422


def test_manual_review_queue_matches_result_scoring(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    original = seed_history(app, student, h, count=6)
    snapshot = default_scoring()
    snapshot['tasks'][0]['mode'] = 'manual'
    with app.db() as c:
        ids = [row['id'] for row in c.execute('SELECT id FROM exams ORDER BY id')]
        c.execute('UPDATE exams SET scoring_snapshot=? WHERE id=?', (json.dumps(snapshot), ids[1]))
        c.execute('UPDATE answers SET score=2 WHERE exam_id=?', (ids[2],))
        c.execute("UPDATE answers SET recheck_expected='' WHERE exam_id=?", (ids[3],))
        c.execute(
            'UPDATE answers SET recheck_expected=?,recheck_rules=? WHERE exam_id=?',
            ('', json.dumps({'alternatives': ['2']}), ids[4]),
        )
    endpoint = '/api/admin/lists/exams'
    student_id = original['user_id']
    teacher.put(
        f'/api/admin/lists/students/{student_id}/placement',
        json={'class_name': '10Д', 'subgroup': '2'},
        headers=h,
    ).raise_for_status()
    params = {'manual_review': True, 'class_name': '10д', 'subgroup': '2'}
    queue = teacher.get(endpoint, params=params).raise_for_status().json()
    assert {exam['id'] for exam in queue['exams']} == set(ids[1:4])
    for exam in queue['exams']:
        details = teacher.get(f'/api/admin/results/{exam["id"]}').json()
        assert exam['closed'] and details['scoring']['pending'] == exam['scoring']['pending'] == 1
    teacher.post(f'/api/admin/results/{ids[1]}/1', json={'score': 0}, headers=h).raise_for_status()
    assert teacher.get(endpoint, params=params).json()['total'] == 2
    assert teacher.get(endpoint, params=params | {'subgroup': '1'}).json()['total'] == 0
    assert teacher.get(endpoint).json()['total'] == 6


def test_recheck_keeps_original_answer_format(tmp_path, monkeypatch):
    app, teacher, student, headers = setup(tmp_path, monkeypatch)
    eid = student.post('/api/start', json={}, headers=headers).json()['exam_id']
    original = student.get('/api/exam').json()['answers'][0]
    student.put('/api/answers/1', json={'text': '2', 'exam_id': eid}, headers=headers)
    student.post('/api/finish', json={}, headers=headers).raise_for_status()
    task = next(
        t for t in teacher.get('/api/admin').json()['tasks'] if t['id'] == original['task_id']
    )
    edited = (
        teacher.put(
            f'/api/admin/tasks/{task["id"]}',
            json=task | {'expected': '2 3', 'answer_rows': 1, 'answer_cols': 2},
            headers=headers,
        )
        .raise_for_status()
        .json()
    )
    assert edited['id'] != task['id']
    teacher.post(f'/api/admin/exams/{eid}/recheck', json={}, headers=headers).raise_for_status()
    result = teacher.get(f'/api/admin/results/{eid}').json()['answers'][0]
    assert result['expected'] == task['expected'] and result['answer_rows'] == 0
    assert result['check_result'] == 'correct'


def test_bank_filters_choices_and_day_recheck_all_pages(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    original = seed_history(app, student, h)
    endpoint = '/api/admin/lists'
    bank = teacher.get(endpoint + '/tasks?page_size=10').json()
    assert len(bank['tasks']) == 10 and bank['total'] == 27
    assert len(bank['pools']) == 27
    selected = teacher.get(endpoint + '/tasks?pool=13&choices=true').json()
    assert selected['total'] == 1 and selected['files'] == []
    assert selected['tasks'][0].keys() == {
        'id',
        'pool',
        'title',
        'enabled',
        'topics',
        'difficulty',
        'estimated_minutes',
    }
    tid = bank['tasks'][0]['id']
    assert teacher.get(endpoint + f'/tasks?q={tid}').json()['tasks'][0]['id'] == tid
    teacher.post(f'/api/admin/tasks/{tid}/toggle', json={}, headers=h)
    assert teacher.get(endpoint + '/tasks?pool=1&choices=true').json()['total'] == 0
    teacher.put(f'/api/admin/tasks/{tid}/expected', json={'expected': '3'}, headers=h)
    day = (
        datetime.datetime.fromtimestamp(
            original['started'], datetime.timezone(datetime.timedelta(hours=3))
        )
        .date()
        .isoformat()
    )
    assert teacher.post(endpoint + '/recheck-day?day=' + day, json={}).status_code == 403
    checked = teacher.post(endpoint + '/recheck-day?day=' + day, json={}, headers=h).json()
    assert checked == {'checked': 30, 'skipped': 1, 'errors': []}
    with app.db() as c:
        assert (
            c.execute("SELECT COUNT(*) FROM answers WHERE recheck_expected='3'").fetchone()[0] == 30
        )
    assert teacher.get(endpoint + '/tasks?pool=28').status_code == 422


def test_search_literal_unicode_sort_and_page_scoped_answers(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    seed_history(app, student, h)
    statements = []
    original_connect = app.db
    from contextlib import contextmanager

    @contextmanager
    def traced():
        with original_connect() as c:
            c.set_trace_callback(statements.append)
            yield c

    # The router captures its connection factory; SQLite trace via a wrapped connect.
    import routes_lists
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    isolated = FastAPI()
    isolated.include_router(
        routes_lists.build_lists_router(
            traced,
            lambda *args: None,
            app.checked_answer,
            app.exam_closed,
            app.file_info,
            app.recheck_exam,
        )
    )
    with TestClient(isolated) as client:
        result = client.get('/api/admin/lists/exams?page_size=10').json()
    answer_queries = [s for s in statements if 'FROM answers a JOIN tasks' in s]
    assert len(answer_queries) == 1 and 'WHERE a.exam_id IN (' in answer_queries[0]
    assert len(result['exams']) == 10
    assert teacher.get('/api/admin/lists/students?q=%25').json()['total'] == 0
    with app.db() as c:
        c.execute(
            "INSERT INTO users(login,name,password,role,first_name,last_name) VALUES('sort-test','абрамов Яков','','student','Яков','абрамов')"
        )
    names = teacher.get('/api/admin/lists/students').json()['students']
    assert names[0]['last_name'] == 'абрамов'
