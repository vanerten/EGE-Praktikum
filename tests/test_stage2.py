import io
import json
import zipfile
from test_scoring import setup


def test_readiness_and_preview(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    task = teacher.get('/api/admin').json()['tasks'][0]
    assert student.get('/api/admin/readiness').status_code == 403
    assert student.get('/api/admin/preview?task_id=' + str(task['id'])).status_code == 403
    assert teacher.get('/api/admin/readiness').json()['ready']
    with app.db() as c:
        c.execute(
            "UPDATE tasks SET answer_rows=2,answer_cols=2,expected='1 2 3' WHERE id=?",
            (task['id'],),
        )
    report = teacher.get('/api/admin/readiness?task_id=' + str(task['id'])).json()
    assert report['ready'] and report['warnings'] == 1
    preview = teacher.get('/api/admin/preview?task_id=' + str(task['id'])).json()
    assert preview['tasks'][0]['answer_rows'] == 2
    assert 'expected' not in preview['tasks'][0]
    attached = teacher.post(
        '/api/upload?task_id=' + str(task['id']), files={'file': ('table.csv', b'1,2')}, headers=h
    ).json()['id']
    (tmp_path / 'files' / attached).unlink()
    report = teacher.get('/api/admin/readiness?task_id=' + str(task['id'])).json()
    assert not report['ready'] and report['errors'] == 1
    assert teacher.get('/api/admin/bank/export').status_code == 400


def test_bank_roundtrip_additive(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    tasks = teacher.get('/api/admin').json()['tasks']
    created = teacher.post(
        '/api/admin/practice',
        json={'title': 'Subset', 'duration': 30, 'task_ids': [tasks[12]['id']]},
        headers=h,
    ).json()
    attached = teacher.post(
        '/api/upload?task_id=' + str(tasks[12]['id']),
        files={'file': ('data.csv', b'1,2,3')},
        headers=h,
    ).json()['id']
    student.post('/api/start', json={}, headers=h)
    student.put('/api/answers/1', json={'text': 'PrivateAnswer'}, headers=h)
    assert student.get('/api/admin/bank/export').status_code == 403
    exported = teacher.get('/api/admin/bank/export')
    assert exported.status_code == 200
    archive = exported.content
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        manifest = json.loads(z.read('bank.json'))
        assert set(manifest) == {
            'format',
            'tasks',
            'linked_task_groups',
            'fixed_variants',
            'fixed_variant_tasks',
            'task_replacements',
            'files',
        }
        assert z.read('files/' + attached) == b'1,2,3'
    assert (
        student.post(
            '/api/admin/bank/import', files={'file': ('bank.zip', archive)}, headers=h
        ).status_code
        == 403
    )
    imported = teacher.post(
        '/api/admin/bank/import', files={'file': ('bank.zip', archive)}, headers=h
    )
    assert imported.status_code == 200, imported.text
    result = imported.json()
    assert result['tasks'] == 27 and result['files'] == 1 and result['variants'] == 1
    assert result['codes'][0]['code'] != created['variant_code']
    assert (tmp_path / 'backups' / result['backup']).is_file()
    assert len(teacher.get('/api/admin').json()['tasks']) == 54
    assert student.get('/api/exam').json()['answers'][0]['text'] == 'PrivateAnswer'
    variants = teacher.get('/api/admin/fixed-variants').json()['variants']
    new = next(v for v in variants if v['variant_code'] == result['codes'][0]['code'])
    assert new['tasks'][0]['id'] != tasks[12]['id'] and new['tasks'][0]['pool'] == 13
    assert teacher.get('/api/files/' + new['files'][0]['id']).content == b'1,2,3'
    assert (
        teacher.get('/api/admin/preview?variant_id=' + str(new['id'])).json()['tasks'][0]['pool']
        == 13
    )
    assert teacher.get('/api/admin/readiness?variant_id=' + str(new['id'])).json()['ready']
    with app.db() as c:
        assert c.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 2
    # A malformed archive must not partially append tasks or extract paths.
    malformed = io.BytesIO()
    with zipfile.ZipFile(malformed, 'w') as z:
        z.writestr('bank.json', json.dumps(manifest))
        z.writestr('../outside', 'bad')
    rejected = teacher.post(
        '/api/admin/bank/import', files={'file': ('bad.zip', malformed.getvalue())}, headers=h
    )
    assert rejected.status_code == 400
    assert len(teacher.get('/api/admin').json()['tasks']) == 54
    assert not (tmp_path.parent / 'outside').exists()
