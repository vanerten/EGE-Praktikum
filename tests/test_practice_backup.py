import importlib
import io
import zipfile
from test_scoring import setup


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
