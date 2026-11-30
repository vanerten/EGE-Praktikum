import json
import pytest
from test_scoring import setup
from analytics import report
from answer_rules import parsed_rules
from data_access import answers_by_exam


def test_batched_answers_and_compact_analytics(tmp_path, monkeypatch):
    app, teacher, student, headers = setup(tmp_path, monkeypatch)
    uid = student.get('/api/me').json()['id']
    now = app.time.time()
    with app.db() as connection:
        task_id = connection.execute('SELECT id FROM tasks WHERE pool=1').fetchone()[0]
        ids = []
        for _ in range(405):
            eid = connection.execute(
                'INSERT INTO exams(user_id,started,deadline,finished) VALUES(?,?,?,?)',
                (uid, now - 200, now - 100, now - 100),
            ).lastrowid
            connection.execute(
                'INSERT INTO answers(exam_id,pool,task_id,text) VALUES(?,1,?,?)',
                (eid, task_id, '2'),
            )
            ids.append(eid)
        statements = []
        connection.set_trace_callback(statements.append)
        grouped = answers_by_exam(connection, ids)
        assert len(grouped) == 405
        assert {'scratch_code', 'stdin', 'teacher_comment'}.isdisjoint(grouped[ids[0]][0].keys())
        assert (
            len(
                [s for s in statements if s.startswith('SELECT') or s.lstrip().startswith('SELECT')]
            )
            == 2
        )
        statements.clear()
        compact = report(connection, app.checked_answer, now, include_details=False)
        selects = [s for s in statements if s.lstrip().startswith('SELECT')]
        assert len(selects) == 4  # exams + settings + two answer batches
        assert compact['attempts'] == 405
        assert 'answer' not in compact['rows'][0]['cells'][1]
        full = report(connection, app.checked_answer, now)
        assert compact['rows'][0]['scoring'] == full['rows'][0]['scoring']
        assert full['rows'][0]['cells'][1]['answer'] == '2'
        plan = connection.execute(
            'EXPLAIN QUERY PLAN SELECT id FROM files WHERE task_id=?', (task_id,)
        ).fetchall()
        assert any('idx_files_task' in row['detail'] for row in plan)


def test_cached_rules_are_immutable():
    rules = parsed_rules(json.dumps({'alternatives': ['2'], 'cell_points': [1]}))
    with pytest.raises(TypeError):
        rules['tolerance'] = 99
    with pytest.raises(TypeError):
        rules['alternatives'][0] = 'different'
    assert parsed_rules(json.dumps({'alternatives': ['2'], 'cell_points': [1]}))[
        'alternatives'
    ] == ('2',)
