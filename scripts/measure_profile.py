"""Замер готового синтетического профиля без изменения его базы."""

import argparse
import importlib
import json
import os
from pathlib import Path
import platform
import sqlite3
import statistics
import sys
import tempfile
import time
import tracemalloc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', choices=('quick', 'classroom', 'large'), default='large')
    args = parser.parse_args()
    profiles = sorted((ROOT / '.pytest_cache' / 'profiles').glob(args.profile + '-*'))
    if not profiles:
        raise SystemExit('Сначала создайте профиль через scripts/test_profiles.py.')
    folder = profiles[-1]
    manifest = json.loads((folder / 'profile.json').read_text(encoding='utf-8'))
    if manifest.get('synthetic') is not True:
        raise SystemExit('Разрешены только синтетические профили.')
    with tempfile.TemporaryDirectory(prefix='ege-measure-app-') as temporary:
        os.environ['EGE_DATA'] = temporary
        os.environ['EGE_ADMIN_PASSWORD'] = 'MeasureOnly123!'
        app = importlib.import_module('app')
        from analytics import report

        connection = sqlite3.connect((folder / 'exam.db').resolve().as_uri() + '?mode=ro', uri=True)
        connection.row_factory = sqlite3.Row
        try:
            times = []
            queries = []
            for _ in range(5):
                queries.clear()
                connection.set_trace_callback(queries.append)
                started = time.perf_counter()
                compact = report(connection, app.checked_answer, time.time(), include_details=False)
                times.append((time.perf_counter() - started) * 1000)
            selects = sum(query.lstrip().startswith('SELECT') for query in queries)
            connection.set_trace_callback(None)
            detailed = report(connection, app.checked_answer, time.time())
            tracemalloc.start()
            report(connection, app.checked_answer, time.time(), include_details=False)
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
        finally:
            connection.close()
    result = {
        'profile': args.profile,
        'counts': manifest['counts'],
        'python': platform.python_version(),
        'platform': platform.system(),
        'completed_attempts': compact['attempts'],
        'analytics_median_ms': round(statistics.median(times), 2),
        'analytics_selects': selects,
        'compact_json_bytes': len(json.dumps(compact, ensure_ascii=False).encode('utf-8')),
        'detailed_json_bytes': len(json.dumps(detailed, ensure_ascii=False).encode('utf-8')),
        'peak_python_bytes': peak,
    }
    output = ROOT / '.pytest_cache' / 'measurements' / f'{args.profile}.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
