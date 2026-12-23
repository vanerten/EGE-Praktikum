from test_scoring import setup


def test_stale_grade_after_correction_and_concurrent_save(tmp_path, monkeypatch):
    _, teacher, student, h = setup(tmp_path, monkeypatch)
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    student.post('/api/finish', json={}, headers=h).raise_for_status()
    path = f'/api/admin/results/{eid}'

    def first():
        return teacher.get(path).json()['answers'][0]

    a = first()
    url = path + '/1'
    assert student.get(path).status_code == 403
    assert student.post(url, json={'score': 1}, headers=h).status_code == 403
    for bad in [-1, 0.5, 2]:
        assert teacher.post(url, json={'score': bad}, headers=h).status_code == 400
    task = next(t for t in teacher.get('/api/admin').json()['tasks'] if t['id'] == a['task_id'])
    uri = '/api/admin/tasks/' + str(task['id'])
    values = task | dict(expected='123457', edit_mode='correct')
    token = teacher.put(uri, json=values, headers=h).json()['preview']['token']
    teacher.put(uri, json=values | dict(confirmation=token), headers=h).raise_for_status()

    def grade(answer, n):
        return teacher.post(
            url, json={'score': n, 'review_token': answer.get('review_token')}, headers=h
        )

    assert grade(a, 1).status_code == 409
    assert first()['score'] is None
    before = first()
    grade(before, 0).raise_for_status()
    assert grade(before, 1).status_code == 409
    assert first()['score'] == 0
    grade(first(), 1).raise_for_status()
    assert first()['awarded_score'] == 1


def test_review_publication_and_exports(tmp_path, monkeypatch):
    import csv
    import io
    import json
    from test_answers_xlsx import sheet
    from test_preferences import conduct

    _, teacher, student, h = setup(tmp_path, monkeypatch)
    teacher.put(
        '/api/admin/preferences/conduct',
        headers=h,
        json=conduct(teacher) | dict(release='teacher', show_score=True),
    ).raise_for_status()
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    for i, answer in enumerate(['=2+2', '+001', '-003', '@test'], 1):
        student.put(f'/api/answers/{i}', headers=h, json={'text': answer}).raise_for_status()
    student.post('/api/finish', json={}, headers=h).raise_for_status()
    url = f'/api/admin/results/{eid}'

    def queue():
        return teacher.get('/api/admin/lists/exams?manual_review=true').json()['total']

    assert queue() == 1
    original = teacher.get(url).json()['answers']
    for a in original[-2:]:
        teacher.post(
            url + '/' + str(a['pool']),
            headers=h,
            json=dict(score=1, review_token=a['review_token']),
        ).raise_for_status()
    assert queue() == 0
    scoring = teacher.get(url).json()['scoring']
    assert scoring['pending'] == 0 and scoring['primary'] == 2 and scoring['test'] == 14
    assert teacher.get('/api/admin/analytics').json()['rows'][0]['scoring'] == scoring
    assert not student.get('/api/my-exams').json()['exams'][0]['results_available']
    base = '/api/admin/analytics/export?kind='

    def read(kind):
        return list(
            csv.DictReader(
                io.StringIO(teacher.get(base + kind).content.decode('utf-8-sig')), delimiter=';'
            )
        )

    assert read('matrix')[0]['Итоговые'] == '14'
    assert float(read('details')[-1]['Балл']) == 1
    assert read('statistics')[-1]['Частично'] == '1'
    content = teacher.get(base + 'xlsx').content
    for index, row in [(1, 3), (2, 2)]:
        xml = sheet(content, index)
        assert xml.find(f".//{{*}}c[@r='AF{row}']/{{*}}v").text == '14'
        assert xml.find('.//{*}f') is None
    for col, text in zip('DEFG', ['=2+2', '+001', '-003', '@test']):
        assert sheet(content).find(f".//{{*}}c[@r='{col}3']//{{*}}t").text == text
    printed = teacher.get('/api/admin/print/report').text
    payload = json.loads(printed.split('id="print-data">')[1].split('</script>')[0])
    assert payload['rows'][0]['scoring'] == scoring
    teacher.post(
        f'/api/admin/exams/{eid}/publication', headers=h, json={'released': True}
    ).raise_for_status()
    assert student.get('/api/my-exams').json()['exams'][0]['scoring']['test'] == 14
    teacher.post(
        url + '/27',
        headers=h,
        json=dict(score=2, review_token=teacher.get(url).json()['answers'][-1]['review_token']),
    ).raise_for_status()
    assert student.get('/api/my-exams').json()['exams'][0]['scoring']['test'] == 20
