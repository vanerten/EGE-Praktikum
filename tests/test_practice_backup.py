import importlib
import io
import zipfile
from test_scoring import setup


def test_explanations_are_only_sent_for_enabled_practice(tmp_path, monkeypatch):
    app, teacher, student, headers = setup(tmp_path, monkeypatch)
    task = next(t for t in teacher.get('/api/admin').json()['tasks'] if t['pool'] == 13)
    explanation = 'Сначала найдите адрес сети.'
    endpoint = f'/api/admin/tasks/{task["id"]}/explanation'
    assert (
        student.put(
            endpoint, json={'solution_explanation': explanation}, headers=headers
        ).status_code
        == 403
    )
    assert teacher.put(
        endpoint, json={'solution_explanation': explanation}, headers=headers
    ).is_success
    conduct = teacher.get('/api/admin/preferences').json()['config']['conduct']
    conduct['show_explanations'] = True
    assert teacher.put('/api/admin/preferences/conduct', json=conduct, headers=headers).is_success

    def answer(eid):
        response = student.get('/api/exam', params={'exam_id': eid}).json()
        return next(a for a in response['answers'] if a['pool'] == 13)

    training = student.post('/api/training/start', json={'pools': [13]}, headers=headers)
    assert answer(training.json()['exam_id'])['solution_explanation'] == explanation
    ordinary = student.post('/api/start', json={}, headers=headers).json()['exam_id']
    assert 'solution_explanation' not in answer(ordinary)
    student.post('/api/finish', params={'exam_id': ordinary}, json={}, headers=headers)
    for policy, visible in ((False, False), (True, True)):
        variant = teacher.post(
            '/api/admin/practice',
            json={'title': 'Подготовка', 'task_ids': [task['id']], 'show_explanations': policy},
            headers=headers,
        ).json()
        started = student.post(
            '/api/fixed-variants/start',
            json={'variant_code': variant['variant_code']},
            headers=headers,
        ).json()['exam_id']
        assert ('solution_explanation' in answer(started)) is visible
        student.post('/api/finish', params={'exam_id': started}, json={}, headers=headers)


def test_practice_subset(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    tasks = teacher.get('/api/admin').json()['tasks']
    ids = [t['id'] for t in tasks if t['pool'] in (13, 23)]
    payload = {'title': 'IP и алгоритмы', 'duration': 30, 'task_ids': ids}
    assert student.post('/api/admin/practice', json=payload, headers=h).status_code == 403
    created = teacher.post('/api/admin/practice', json=payload, headers=h)
    assert created.status_code == 200
    code = created.json()['variant_code']
    result = student.post('/api/fixed-variants/start', json={'variant_code': code}, headers=h)
    assert result.status_code == 200
    eid = result.json()['exam_id']
    exam = student.get('/api/exam').json()
    assert [a['pool'] for a in exam['answers']] == [13, 23]
    assert (
        student.post('/api/fixed-variants/start', json={'variant_code': code}, headers=h).json()[
            'exam_id'
        ]
        == eid
    )
    student.put('/api/answers/13', json={'text': '26'}, headers=h)
    student.post('/api/finish', json={}, headers=h)
    summary = teacher.get(f'/api/admin/results/{eid}').json()['scoring']
    assert summary['maximum'] == 2 and summary['primary'] == 1 and summary['test'] is None
    assert student.get('/api/my-exams').json()['exams'][0]['total'] == 2
    assert (
        teacher.post('/api/admin/practice', json=payload | {'task_ids': []}, headers=h).status_code
        == 400
    )


def test_backup_restore(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    assert student.post('/api/admin/backups', json={}, headers=h).status_code == 403
    backup = teacher.post('/api/admin/backups', json={}, headers=h).json()['filename']
    archive = teacher.get('/api/admin/backups/' + backup).content
    assert student.get('/api/admin/backups/' + backup).status_code == 403
    assert zipfile.ZipFile(io.BytesIO(archive)).testzip() is None
    teacher.post(
        '/api/admin/settings',
        json={'duration': 60, 'registration': True, 'exam_open': True},
        headers=h,
    )
    assert (
        teacher.post(
            '/api/admin/restore', files={'file': ('bad.zip', b'broken')}, headers=h
        ).status_code
        == 400
    )
    preview = teacher.post(
        '/api/admin/restore?preview=true', files={'file': ('backup.zip', archive)}, headers=h
    )
    assert preview.json() == {'ok': True, 'students': 1, 'exams': 0, 'files': 0}
    assert not (tmp_path / 'restore-pending.zip').exists()
    response = teacher.post(
        '/api/admin/restore', files={'file': ('backup.zip', archive)}, headers=h
    )
    assert response.status_code == 200
    assert teacher.get('/api/admin').json()['settings']['duration'] == 60
    importlib.reload(app)
    assert teacher.get('/api/admin').json()['settings']['duration'] == 235
    assert not (tmp_path / 'restore-pending.zip').exists()
    assert len(list((tmp_path / 'backups').glob('backup-*.zip'))) == 2
