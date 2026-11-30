"""Сравнение старой полной загрузки с первой страницей на копии тестового профиля."""

import argparse
import importlib
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', choices=('quick', 'classroom', 'large'), default='large')
    args = parser.parse_args()
    profiles = sorted((ROOT / '.pytest_cache' / 'profiles').glob(args.profile + '-*'))
    if not profiles:
        raise SystemExit('Сначала создайте профиль через scripts/test_profiles.py.')
    source = profiles[-1]
    manifest = json.loads((source / 'profile.json').read_text(encoding='utf-8'))
    if manifest.get('synthetic') is not True:
        raise SystemExit('Разрешены только синтетические профили.')
    result = {
        'profile': args.profile,
        'counts': manifest['counts'],
        'python': platform.python_version(),
        'platform': platform.system(),
    }
    with tempfile.TemporaryDirectory(prefix='ege-list-measure-') as temporary:
        target = Path(temporary) / 'data'
        shutil.copytree(source, target)
        os.environ['EGE_DATA'] = str(target)
        app = importlib.import_module('app')
        from fastapi.testclient import TestClient

        with TestClient(app.app) as client:
            response = client.post('/api/login', json=manifest['teacher'])
            response.raise_for_status()

            def measure(paths):
                latencies = []
                for _ in range(5):
                    started = time.perf_counter()
                    responses = [client.get(path) for path in paths]
                    for response in responses:
                        response.raise_for_status()
                    latencies.append((time.perf_counter() - started) * 1000)
                return {
                    'median_ms': round(statistics.median(latencies), 2),
                    'json_bytes': sum(len(r.content) for r in responses),
                }

            result['legacy_admin'] = measure(['/api/admin'])
            result['works_first_load'] = measure(
                ['/api/admin/lists/overview', '/api/admin/lists/exams']
            )
            result['bank_first_load'] = measure(
                ['/api/admin/lists/overview', '/api/admin/lists/tasks']
            )
            result['legacy_students'] = measure(['/api/admin/students'])
            result['students_page'] = measure(['/api/admin/lists/students'])
            # Every old attempt is still reachable through the list, not only recent work.
            first = client.get('/api/admin/lists/exams?page_size=100').json()
            seen = {e['id'] for e in first['exams']}
            for page in range(2, first['pages'] + 1):
                response = client.get(f'/api/admin/lists/exams?page_size=100&page={page}')
                response.raise_for_status()
                rows = response.json()['exams']
                assert not seen.intersection(e['id'] for e in rows)
                seen.update(e['id'] for e in rows)
            assert len(seen) == manifest['counts']['exams']
            result['reachable_attempts'] = len(seen)
    output = ROOT / '.pytest_cache' / 'measurements' / f'lists-{args.profile}.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
