import copy
import datetime
import json
import runpy
import shutil
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import time

import pytest

from auto_backup import AutoBackupService
from backups import create_backup, validate_backup
from test_scoring import setup


def test_system_version_source_and_release(tmp_path):
    import routes_preferences

    module = shutil.copy(routes_preferences.__file__, tmp_path)
    assert runpy.run_path(module)['VERSION'] == 'сборка из исходников'
    (tmp_path / 'version.txt').write_text('0.3.7\n', encoding='ascii')
    assert runpy.run_path(module)['VERSION'] == '0.3.7'


def conduct(teacher):
    return teacher.get('/api/admin/preferences').json()['config']['conduct']


def test_automatic_backup_schedule_rotation_and_failed_copy(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    service = AutoBackupService(tmp_path)
    assert not service.tick(now=1000)
    manual = create_backup(tmp_path)
    assert (
        teacher.put(
            '/api/admin/preferences/backups',
            json={'enabled': True, 'interval_hours': 1, 'keep': 2},
            headers=h,
        ).status_code
        == 200
    )
    assert service.tick(now=1000)
    assert not service.tick(now=1100)
    assert service.tick(now=4600) and service.tick(now=8200)
    archives = sorted((tmp_path / 'backups').glob('backup-auto-*.zip'))
    assert len(archives) == 2 and manual.exists()
    validate_backup(archives[-1], tmp_path / 'validated-auto')
    import auto_backup

    original = auto_backup.create_backup

    def fail(*args, **kwargs):
        raise OSError('Нет места для новой копии')

    monkeypatch.setattr(auto_backup, 'create_backup', fail)
    assert not service.tick(force=True, now=8300)
    assert service.status()['last_success'] == 8200
    assert service.status()['next_due'] == 8600
    assert service.status()['last_error'] and all(p.exists() for p in archives)
    assert not list((tmp_path / 'backups').glob('*.part'))
    monkeypatch.setattr(auto_backup, 'create_backup', original)
    assert not service.tick(now=8500)
    assert service.tick(now=8600)
    assert AutoBackupService(tmp_path).status()['last_success'] == 8600
    assert not AutoBackupService(tmp_path).tick(now=8601)
    assert manual.exists()


def test_publication_has_no_reference_or_score_leaks(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    value = conduct(teacher) | {
        'release': 'teacher',
        'show_score': False,
        'show_errors': False,
        'show_reference': False,
        'python': False,
        'notes': False,
    }
    assert teacher.put('/api/admin/preferences/conduct', json=value, headers=h).status_code == 200
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    student.put('/api/answers/1', json={'text': '2'}, headers=h)
    assert (
        student.put(
            f'/api/notes/{eid}', json={'text': 'secret', 'drawing': ''}, headers=h
        ).status_code
        == 403
    )
    student.post('/api/finish', json={}, headers=h)
    assert student.get('/api/exam/check-all').status_code == 409
    payload = student.get('/api/exam').json()
    assert not payload['exam']['review_available']
    assert payload['exam']['tools']['python'] is False
    assert not {'scoring_snapshot', 'exam_options'} & payload['exam'].keys()
    assert (
        not {
            'reference_answers',
            'expected',
            'check_result',
            'partial_score',
            'recheck_rules',
            'grading_rules',
        }
        & payload['answers'][0].keys()
    )
    history = student.get('/api/my-exams').json()['exams'][0]
    assert (
        not history['results_available']
        and not {'scoring', 'correct', 'incorrect', 'incorrect_pools'} & history.keys()
    )
    assert teacher.get(f'/api/admin/results/{eid}').json()['answers'][0]['awarded_score'] == 1
    assert (
        student.post(
            f'/api/admin/exams/{eid}/publication', json={'released': True}, headers=h
        ).status_code
        == 403
    )
    teacher.post(f'/api/admin/exams/{eid}/publication', json={'released': True}, headers=h)
    assert student.get('/api/exam/check-all').status_code == 403  # all review components hidden
    assert 'scoring' not in student.get('/api/my-exams').json()['exams'][0]
    # Settings changes affect new work, not the old snapshot.
    new = value | {
        'release': 'immediate',
        'show_score': True,
        'show_errors': True,
        'show_reference': True,
        'python': True,
        'notes': True,
    }
    teacher.put('/api/admin/preferences/conduct', json=new, headers=h)
    with app.db() as c:
        assert (
            json.loads(c.execute('SELECT exam_options FROM exams WHERE id=?', (eid,)).fetchone()[0])
            == value
        )
    new_id = student.post('/api/start?new=true', json={}, headers=h).json()['exam_id']
    student.post('/api/finish', json={}, headers=h)
    assert new_id != eid and student.get('/api/exam/check-all').status_code == 200


def test_session_publication_and_training_exception(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    value = conduct(teacher) | {'release': 'session'}
    teacher.put('/api/admin/preferences/conduct', json=value, headers=h)
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    with app.db() as c:
        sid = c.execute(
            "INSERT INTO exam_sessions(title,group_name,duration,starts_at,ends_at,status,created) VALUES('Test','',60,0,253402300799,'running',0)"
        ).lastrowid
        c.execute('UPDATE exams SET session_id=? WHERE id=?', (sid, eid))
    student.post('/api/finish', json={}, headers=h)
    assert student.get('/api/exam/check/1').status_code == 409
    hidden = student.get('/api/my-exams').json()['exams'][0]
    assert not hidden['results_available'] and 'scoring' not in hidden
    with app.db() as c:
        c.execute("UPDATE exam_sessions SET status='closed' WHERE id=?", (sid,))
    assert student.get('/api/exam/check-all').status_code == 200
    published = student.get('/api/my-exams').json()['exams'][0]
    assert published['results_available'] and 'scoring' in published
    teacher.put(
        '/api/admin/preferences/conduct',
        json=value | {'release': 'teacher', 'show_errors': False, 'show_reference': False},
        headers=h,
    )
    training = student.post('/api/training/start', json={'pools': [13]}, headers=h).json()[
        'exam_id'
    ]
    assert student.get(f'/api/exam/check/13?exam_id={training}').status_code == 200


def test_scoring_snapshot_preview_digest_and_profiles(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    student.put('/api/answers/1', json={'text': '2'}, headers=h)
    student.post('/api/finish', json={}, headers=h)
    baseline = teacher.get(f'/api/admin/results/{eid}').json()['scoring']
    config = teacher.get('/api/admin').json()['scoring']
    config['tasks'][0]['points'] = 2
    config['scale'].append(100)
    teacher.post('/api/admin/scoring', json=config, headers=h)
    assert teacher.get(f'/api/admin/results/{eid}').json()['scoring'] == baseline
    preview = teacher.post(
        '/api/admin/scoring/recalculate/preview', json={'exam_ids': [eid]}, headers=h
    ).json()
    assert (
        preview['rows'][0]['after']['primary'] == 2 and preview['rows'][0]['before']['primary'] == 1
    )
    assert (
        teacher.post(
            '/api/admin/scoring/recalculate/apply',
            json={'exam_ids': [eid], 'digest': 'stale'},
            headers=h,
        ).status_code
        == 409
    )
    applied = teacher.post(
        '/api/admin/scoring/recalculate/apply',
        json={'exam_ids': [eid], 'digest': preview['digest']},
        headers=h,
    )
    assert applied.status_code == 200
    assert teacher.get(f'/api/admin/results/{eid}').json()['scoring']['primary'] == 2
    saved = teacher.post(
        '/api/admin/conduct-profiles', json={'title': 'Мои правила'}, headers=h
    ).json()['id']
    assert (
        teacher.post('/api/admin/conduct-profiles/-2/apply', json={}, headers=h).status_code == 200
    )
    assert teacher.get('/api/admin/lists/overview').json()['settings']['duration'] == 45
    assert conduct(teacher)['release'] == 'teacher'
    assert (
        teacher.post(f'/api/admin/conduct-profiles/{saved}/apply', json={}, headers=h).status_code
        == 200
    )
    assert teacher.get('/api/admin').json()['scoring'] == config
    assert teacher.get(f'/api/admin/results/{eid}').json()['scoring']['primary'] == 2
    assert teacher.delete(f'/api/admin/conduct-profiles/{saved}', headers=h).status_code == 200
    assert teacher.delete('/api/admin/conduct-profiles/-1', headers=h).status_code == 404


def test_reversible_archive_preserves_logins_and_running_attempts(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    uid = student.get('/api/me').json()['id']
    teacher.put(
        f'/api/admin/lists/students/{uid}/placement',
        json={'class_name': '11А', 'subgroup': '1'},
        headers=h,
    )
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    student.post('/api/finish', json={}, headers=h)
    active_id = student.post('/api/start?new=true', json={}, headers=h).json()['exam_id']
    values = {
        'label': '2025–2026',
        'before': (datetime.date.today() + datetime.timedelta(days=1)).isoformat(),
        'class_name': '11а',
        'students': True,
    }
    archived = teacher.post('/api/admin/archive/create', json=values, headers=h).json()
    assert archived == {'students': 0, 'exams': 1}
    assert teacher.get('/api/admin/lists/exams').json()['total'] == 1
    assert teacher.get('/api/admin/lists/exams?archive=archived').json()['exams'][0]['id'] == eid
    student.post('/api/finish', json={}, headers=h)
    assert teacher.post('/api/admin/archive/create', json=values, headers=h).json() == {
        'students': 1,
        'exams': 1,
    }
    assert teacher.get('/api/admin/lists/students').json()['total'] == 0
    assert teacher.get('/api/admin/lists/students?archive=archived').json()['total'] == 1
    assert teacher.get(f'/api/admin/lists/students/{uid}').json()['total'] == 2
    assert (
        student.get('/api/me').status_code == 200
        and len(student.get('/api/my-exams').json()['exams']) == 2
    )
    assert teacher.get(f'/api/admin/results/{active_id}').status_code == 200
    assert teacher.post(
        '/api/admin/archive/restore', json={'label': values['label']}, headers=h
    ).json() == {'students': 1, 'exams': 2}
    assert teacher.get('/api/admin/lists/students').json()['total'] == 1
    assert teacher.get('/api/admin/lists/exams').json()['total'] == 2


def test_backup_keeps_snapshot_files_during_concurrent_work_deletion(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    fid = student.post(
        '/api/upload?pool=1', files={'file': ('solution.txt', b'consistent snapshot')}, headers=h
    ).json()['id']
    import backups

    original = backups.zipfile.ZipFile.write
    snapshot_ready, continue_copy = Event(), Event()

    def paused_copy(archive, path, *args, **kwargs):
        if str(path).endswith(fid):
            snapshot_ready.set()
            assert continue_copy.wait(10)
        return original(archive, path, *args, **kwargs)

    monkeypatch.setattr(backups.zipfile.ZipFile, 'write', paused_copy)
    with ThreadPoolExecutor(max_workers=2) as executor:
        archive_future = executor.submit(create_backup, tmp_path)
        assert snapshot_ready.wait(10)
        delete_future = executor.submit(teacher.delete, f'/api/admin/exams/{eid}', headers=h)
        try:
            for _ in range(100):
                with app.db() as c:
                    deleted = not c.execute('SELECT id FROM exams WHERE id=?', (eid,)).fetchone()
                if deleted:
                    break
                time.sleep(0.01)
            assert deleted and (tmp_path / 'files' / fid).exists()
        finally:
            continue_copy.set()
        archive = archive_future.result(timeout=10)
        assert delete_future.result(timeout=10).status_code == 200
    assert not (tmp_path / 'files' / fid).exists()
    validate_backup(archive, tmp_path / 'concurrent-validated')
    assert (
        tmp_path / 'concurrent-validated' / 'files' / fid
    ).read_bytes() == b'consistent snapshot'


def test_failed_archive_publish_removes_partial_file(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    old = create_backup(tmp_path)
    import backups

    def fail(*args):
        raise OSError('Не удалось опубликовать ZIP')

    monkeypatch.setattr(backups.os, 'replace', fail)
    with pytest.raises(OSError):
        create_backup(tmp_path, automatic=True)
    assert old.exists() and not list((tmp_path / 'backups').glob('*.part'))


def test_preference_validation_access_and_system_status(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    assert student.get('/api/admin/preferences').status_code == 403
    baseline = teacher.get('/api/admin/preferences').json()['config']
    assert (
        teacher.put('/api/admin/preferences/backups', json=baseline['backups']).status_code == 403
    )
    for value in (
        {'enabled': True, 'interval_hours': 0, 'keep': 7},
        {'enabled': 1, 'interval_hours': 24, 'keep': 7},
        {'enabled': True, 'interval_hours': 24, 'keep': 0},
    ):
        assert (
            teacher.put('/api/admin/preferences/backups', json=value, headers=h).status_code == 400
        )
    value = copy.deepcopy(baseline['conduct'])
    value['warning_minutes'] = [0]
    assert teacher.put('/api/admin/preferences/conduct', json=value, headers=h).status_code == 400
    assert teacher.get('/api/admin/preferences').json()['config'] == baseline
    status = teacher.get('/api/admin/system-status').json()
    assert status['free_bytes'] > 0 and status['database_bytes'] > 0 and status['version']
    assert student.get('/api/admin/system-status').status_code == 403
    assert (
        teacher.post(
            '/api/admin/archive/create', json={'label': 'bad', 'before': 'invalid'}, headers=h
        ).status_code
        == 400
    )
