"""Воспроизводимые замеры на временной базе; рабочая data не используется."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import importlib
import json
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--label', default='current')
    parser.add_argument('--output', type=Path, help='Путь для JSON с результатами')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='ege-benchmark-') as temporary:
        os.environ['EGE_DATA'] = temporary
        os.environ['EGE_ADMIN_PASSWORD'] = 'BenchmarkOnly123!'
        app = importlib.import_module('app')
        from analytics import report
        from readiness import check_ready
        from fastapi.testclient import TestClient

        now = time.time()
        accounts = []
        with app.db() as connection:
            tasks = list(connection.execute('SELECT id,pool FROM tasks ORDER BY pool'))
            for student in range(16):
                uid = connection.execute(
                    "INSERT INTO users(login,name,password,role,first_name,last_name) VALUES(?,?,'','student',?,?)",
                    (f'benchmark-{student}', f'Ученик {student}', str(student), 'Ученик'),
                ).lastrowid
                token = f'benchmark-session-{student}'
                connection.execute('INSERT INTO sessions VALUES(?,?,?)', (token, uid, now + 3600))
                active_exam = None
                for attempt in range(10):
                    active = attempt == 9
                    eid = connection.execute(
                        'INSERT INTO exams(user_id,started,deadline,finished) VALUES(?,?,?,?)',
                        (
                            uid,
                            now - 10000 + attempt * 100,
                            now + 3600 if active else now - 100,
                            None if active else now - 100,
                        ),
                    ).lastrowid
                    connection.executemany(
                        'INSERT INTO answers(exam_id,pool,task_id,text) VALUES(?,?,?,?)',
                        [(eid, task['pool'], task['id'], str(task['pool'] * 2)) for task in tasks],
                    )
                    if active:
                        active_exam = eid
                accounts.append((token, active_exam))
            for task in tasks:
                for number in range(2):
                    file_id = f'task-{task["id"]}-{number}'
                    (app.DATA / 'files' / file_id).write_bytes(b'42')
                    connection.execute(
                        'INSERT INTO files(id,name,size,task_id) VALUES(?,?,?,?)',
                        (file_id, 'data.txt', 2, task['id']),
                    )

        def measure(operation):
            times, counts = [], []
            for _ in range(5):
                with app.db() as connection:
                    statements = []
                    connection.set_trace_callback(statements.append)
                    started = time.perf_counter()
                    result = operation(connection)
                    times.append((time.perf_counter() - started) * 1000)
                    counts.append(sum(s.lstrip().upper().startswith('SELECT') for s in statements))
            return {'median_ms': round(statistics.median(times), 2), 'selects': max(counts)}, result

        analytics, data = measure(lambda c: report(c, app.checked_answer, now))
        readiness, _ = measure(
            lambda c: check_ready(
                c, app.DATA, [dict(t) for t in c.execute('SELECT * FROM tasks')], 'bank'
            )
        )

        def pupil(client, account):
            token, eid = account
            headers = {'Cookie': f'session={token}', 'X-Requested-With': 'EGE'}
            saves, heartbeats = [], []
            for number in range(4):
                started = time.perf_counter()
                response = client.put(
                    '/api/answers/1',
                    json={'exam_id': eid, 'text': str(number)},
                    headers=headers,
                )
                saves.append((time.perf_counter() - started) * 1000)
                if response.status_code != 200:
                    raise RuntimeError(response.text)
                started = time.perf_counter()
                response = client.post(f'/api/exams/{eid}/heartbeat', headers=headers)
                heartbeats.append((time.perf_counter() - started) * 1000)
                if response.status_code != 200:
                    raise RuntimeError(response.text)
            return saves, heartbeats

        def p95(values):
            return round(statistics.quantiles(values, n=100, method='inclusive')[94], 2)

        def measure_classroom(with_backup=False):
            # One entered TestClient shares the application event loop across requests.
            with TestClient(app.app) as client, ThreadPoolExecutor(max_workers=17) as executor:
                started = time.perf_counter()
                backup = executor.submit(app.create_backup, app.DATA) if with_backup else None
                pupils = list(executor.map(lambda account: pupil(client, account), accounts))
                if backup:
                    backup.result()
                wall_ms = (time.perf_counter() - started) * 1000
            saves = [value for durations, _ in pupils for value in durations]
            heartbeats = [value for _, durations in pupils for value in durations]
            return {
                'clients': len(accounts),
                'successful_saves': len(saves),
                'successful_heartbeats': len(heartbeats),
                'wall_ms': round(wall_ms, 2),
                'median_ms': round(statistics.median(saves), 2),
                'max_ms': round(max(saves), 2),
                'save_p95_ms': p95(saves),
                'heartbeat_p95_ms': p95(heartbeats),
            }

        result = {
            'attempts': 160,
            'completed_report_rows': data['attempts'],
            'analytics': analytics,
            'readiness': readiness,
            'concurrent': measure_classroom(),
            'concurrent_with_backup': measure_classroom(with_backup=True),
        }
        output = args.output or ROOT / '.pytest_cache' / f'optimization-{args.label}.json'
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
