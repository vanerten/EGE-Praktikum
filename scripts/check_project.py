"""Единая команда проверок; приложение и рабочая база не запускаются напрямую."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def execute(arguments, environment=None):
    print('Проверка:', ' '.join(arguments), flush=True)
    subprocess.run([sys.executable, *arguments], cwd=ROOT, env=environment, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser', action='store_true', help='Настоящие браузерные проверки')
    parser.add_argument('--benchmark', action='store_true', help='Замер на временной базе')
    parser.add_argument(
        '--profiles', action='store_true', help='Создать quick и large профили в .pytest_cache'
    )
    args = parser.parse_args()
    node = shutil.which('node')
    if not node:
        parser.exit(1, 'Для проверок JavaScript установите Node.js 24 и добавьте его в PATH.\n')
    try:
        execute(['-m', 'ruff', 'check', '.'])
        execute(['-m', 'ruff', 'format', '--check', '.'])
        execute(['-m', 'pytest', '-q', 'tests', '--ignore=tests/browser'])
        js_tests = sorted(str(path.relative_to(ROOT)) for path in (ROOT / 'tests').glob('*.cjs'))
        print('Проверка: JavaScript (Node.js)', flush=True)
        subprocess.run([node, '--test', *js_tests], cwd=ROOT, check=True)
        if args.browser:
            environment = os.environ | {'EGE_BROWSER_TESTS': '1'}
            execute(['-m', 'pytest', '-q', 'tests/browser'], environment)
        if args.profiles:
            for profile in ('quick', 'large'):
                execute(['scripts/test_profiles.py', '--profile', profile])
        if args.benchmark:
            execute(['scripts/benchmark_project.py', '--label', 'checks'])
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode)
    print('Все выбранные проверки завершены успешно.')


if __name__ == '__main__':
    main()
