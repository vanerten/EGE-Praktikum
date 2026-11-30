import importlib
import sqlite3
from fastapi.testclient import TestClient
from export_bank import export_bank


def test_export_keeps_content_without_people(tmp_path, monkeypatch):
    source = tmp_path / 'source'
    monkeypatch.setenv('EGE_DATA', str(source))
    monkeypatch.setenv('EGE_ADMIN_PASSWORD', 'Teacher123!')
    import app

    importlib.reload(app)
    c = TestClient(app.app)
    h = {'X-Requested-With': 'EGE'}
    registered = c.post(
        '/api/register', json={'first_name': 'PrivateStudent', 'last_name': 'PrivateSurname'}
    ).json()
    c.post(
        '/api/login', json={'last_name': 'PrivateSurname', 'access_code': registered['access_code']}
    )
    eid = c.post('/api/start', json={}, headers=h).json()['exam_id']
    c.put('/api/answers/1', json={'text': 'PrivateSolution'}, headers=h)
    solution = c.post(
        f'/api/upload?pool=1&exam_id={eid}',
        files={'file': ('private.txt', b'PrivateUpload')},
        headers=h,
    ).json()['id']
    teacher = TestClient(app.app)
    teacher.post('/api/login', json={'login': 'teacher', 'password': 'Teacher123!'})
    task = teacher.get('/api/admin').json()['tasks'][0]['id']
    attached = teacher.post(
        f'/api/upload?task_id={task}', files={'file': ('data.txt', b'TaskData')}, headers=h
    ).json()['id']
    tasks = [t['id'] for t in teacher.get('/api/admin').json()['tasks']]
    fixed = teacher.post(
        '/api/admin/fixed-variants',
        json={'title': 'Official', 'duration': 235, 'task_ids': tasks},
        headers=h,
    )
    assert fixed.status_code == 200
    target = export_bank(source, tmp_path / 'export')
    with sqlite3.connect(target / 'exam.db') as db:
        assert db.execute('SELECT COUNT(*) FROM tasks').fetchone()[0] == 27
        assert db.execute('SELECT COUNT(*) FROM fixed_variants').fetchone()[0] == 1
        for table in ('users', 'exams', 'answers', 'sessions', 'exam_notes', 'variant_assignments'):
            assert db.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0] == 0
        assert not db.execute('PRAGMA foreign_key_check').fetchall()
    assert (target / 'files' / attached).read_bytes() == b'TaskData'
    assert not (target / 'files' / solution).exists()
    assert b'PrivateStudent' not in (target / 'exam.db').read_bytes()
    assert c.get('/api/exam').json()['answers'][0]['text'] == 'PrivateSolution'
