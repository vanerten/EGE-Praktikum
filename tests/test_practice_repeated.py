from test_scoring import setup


def test_repeated_pool_answers_grading_edit_and_export(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    ids = []
    for title, expected in [('Первое IP', '10'), ('Второе IP', '20')]:
        response = teacher.post(
            '/api/admin/tasks',
            json={
                'pool': 13,
                'title': title,
                'body': title,
                'kind': 'number',
                'expected': expected,
            },
            headers=h,
        )
        assert response.status_code == 200, response.text
        ids.append(response.json()['id'])
    response = teacher.post(
        '/api/admin/practice',
        json={
            'title': 'Два IP',
            'duration': 30,
            'task_ids': ids,
        },
        headers=h,
    )
    assert response.status_code == 200, response.text
    created = response.json()
    start = student.post(
        '/api/fixed-variants/start', json={'variant_code': created['variant_code']}, headers=h
    )
    assert start.status_code == 200, start.text
    eid = start.json()['exam_id']
    answers = student.get('/api/exam').json()['answers']
    assert len(answers) == 2 and len({a['pool'] for a in answers}) == 2
    for answer in answers:
        value = '10' if answer['task_id'] == ids[0] else '20'
        assert (
            student.put(
                f'/api/answers/{answer["pool"]}',
                json={'text': value, 'scratch_code': 'print(' + value + ')'},
                headers=h,
            ).status_code
            == 200
        )
        assert (
            student.post(
                f'/api/upload?pool={answer["pool"]}&exam_id={eid}',
                files={'file': ('solution.txt', value.encode())},
                headers=h,
            ).status_code
            == 200
        )
        assert (
            student.put(
                f'/api/exams/{eid}/flags/{answer["pool"]}', json={'flagged': True}, headers=h
            ).status_code
            == 200
        )
    saved = student.get('/api/exam').json()
    assert {f['pool'] for f in saved['files'] if f.get('exam_id')} == {a['pool'] for a in answers}
    assert all(a['flagged'] for a in saved['answers'])
    assert len({a['scratch_code'] for a in saved['answers']}) == 2
    student.post('/api/finish', json={}, headers=h)
    results = teacher.get(f'/api/admin/results/{eid}').json()
    assert results['scoring']['primary'] == results['scoring']['maximum'] == 2
    assert results['scoring']['test'] is None
    assert len(student.get(f'/api/exam/check-all?exam_id={eid}').json()['answers']) == 2
    second = next(a for a in answers if a['task_id'] == ids[1])
    assert (
        teacher.post(
            f'/api/admin/results/{eid}/{second["pool"]}', json={'score': 0}, headers=h
        ).status_code
        == 200
    )
    report = teacher.get('/api/admin/analytics').json()
    row_report = next(r for r in report['rows'] if r['exam_id'] == eid)
    assert row_report['cells']['13']['score'] == 1
    assert row_report['cells']['13']['maximum'] == 2
    assert next(s for s in report['statistics'] if s['pool'] == 13)['assigned'] == 2
    details = teacher.get('/api/admin/analytics/export?kind=details').text
    assert 'Первое IP' not in details  # CSV содержит ответы, а не условия.
    assert '13.2' in details
    assert (
        teacher.post('/api/admin/exams/' + str(eid) + '/recheck', json={}, headers=h).status_code
        == 200
    )
    assert teacher.get(f'/api/admin/results/{eid}').json()['scoring']['primary'] == 2
    archive = teacher.get('/api/admin/bank/export')
    assert archive.status_code == 200, archive.text[:200]
    imported = teacher.post(
        '/api/admin/bank/import', files={'file': ('bank.zip', archive.content)}, headers=h
    )
    assert imported.status_code == 200, imported.text
    row = next(
        v
        for v in teacher.get('/api/admin/fixed-variants').json()['variants']
        if v['id'] == created['id']
    )
    edited = teacher.put(
        f'/api/admin/fixed-variants/{created["id"]}',
        json={
            'title': 'Два IP — правка',
            'duration': 40,
            'task_ids': ids,
            'revision': row['revision'],
        },
        headers=h,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()['versioned'] is True
    assert len(teacher.get(f'/api/admin/results/{eid}').json()['answers']) == 2


def test_repeated_pool_limits_and_full_scale():
    from scoring import default_scoring, evaluate
    from practice import practice_slots

    tasks = [{'id': n, 'pool': 13} for n in range(1, 28)]
    selected = practice_slots(tasks)
    assert len(selected) == 27
    answers = [{'pool': slot, 'check_result': 'correct'} for slot in selected]
    result = evaluate(answers, default_scoring())
    assert result['primary'] == result['maximum'] == 27
    assert result['test'] is None


def test_repeated_practice_links_and_duplicate_rejection(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    groups = []
    with app.db() as c:
        for index in range(2):
            ids = [
                c.execute(
                    'INSERT INTO tasks(pool,title,body,kind,expected) VALUES(?,?,?,?,?)',
                    (pool, f'Игра {index}', 'Условие', 'number', '1'),
                ).lastrowid
                for pool in (19, 20, 21)
            ]
            c.execute(
                'INSERT INTO linked_task_groups(title,task19,task20,task21) VALUES(?,?,?,?)',
                (f'Связка {index}', *ids),
            )
            groups.append(ids)

    def create(ids):
        return teacher.post(
            '/api/admin/practice',
            json={
                'title': 'Игры',
                'duration': 30,
                'task_ids': ids,
            },
            headers=h,
        )

    assert create(groups[0] + groups[1]).status_code == 200
    assert create([groups[0][0], groups[1][0]]).status_code == 200
    assert create([groups[0][0], groups[1][1]]).status_code == 400
    assert create([groups[0][0], groups[0][0]]).status_code == 400
    assert create([True]).status_code == 400
    assert create([2**100]).status_code == 400
