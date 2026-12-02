import pytest
from pathlib import Path

from test_lists import seed_history
from test_scoring import setup


def test_bulk_delete_selected_only_and_stale_ids(tmp_path, monkeypatch):
    app, teacher, student, headers = setup(tmp_path, monkeypatch)
    original = seed_history(app, student, headers, count=3)
    solution = student.post(
        f'/api/upload?pool=1&exam_id={original["id"]}',
        files={'file': ('answer.py', b'print(2)')},
        headers=headers,
    ).json()['id']
    bank_file = teacher.post(
        '/api/upload?task_id=1', files={'file': ('data.txt', b'2')}, headers=headers
    ).json()['id']
    with app.db() as c:
        ids = [r[0] for r in c.execute('SELECT id FROM exams ORDER BY id')]
        c.execute(
            'INSERT INTO exam_notes(exam_id,text,drawing) VALUES(?,?,?)',
            (ids[0], 'notes', 'drawing'),
        )
    endpoint = '/api/admin/exams/bulk-delete'
    payload = {'exam_ids': [ids[0], ids[1], ids[0], 900000]}
    assert student.post(endpoint, json=payload, headers=headers).status_code == 403
    assert teacher.post(endpoint, json=payload).status_code == 403
    result = teacher.post(endpoint, json=payload, headers=headers)
    assert result.status_code == 200
    assert result.json() == {'deleted': ids[:2], 'missing': [900000], 'cleanup_failed': 0}
    with app.db() as c:
        assert [r[0] for r in c.execute('SELECT id FROM exams')] == ids[2:]
        assert not c.execute('SELECT * FROM answers WHERE exam_id IN (?,?)', ids[:2]).fetchone()
        assert not c.execute('SELECT * FROM exam_notes').fetchone()
        assert c.execute('SELECT COUNT(*) FROM users WHERE role="student"').fetchone()[0] == 1
        assert [r[0] for r in c.execute('SELECT id FROM deleted_exams ORDER BY id')] == ids[:2]
    assert not (tmp_path / 'files' / solution).exists()
    assert teacher.get('/api/files/' + solution).status_code == 404
    assert (tmp_path / 'files' / bank_file).read_bytes() == b'2'
    assert teacher.get('/api/admin/results/' + str(ids[2])).status_code == 200
    assert student.get('/api/me').status_code == 200
    assert student.get('/api/my-exams').json()['deleted_exam_ids'] == ids[:2]
    stale = teacher.post(endpoint, json={'exam_ids': ids[:2]}, headers=headers).json()
    assert stale['deleted'] == [] and stale['missing'] == ids[:2]
    # A stale selection cannot address a newly started work with a recycled ID.
    student.post('/api/start?new=true', json={}, headers=headers)
    new_id = student.get('/api/exam').json()['exam']['id']
    assert new_id > max(ids)
    assert (
        teacher.post(endpoint, json={'exam_ids': ids[:2]}, headers=headers).json()['deleted'] == []
    )
    assert teacher.get('/api/admin/results/' + str(new_id)).status_code == 200
    assert original['user_id'] == student.get('/api/me').json()['id']


def test_bulk_delete_validation_and_transaction_rollback(tmp_path, monkeypatch):
    app, teacher, student, headers = setup(tmp_path, monkeypatch)
    seed_history(app, student, headers, count=3)
    with app.db() as c:
        ids = [r[0] for r in c.execute('SELECT id FROM exams ORDER BY id')]
    endpoint = '/api/admin/exams/bulk-delete'
    for value in (None, [], [True], ['1'], [-1], [2**64], [1] * 501):
        assert teacher.post(endpoint, json={'exam_ids': value}, headers=headers).status_code == 400
    original_remove = app.remove_exam

    def fail_second(connection, eid):
        if eid == ids[1]:
            raise RuntimeError('simulated failure')
        return original_remove(connection, eid)

    monkeypatch.setattr(app, 'remove_exam', fail_second)
    with pytest.raises(RuntimeError, match='simulated failure'):
        teacher.post(endpoint, json={'exam_ids': ids}, headers=headers)
    with app.db() as c:
        assert [r[0] for r in c.execute('SELECT id FROM exams ORDER BY id')] == ids
        assert not c.execute('SELECT * FROM deleted_exams').fetchone()
        assert (
            c.execute('SELECT COUNT(*) FROM answers WHERE exam_id=?', (ids[0],)).fetchone()[0] == 27
        )


def test_local_draft_expiry_uses_server_completion(tmp_path, monkeypatch):
    app, teacher, student, headers = setup(tmp_path, monkeypatch)
    work = seed_history(app, student, headers, count=1)
    now = app.time.time()
    monkeypatch.setattr(app.time, 'time', lambda: now)

    def expired(finished, deadline, paused=None):
        with app.db() as c:
            c.execute(
                'UPDATE exams SET finished=?,deadline=?,paused_remaining=? WHERE id=?',
                (finished, deadline, paused, work['id']),
            )
        return student.get('/api/my-exams').json()['exams'][0]['local_drafts_expired']

    boundary = now - 16 * 86400
    assert not expired(boundary + 1, boundary)
    assert expired(boundary, boundary)
    assert expired(None, boundary)
    assert not expired(None, boundary, 10)
    assert not expired(None, now + 60)
    assert not expired(None, -1)


def test_locked_deleted_attachment_is_retried(tmp_path, monkeypatch):
    app, teacher, student, headers = setup(tmp_path, monkeypatch)
    work = seed_history(app, student, headers, count=1)
    attachment = student.post(
        f'/api/upload?pool=1&exam_id={work["id"]}',
        files={'file': ('answer.py', b'print(2)')},
        headers=headers,
    ).json()['id']
    locked = tmp_path / 'files' / attachment
    unlink = Path.unlink

    def reject_lock(path, *args, **kwargs):
        if path == locked:
            raise PermissionError('Вложение открыто')
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, 'unlink', reject_lock)
        result = teacher.post(
            '/api/admin/exams/bulk-delete', json={'exam_ids': [work['id']]}, headers=headers
        ).json()
        assert result['cleanup_failed'] == 1
        assert locked.exists()
    with app.db() as c:
        assert c.execute('SELECT id FROM pending_file_cleanup').fetchone()[0] == attachment
    assert app.cleanup_files([]) == 0
    assert not locked.exists()
    with app.db() as c:
        assert not c.execute('SELECT id FROM pending_file_cleanup').fetchone()
