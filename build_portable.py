"""Build an offline Windows distribution using this machine's Python and packages."""

import datetime
import importlib.metadata
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from export_bank import export_bank

ROOT = Path(__file__).resolve().parent


def main():
    if sys.platform != 'win32':
        raise SystemExit('Сборку выполняйте в Windows через .venv\\Scripts\\python.exe')
    for name in ('fastapi', 'uvicorn', 'python-multipart'):
        importlib.metadata.distribution(name)
    destination = (
        ROOT / 'dist' / ('EGE-Praktikum-' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
    )
    destination.mkdir(parents=True)
    print('Копирование Python и файлов приложения…', flush=True)
    runtime = destination / 'runtime'
    base = Path(sys.base_prefix)

    def ignore(directory, names):
        excluded = {
            '__pycache__',
            'site-packages',
            'Scripts',
            'Doc',
            'tcl',
            'Tools',
            'test',
            'tests',
        }
        return [name for name in names if name in excluded]

    shutil.copytree(base, runtime, ignore=ignore)
    packages = Path(importlib.metadata.distribution('fastapi').locate_file(''))
    shutil.copytree(
        packages,
        runtime / 'Lib' / 'site-packages',
        ignore=shutil.ignore_patterns(
            '__pycache__',
            'pip',
            'pip-*',
            'pytest*',
            '_pytest',
            'playwright',
            'playwright-*',
            'ruff',
            'ruff-*',
            'greenlet',
            'greenlet-*',
        ),
    )
    # Isolated search path: no dependence on the original installation or PYTHONPATH.
    pth = runtime / ('python' + str(sys.version_info.major) + str(sys.version_info.minor) + '._pth')
    pth.write_text('.\nLib\nDLLs\nLib/site-packages\n..\nimport site\n', encoding='utf-8')
    for name in (
        'app.py',
        'audit_log.py',
        'routes_print.py',
        'routes_variants.py',
        'practice.py',
        'feedback.py',
        'task_metadata.py',
        'exam_clock.py',
        'routes_roster.py',
        'routes_work_actions.py',
        'scoring.py',
        'backups.py',
        'bank_transfer.py',
        'readiness.py',
        'exam_sessions.py',
        'answer_rules.py',
        'analytics.py',
        'data_access.py',
        'schema.py',
        'routes_backup.py',
        'routes_lists.py',
        'preferences.py',
        'auto_backup.py',
        'routes_preferences.py',
        'routes_source_import.py',
        'source_import.py',
        'run_server.py',
        'network_settings.py',
        'network_check.py',
        'server_config.json',
        'setup_network.bat',
        'setup_network.ps1',
        'check_connection.bat',
    ):
        shutil.copy2(ROOT / name, destination / name)
    shutil.copytree(ROOT / 'static', destination / 'static')
    shutil.copytree(ROOT / 'examples', destination / 'examples')
    shutil.copy2(ROOT / 'portable_start.bat', destination / 'start.bat')
    for source, target in (
        ('PORTABLE.md', 'README.txt'),
        ('docs/TEACHER_GUIDE.md', 'TEACHER_GUIDE.txt'),
        ('NETWORK_SETUP.md', 'NETWORK_SETUP.txt'),
    ):
        guide = (ROOT / source).read_text(encoding='utf-8')
        guide = re.sub(r'^#{1,6} ', '', guide, flags=re.MULTILINE)
        guide = re.sub(r'\[([^\]]+)\]\((https?://[^)]+)\)', r'\1 (\2)', guide)
        guide = guide.replace('**', '').replace('`', '')
        (destination / target).write_text(
            guide,
            encoding='utf-8-sig',
            newline='\r\n',
        )
    if (ROOT / 'data' / 'exam.db').is_file():
        print('Экспорт банка без учётных записей и работ…', flush=True)
        export_bank(ROOT / 'data', destination / 'data')
    with tempfile.TemporaryDirectory(prefix='ege-portable-check-') as temp:
        env = os.environ.copy()
        env['EGE_DATA'] = temp
        result = subprocess.run(
            [
                str(runtime / 'python.exe'),
                '-B',
                '-c',
                'import app,uvicorn,multipart; '
                'page = app.interface(); '
                'assert page.status_code==200 and b"/answer-save.js?v=" in page.body; '
                'assert b"name=\\"class_letter\\"" in (app.ROOT/"static/app.js").read_bytes(); '
                'assert (app.ROOT/"static/vendor/pyodide/python_stdlib.zip").is_file(); '
                'print("Портативный Python и приложение: проверка пройдена")',
            ],
            cwd=destination,
            env=env,
            timeout=30,
        )
        if result.returncode:
            raise SystemExit('Проверка портативной версии не пройдена; архив не создан')
    print('Создание ZIP…', flush=True)
    archive = shutil.make_archive(str(destination), 'zip', destination)
    print('Папка сборки:', destination)
    print('Архив ZIP:', archive)


if __name__ == '__main__':
    main()
