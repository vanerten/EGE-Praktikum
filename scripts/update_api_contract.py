"""Явное обновление контракта API после согласованного изменения интерфейса."""

import importlib
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix='ege-contract-') as temporary:
        os.environ['EGE_DATA'] = temporary
        os.environ['EGE_ADMIN_PASSWORD'] = 'ContractOnly123!'
        sys.path.insert(0, str(ROOT))
        app = importlib.import_module('app')
        destination = ROOT / 'tests' / 'contracts' / 'openapi.json'
        destination.parent.mkdir(exist_ok=True)
        destination.write_text(
            json.dumps(app.app.openapi(), ensure_ascii=False, sort_keys=True, indent=2),
            encoding='utf-8',
        )
        print('Контракт API обновлён:', destination)


if __name__ == '__main__':
    main()
