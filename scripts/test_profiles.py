"""Синтетический банк и история для измерений; только новая тестовая папка."""

import argparse
import datetime
import importlib
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
PROFILES = {
    'quick': {'students': 4, 'attempts': 2, 'tasks_per_pool': 2},
    'classroom': {'students': 16, 'attempts': 10, 'tasks_per_pool': 5},
    'large': {'students': 16, 'attempts': 100, 'tasks_per_pool': 20},
}


def populate(connection, data_directory, profile):
    """Заполнить уже созданную чистую базу предсказуемыми учебными данными."""
    if connection.execute("SELECT 1 FROM users WHERE role='student'").fetchone():
        raise ValueError('Профиль создаётся только в базе без учеников')
    now = time.time()
    tasks = {}
    for pool in range(1, 28):
        tasks[pool] = [
            row[0]
            for row in connection.execute('SELECT id FROM tasks WHERE pool=? ORDER BY id', (pool,))
        ]
        for number in range(len(tasks[pool]), profile['tasks_per_pool']):
            task_id = connection.execute(
                'INSERT INTO tasks(pool,title,body,kind,expected) VALUES(?,?,?,?,?)',
                (
                    pool,
                    f'Тестовое задание {pool}-{number}',
                    f'Вычислите {pool} + {pool}.',
                    'number',
                    str(pool * 2),
                ),
            ).lastrowid
            tasks[pool].append(task_id)
    for number in range(profile['tasks_per_pool']):
        connection.execute(
            'INSERT OR IGNORE INTO linked_task_groups(title,task19,task20,task21) VALUES(?,?,?,?)',
            (f'Тестовая связка {number}', tasks[19][number], tasks[20][number], tasks[21][number]),
        )
        code = str(900000 + number)
        connection.execute('INSERT INTO issued_variant_codes VALUES(?)', (code,))
        variant_id = connection.execute(
            'INSERT INTO fixed_variants(title,duration,created,variant_code) VALUES(?,?,?,?)',
            (f'Тестовый вариант {number}', 235, now, code),
        ).lastrowid
        connection.executemany(
            'INSERT INTO fixed_variant_tasks VALUES(?,?,?)',
            [(variant_id, pool, tasks[pool][number]) for pool in range(1, 28)],
        )
    for pool, identifiers in tasks.items():
        for task_id in identifiers:
            file_id = f'profile-task-{task_id}'
            content = f'Данные задания {pool}, ID {task_id}\n'.encode('utf-8')
            (data_directory / 'files' / file_id).write_bytes(content)
            connection.execute(
                'INSERT INTO files(id,name,size,task_id) VALUES(?,?,?,?)',
                (file_id, f'data-{pool}.txt', len(content), task_id),
            )
    accounts = []
    for number in range(profile['students']):
        code = str(10000 + number)
        connection.execute('INSERT INTO issued_student_codes VALUES(?)', (code,))
        uid = connection.execute(
            "INSERT INTO users(login,name,password,role,first_name,last_name,created_at,access_code) VALUES(?,?,'','student',?,?,?,?)",
            (
                f'profile-{number}',
                f'Тестовый Ученик{number}',
                f'Ученик{number}',
                'Тестовый',
                now,
                code,
            ),
        ).lastrowid
        for attempt in range(profile['attempts']):
            active = attempt == profile['attempts'] - 1
            started = now - (profile['attempts'] - attempt) * 300
            eid = connection.execute(
                'INSERT INTO exams(user_id,started,deadline,finished) VALUES(?,?,?,?)',
                (
                    uid,
                    started,
                    now + 3600 if active else started + 120,
                    None if active else started + 120,
                ),
            ).lastrowid
            connection.executemany(
                'INSERT INTO answers(exam_id,pool,task_id,text) VALUES(?,?,?,?)',
                [
                    (eid, pool, tasks[pool][attempt % len(tasks[pool])], str(pool * 2))
                    for pool in range(1, 28)
                ],
            )
        accounts.append(
            {'last_name': 'Тестовый', 'first_name': f'Ученик{number}', 'access_code': code}
        )
    return accounts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', choices=PROFILES, default='quick')
    args = parser.parse_args()
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    destination = ROOT / '.pytest_cache' / 'profiles' / f'{args.profile}-{stamp}'
    destination.mkdir(parents=True, exist_ok=False)
    os.environ['EGE_DATA'] = str(destination)
    os.environ['EGE_ADMIN_PASSWORD'] = 'DevProfileOnly123!'
    sys.path.insert(0, str(ROOT))
    app = importlib.import_module('app')
    with app.db() as connection:
        accounts = populate(connection, destination, PROFILES[args.profile])
        counts = {
            table: connection.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0]
            for table in ('tasks', 'exams', 'answers', 'files', 'fixed_variants')
        }
        assert not connection.execute('PRAGMA foreign_key_check').fetchall()
    manifest = {
        'profile': args.profile,
        'synthetic': True,
        'counts': counts,
        'teacher': {'login': 'teacher', 'password': 'DevProfileOnly123!'},
        'students': accounts,
    }
    (destination / 'profile.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8'
    )
    print('Тестовый профиль:', destination)
    print(json.dumps(counts, ensure_ascii=False))


if __name__ == '__main__':
    main()
