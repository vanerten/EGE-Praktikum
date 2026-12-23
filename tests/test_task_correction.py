from test_scoring import setup


def test_correct_shared_task(tmp_path, monkeypatch):
    app, teacher, student, headers = setup(tmp_path, monkeypatch)
    eid = student.post('/api/start', json={}, headers=headers).json()['exam_id']
    student.put('/api/answers/1', json={'text': '517'}, headers=headers).raise_for_status()
    student.post('/api/finish', json={}, headers=headers).raise_for_status()
    api = f'/api/admin/results/{eid}'

    def result(n):
        return teacher.get(api).json()['answers'][n - 1]

    def current(n):
        tid = result(n)['task_id']
        return next(t for t in teacher.get('/api/admin').json()['tasks'] if t['id'] == tid)

    for n in (1, 26):
        teacher.post(f'{api}/{n}', json={'score': 0}, headers=headers).raise_for_status()
    teacher.post(f'{api}/2', json={'score': 1}, headers=headers).raise_for_status()
    first = current(1)
    url = '/api/admin/tasks/' + str(first['id'])
    values = first | dict(expected='517', edit_mode='correct')
    assert student.put(url, json=values, headers=headers).status_code == 403
    preview = teacher.put(url, json=values, headers=headers).json()['preview']
    assert preview['works'] == preview['manual'] == 1
    assert result(1)['score'] == 0 and result(1)['expected'] == first['expected']
    confirmed = values | dict(confirmation=preview['token'])
    saved = teacher.put(url, json=confirmed, headers=headers).json()
    assert saved['id'] == first['id'] and not saved['versioned']
    assert teacher.put(url, json=confirmed, headers=headers).status_code == 409
    assert result(1)['awarded_score'] == 1 and result(1)['score_source'] == 'auto'
    assert result(2)['score'] == 1 and result(26)['score'] == 0
    manual = current(26)
    target = '/api/admin/tasks/' + str(manual['id'])
    change = manual | dict(expected='823', edit_mode='correct')
    token = teacher.put(target, json=change, headers=headers).json()['preview']['token']
    teacher.put(target, json=change | dict(confirmation=token), headers=headers).raise_for_status()
    assert result(26)['score_source'] == 'auto' and result(26)['awarded_score'] == 0
    typo = current(1) | dict(body='Уточнённая формулировка', edit_mode='typo')
    pending = teacher.put(url, json=typo, headers=headers).json()['preview']
    assert result(1)['body'] == first['body']
    teacher.put(
        url, json=typo | dict(confirmation=pending['token']), headers=headers
    ).raise_for_status()
    assert result(1)['body'] == typo['body']
    changed = current(1) | dict(body='Совсем другое условие', edit_mode='correct')
    assert teacher.put(url, json=changed, headers=headers).json()['versioned']
    assert result(1)['body'] == typo['body']


def test_previous_identical_version_and_metadata(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    tid = student.get('/api/exam').json()['answers'][0]['task_id']
    student.post('/api/finish', json={}, headers=h)
    url = '/api/admin/tasks/'

    def task(n):
        return next(t for t in teacher.get('/api/admin').json()['tasks'] if t['id'] == n)

    orig = task(tid)
    changed = orig | dict(edit_mode='correct', topics=['Тест'])
    assert teacher.put(url + str(tid), json=changed, headers=h).json()['id'] == tid
    new = teacher.put(url + str(tid), json=task(tid) | dict(expected='815'), headers=h).json()['id']
    assert new != tid
    values = task(new) | dict(edit_mode='correct', sync_previous=True)
    path = url + str(new)
    preview = teacher.put(path, json=values, headers=h).json()['preview']
    assert preview['works'] == 1
    teacher.put(
        path, json=values | dict(confirmation=preview['token']), headers=h
    ).raise_for_status()
    answer = teacher.get(f'/api/admin/results/{eid}').json()['answers'][0]
    assert answer['expected'] == '815' and answer['task_id'] == tid


def test_rules_only_and_stale_preview(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    first = student.get('/api/exam').json()['answers'][0]
    tid = first['task_id']
    url = f'/api/admin/tasks/{tid}'

    def task():
        return next(t for t in teacher.get('/api/admin').json()['tasks'] if t['id'] == tid)

    def submit(values):
        return teacher.put(url, json=values, headers=h)

    student.put('/api/answers/1', json={'text': '639'}, headers=h).raise_for_status()
    values = task() | dict(edit_mode='correct', grading_rules={'alternatives': ['639']})
    preview = submit(values).json()['preview']
    assert preview['works'] == 1
    student.post('/api/finish', json={}, headers=h).raise_for_status()
    api = f'/api/admin/results/{eid}'
    teacher.post(api + '/1', json={'score': 0}, headers=h).raise_for_status()
    assert submit(values | dict(confirmation=preview['token'])).status_code == 409
    token = submit(values).json()['preview']['token']
    assert submit(values | dict(confirmation=token)).json()['id'] == tid
    assert teacher.get(api).json()['answers'][0]['awarded_score'] == 1
    teacher.post(api + '/1', json={'score': 1}, headers=h).raise_for_status()
    blank = task() | dict(edit_mode='correct', grading_rules={}, expected='')
    preview = submit(blank).json()['preview']
    assert not preview['automatic']
    submit(blank | dict(confirmation=preview['token'])).raise_for_status()
    assert teacher.get(api).json()['answers'][0]['score'] == 1
    assert submit(task() | dict(edit_mode='typo', answer_rows=1, answer_cols=1)).status_code == 400


def test_shared_variant_finished_and_running(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    app, teacher, student, h = setup(tmp_path, monkeypatch)
    other = TestClient(app.app)
    account = other.post('/api/register', json=dict(first_name='Тест', last_name='Второй')).json()
    other.post(
        '/api/login', json=dict(last_name='Второй', access_code=account['access_code'])
    ).raise_for_status()
    tid = teacher.post(
        '/api/admin/tasks',
        headers=h,
        json=dict(title='Тест сети', pool=13, body='Введите число', kind='number', expected='10'),
    ).json()['id']
    variant = teacher.post(
        '/api/admin/practice', headers=h, json=dict(title='Сети', duration=30, task_ids=[tid])
    ).json()
    ids = []
    for client in (student, other):
        ids.append(
            client.post(
                '/api/fixed-variants/start',
                headers=h,
                json=dict(variant_code=variant['variant_code']),
            ).json()['exam_id']
        )
        client.put('/api/answers/13', headers=h, json=dict(text='15')).raise_for_status()
    student.post('/api/finish', headers=h, json={}).raise_for_status()
    before = other.get('/api/exam').json()
    url = f'/api/admin/tasks/{tid}'
    original = next(t for t in teacher.get('/api/admin').json()['tasks'] if t['id'] == tid)
    updated = original | dict(edit_mode='correct', expected='15')
    preview = teacher.put(url, headers=h, json=updated).json()['preview']
    assert preview['works'] == 2 and preview['variants'] == 1
    saved = teacher.put(url, headers=h, json=updated | dict(confirmation=preview['token'])).json()
    assert saved['id'] == tid
    after = other.get('/api/exam').json()
    assert after['exam']['deadline'] == before['exam']['deadline']
    assert after['answers'][0]['text'] == '15'
    assert after['answers'][0]['answer_revision'] == before['answers'][0]['answer_revision']
    assert 'expected' not in after['answers'][0]
    other.post('/api/finish', headers=h, json={}).raise_for_status()
    for eid in ids:
        answer = teacher.get(f'/api/admin/results/{eid}').json()['answers'][0]
        assert answer['task_id'] == tid and answer['awarded_score'] == 1
