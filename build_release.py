"""Build release files from a public payload and an installed Inno Setup compiler."""

import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile
from zipfile import ZipFile

from build_portable import ROOT, build_portable


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('version', help='Версия в формате X.Y.Z')
    parser.add_argument('--iscc', type=Path, required=True, help='Путь к ISCC.exe')
    args = parser.parse_args()
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', args.version):
        parser.error('Укажите версию в формате X.Y.Z.')
    compiler = args.iscc.resolve(strict=True)
    if not compiler.is_file():
        parser.error('Не найден файл ISCC.exe.')
    base = f'EGE-Praktikum-{args.version}'
    output = ROOT / 'dist' / base
    if output.exists():
        parser.error(f'Папка {output} уже существует.')

    output.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='ege-release-', dir=output.parent) as folder:
        stage = Path(folder)
        payload = stage / f'{base}-Portable-x64'
        archive = build_portable(payload, public=True, version=args.version)
        with ZipFile(archive) as package:
            if any(name.casefold().startswith('data/') for name in package.namelist()):
                raise RuntimeError('Публичный ZIP содержит каталог данных.')
        (payload / 'README.txt').write_text(
            (ROOT / 'installer' / 'START_INSTALLED.txt').read_text(encoding='utf-8'),
            encoding='utf-8-sig',
            newline='\r\n',
        )
        artifacts = stage / 'release'
        artifacts.mkdir()
        subprocess.run(
            [
                str(compiler),
                '/Q',
                f'/DReleaseVersion={args.version}',
                f'/DPayloadDir={payload}',
                f'/O{artifacts}',
                str(ROOT / 'installer' / 'EGE-Praktikum.iss'),
            ],
            check=True,
        )
        archive.replace(artifacts / archive.name)
        hashes = []
        for path in sorted(artifacts.iterdir()):
            with path.open('rb') as binary:
                hashes.append(f'{hashlib.file_digest(binary, "sha256").hexdigest()}  {path.name}')
        (artifacts / 'SHA256SUMS.txt').write_text('\n'.join(hashes) + '\n', encoding='ascii')
        artifacts.rename(output)
    print(f'Файлы релиза: {output}')


if __name__ == '__main__':
    main()
