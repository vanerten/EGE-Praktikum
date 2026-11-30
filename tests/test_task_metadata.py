import json

from bank_transfer import export_zip, read_zip, import_zip
from test_scoring import setup


def test_task_metadata_edit_filters_and_issued_variant(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    values = {
        'pool': 1,
        'title': 'Сети и адреса',
        'body': 'Условие',
        'kind': 'number',
        'expected': '2',
        'topics': ['IP-адреса', 'Сети', 'сети'],
        'difficulty': 'medium',
        'estimated_minutes': 8,
    }
    result = teacher.post('/api/admin/tasks', json=values, headers=h)
    assert result.status_code == 200
    tid = result.json()['id']
    listing = teacher.get(
        '/api/admin/lists/tasks',
        params={'topic': 'сети', 'difficulty': 'medium', 'max_minutes': 10},
    ).json()
    assert [t['id'] for t in listing['tasks']] == [tid]
    assert json.loads(listing['tasks'][0]['topics']) == ['IP-адреса', 'Сети']
    assert 'Сети' in listing['topics']
    assert teacher.get('/api/admin/lists/tasks', params={'q': 'ip-адреса'}).json()['total'] == 1
    assert teacher.get('/api/admin/lists/tasks', params={'topic': 'Сеть'}).json()['total'] == 0
    assert (
        teacher.get('/api/admin/lists/tasks', params={'max_minutes': 5, 'topic': 'Сети'}).json()[
            'total'
        ]
        == 0
    )
    student.post('/api/start', json={}, headers=h)
    with app.db() as c:
        eid = c.execute('SELECT id FROM exams LIMIT 1').fetchone()[0]
        c.execute('UPDATE answers SET task_id=? WHERE exam_id=? AND pool=1', (tid, eid))
    version = teacher.put(
        f'/api/admin/tasks/{tid}',
        json=values | {'topics': ['Новая тема'], 'difficulty': 'hard', 'estimated_minutes': 15},
        headers=h,
    ).json()
    assert version['versioned'] and version['id'] != tid
    with app.db() as c:
        assert json.loads(
            c.execute('SELECT topics FROM tasks WHERE id=?', (tid,)).fetchone()[0]
        ) == ['IP-адреса', 'Сети']
        assert (
            c.execute('SELECT task_id FROM answers WHERE exam_id=? AND pool=1', (eid,)).fetchone()[
                0
            ]
            == tid
        )
    row = next(t for t in teacher.get('/api/admin').json()['tasks'] if t['id'] == version['id'])
    assert teacher.put(f'/api/admin/tasks/{row["id"]}', json=row, headers=h).json()['unchanged']
    assert (
        teacher.put(
            f'/api/admin/tasks/{row["id"]}',
            json={
                k: v
                for k, v in row.items()
                if k not in ('topics', 'difficulty', 'estimated_minutes')
            }
            | {'title': 'Новое название'},
            headers=h,
        ).status_code
        == 200
    )
    preserved = teacher.get('/api/admin/lists/tasks', params={'topic': 'Новая тема'}).json()[
        'tasks'
    ][0]
    assert preserved['difficulty'] == 'hard' and preserved['estimated_minutes'] == 15


def test_metadata_import_transfer_and_validation(tmp_path, monkeypatch):
    app, teacher, student, h = setup(tmp_path, monkeypatch)
    task = {
        'pool': 3,
        'title': 'Таблицы',
        'body': 'Данные',
        'topics': ['Базы данных'],
        'difficulty': 'basic',
        'estimated_minutes': 4,
    }
    assert teacher.post('/api/admin/import', json=[task], headers=h).status_code == 200
    assert student.post('/api/admin/tasks', json=task, headers=h).status_code == 403
    for invalid in (
        {'topics': ['x'] * 21},
        {'topics': ['x' * 61]},
        {'difficulty': 'impossible'},
        {'estimated_minutes': True},
        {'estimated_minutes': 0},
        {'estimated_minutes': '9' * 5000},
        {'topics': '[' * 1100 + ']' * 1100},
        {'topics': ['тема, часть']},
        {'topics': ['тема\nдругая']},
    ):
        assert (
            teacher.post('/api/admin/import', json=[task, task | invalid], headers=h).status_code
            == 400
        )
    assert (
        teacher.get('/api/admin/lists/tasks', params={'topic': 'Базы данных'}).json()['total'] == 1
    )
    path = tmp_path / 'bank.zip'
    export_zip(tmp_path, path)
    document = read_zip(path, app.task_values, app.answer_layout, app.validate_rules)
    imported = next(t for t in document['tasks'] if t['title'] == 'Таблицы')
    assert imported['difficulty'] == 'basic'
    with app.db() as c:
        import_zip(c, path, document, tmp_path, app.issue_variant_code)
    assert (
        teacher.get(
            '/api/admin/lists/tasks', params={'topic': 'Базы данных', 'choices': True}
        ).json()['total']
        == 2
    )


def test_metadata_backup_content_export_and_legacy_defaults(tmp_path, monkeypatch):
    import sqlite3
    from backups import create_backup, validate_backup
    from export_bank import export_bank

    app, teacher, student, h = setup(tmp_path, monkeypatch)
    values = {
        'pool': 1,
        'title': 'С метками',
        'body': 'Условие',
        'topics': 'Сети, Адреса, ',
        'estimated_minutes': '6',
        'difficulty': 'hard',
    }
    tid = teacher.post('/api/admin/tasks', json=values, headers=h).json()['id']
    app.init()
    archive = create_backup(tmp_path)
    validate_backup(archive, tmp_path / 'restored')
    target = export_bank(tmp_path, tmp_path / 'content-only')
    for folder in (tmp_path / 'restored', target):
        with sqlite3.connect(folder / 'exam.db') as c:
            row = c.execute(
                'SELECT topics,difficulty,estimated_minutes FROM tasks WHERE id=?', (tid,)
            ).fetchone()
            assert json.loads(row[0]) == ['Сети', 'Адреса'] and row[1:] == ('hard', 6)
    old = teacher.post(
        '/api/admin/tasks', json={'pool': 1, 'title': 'Без меток', 'body': 'Условие'}, headers=h
    ).json()['id']
    with app.db() as c:
        row = c.execute('SELECT * FROM tasks WHERE id=?', (old,)).fetchone()
        assert (
            row['topics'] == '[]' and row['difficulty'] == '' and row['estimated_minutes'] is None
        )


def test_metadata_source_import_and_inline_fixed_links(tmp_path, monkeypatch):
    from source_fixtures import FixtureFetcher

    app, teacher, student, h = setup(tmp_path, monkeypatch)
    monkeypatch.setattr('routes_source_import.PublicFetcher', FixtureFetcher)
    preview = teacher.post(
        '/api/admin/source-import/preview', json={'url': '880001'}, headers=h
    ).json()
    saved = teacher.post(
        f'/api/admin/source-import/{preview["token"]}/commit',
        json=preview | {'topics': ['Таблицы'], 'difficulty': 'basic', 'estimated_minutes': 3},
        headers=h,
    ).json()
    assert (
        teacher.get('/api/admin/lists/tasks', params={'topic': 'Таблицы'}).json()['tasks'][0]['id']
        == saved['id']
    )
    tasks = [
        {
            'pool': n,
            'title': f'Связка {n}',
            'body': 'Учебное условие',
            'topics': ['Игра'] if n in (19, 20, 21) else [],
            'estimated_minutes': 5,
        }
        for n in range(1, 28)
    ]
    result = teacher.post(
        '/api/admin/fixed-variants',
        json={'title': 'Вариант с темами', 'duration': 60, 'tasks': tasks},
        headers=h,
    )
    assert result.status_code == 200, result.text
    with app.db() as c:
        group = dict(
            c.execute(
                "SELECT * FROM linked_task_groups WHERE title LIKE 'Вариант с темами%' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        )
        old = dict(c.execute('SELECT * FROM tasks WHERE id=?', (group['task19'],)).fetchone())
    edited = teacher.put(
        f'/api/admin/tasks/{old["id"]}', json=old | {'topics': ['Игра', 'Стратегия']}, headers=h
    ).json()
    assert edited['versioned']
    with app.db() as c:
        assert c.execute(
            'SELECT task20,task21 FROM linked_task_groups WHERE task19=?', (edited['id'],)
        ).fetchone()[:] == (group['task20'], group['task21'])
        assert (
            c.execute(
                'SELECT COUNT(*) FROM fixed_variant_tasks WHERE task_id=?', (old['id'],)
            ).fetchone()[0]
            == 1
        )
        assert (
            c.execute('SELECT COUNT(*) FROM files WHERE task_id=?', (saved['id'],)).fetchone()[0]
            == 2
        )
