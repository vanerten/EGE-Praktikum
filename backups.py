"""Offline snapshots and validated, restart-time restoration."""

from pathlib import Path
import datetime
import json
import shutil
import sqlite3
import tempfile
import zipfile
import os
import secrets
from threading import RLock

BACKUP_LOCK = RLock()


def list_backups(data):
    """Ротация может удалить старый ZIP между glob и stat: это штатная ситуация."""
    result = []
    for path in sorted((Path(data) / 'backups').glob('backup-*.zip'), reverse=True):
        try:
            result.append({'name': path.name, 'size': path.stat().st_size})
        except FileNotFoundError:
            continue
    return result


def create_backup(data, automatic=False):
    with BACKUP_LOCK:
        return _create_backup(data, automatic)


def _create_backup(data, automatic):
    data = Path(data)
    folder = data / 'backups'
    folder.mkdir(exist_ok=True)
    filename = (
        ('backup-auto-' if automatic else 'backup-')
        + datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        + '-'
        + secrets.token_hex(3)
        + '.zip'
    )
    completed = folder / filename
    target = folder / (filename + '.part')
    with tempfile.TemporaryDirectory() as temp:
        snapshot = Path(temp) / 'exam.db'
        src = sqlite3.connect(data / 'exam.db')
        dst = sqlite3.connect(snapshot)
        try:
            src.backup(dst)
        finally:
            src.close()
            dst.close()
        db = sqlite3.connect(snapshot)
        try:
            ids = [r[0] for r in db.execute('SELECT id FROM files')]
        finally:
            db.close()
        try:
            with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(
                    'manifest.json', json.dumps({'format': 'ege-praktikum-backup', 'version': 1})
                )
                archive.write(snapshot, 'exam.db')
                for fid in ids:
                    if Path(fid).name != fid or '/' in fid or '\\' in fid:
                        raise ValueError('Некорректное имя файла')
                    archive.write(data / 'files' / fid, 'files/' + fid)
        except Exception:
            target.unlink(missing_ok=True)
            raise
    try:
        os.replace(target, completed)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return completed


def validate_backup(path, stage, *, with_counts=False):
    stage = Path(stage)
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        names = [i.filename for i in infos]
        if len(set(names)) != len(names) or sum(i.file_size for i in infos) > 1024**3:
            raise ValueError('Некорректный или слишком большой архив')
        if json.loads(archive.read('manifest.json')) != {
            'format': 'ege-praktikum-backup',
            'version': 1,
        }:
            raise ValueError('Это не резервная копия приложения')
        for info in infos:
            name = info.filename
            if name in ('manifest.json', 'exam.db'):
                continue
            parts = name.split('/')
            if (
                len(parts) != 2
                or parts[0] != 'files'
                or not parts[1]
                or parts[1] in ('.', '..')
                or '\\' in name
                or ':' in name
            ):
                raise ValueError('Недопустимый путь в архиве')
        archive.extractall(stage)
    db = sqlite3.connect((stage / 'exam.db').as_uri() + '?mode=ro', uri=True)
    try:
        if (
            db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok'
            or db.execute('PRAGMA foreign_key_check').fetchall()
        ):
            raise ValueError('База повреждена')
        if not db.execute("SELECT 1 FROM users WHERE role='teacher'").fetchone():
            raise ValueError('Нет учётной записи учителя')
        for (fid,) in db.execute('SELECT id FROM files'):
            if (
                Path(fid).name != fid
                or '/' in fid
                or '\\' in fid
                or not (stage / 'files' / fid).is_file()
            ):
                raise ValueError('В архиве отсутствует вложение')
        counts = {}
        if with_counts:
            has_exams = db.execute(
                "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='exams'"
            ).fetchone()
            counts = {
                'students': db.execute(
                    "SELECT COUNT(*) FROM users WHERE role='student'"
                ).fetchone()[0],
                'exams': db.execute('SELECT COUNT(*) FROM exams').fetchone()[0] if has_exams else 0,
                'files': db.execute('SELECT COUNT(*) FROM files').fetchone()[0],
            }
    finally:
        db.close()
    (stage / 'files').mkdir(exist_ok=True)
    return counts


def restore_pending(data):
    data = Path(data)
    pending = data / 'restore-pending.zip'
    stage = data / 'restore-stage'
    if not pending.exists():
        if stage.exists():
            shutil.rmtree(stage)
        return
    if not stage.exists():
        if (data / 'files-before-restore').exists():
            raise RuntimeError(
                'Не завершено предыдущее восстановление; проверьте files-before-restore'
            )
        with tempfile.TemporaryDirectory(dir=data) as temp:
            prepared = Path(temp) / 'prepared'
            validate_backup(pending, prepared)
            if (data / 'exam.db').exists():
                safety = create_backup(data)
                print('Предыдущее состояние сохранено:', safety)
            os.replace(prepared, stage)

    # Each rename records its own progress by removing the source.
    files, incoming_files = data / 'files', stage / 'files'
    if incoming_files.exists():
        if files.exists():
            os.replace(files, stage / 'files-before-restore')
        os.replace(incoming_files, files)
    if (stage / 'exam.db').exists():
        os.replace(stage / 'exam.db', data / 'exam.db')
    pending.unlink()
    shutil.rmtree(stage)
    print('Резервная копия восстановлена.')
