"""Только тестовый запуск: внешний источник заменён синтетическим HTML/вложениями."""

from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from source_fixtures import FixtureFetcher
import routes_source_import

routes_source_import.PublicFetcher = FixtureFetcher
runpy.run_path(str(ROOT / 'run_server.py'), run_name='__main__')
