import json
from pathlib import Path

from test_scoring import setup


def test_openapi_contract(tmp_path, monkeypatch):
    app, teacher, student, headers = setup(tmp_path, monkeypatch)
    expected = json.loads(
        (Path(__file__).parent / 'contracts' / 'openapi.json').read_text(encoding='utf-8')
    )
    assert app.app.openapi() == expected, (
        'API изменился: проверьте совместимость и явно обновите контракт.'
    )


def test_student_response_and_export_contract(tmp_path, monkeypatch):
    app, teacher, student, headers = setup(tmp_path, monkeypatch)
    identity = student.get('/api/me').json()
    assert set(identity) == {
        'id',
        'name',
        'first_name',
        'last_name',
        'role',
        'access_code',
        'theme',
    }
    assert set(student.get('/api/my-exams').json()) == {
        'exams',
        'sessions',
        'assignments',
        'exam_open',
        'deleted_exam_ids',
    }
    student.post('/api/start', json={}, headers=headers)
    exam = student.get('/api/exam').json()
    assert set(exam) == {'exam', 'answers', 'files'}
    answer = exam['answers'][0]
    assert {
        'pool',
        'task_id',
        'text',
        'program_output',
        'scratch_code',
        'stdin',
        'answer_revision',
        'flagged',
    } <= answer.keys()
    assert not {'expected', 'grading_rules', 'reference_answers', 'check_result'} & answer.keys()
    assert student.get('/api/exam/check-all').status_code == 409
    exported = teacher.get('/api/admin/analytics/export?kind=matrix')
    assert exported.status_code == 200 and exported.content.startswith(b'\xef\xbb\xbf')
    assert (
        exported.content.decode('utf-8-sig')
        .splitlines()[0]
        .startswith('Ученик;Работа;Режим;Сессия;')
    )
    assert 'text/csv' in exported.headers['content-type']
