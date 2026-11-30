"""Export teaching content into a fresh SQLite database; never copy student records."""

from pathlib import Path
import argparse
import datetime
import shutil
import sqlite3
import tempfile

ROOT = Path(__file__).resolve().parent
CONTENT_TABLES = (
    'tasks',
    'fixed_variants',
    'fixed_variant_tasks',
    'linked_task_groups',
    'task_replacements',
    'issued_variant_codes',
    'settings',
    'scoring_settings',
    'application_preferences',
    'conduct_profiles',
)


def export_bank(source_data, destination):
    source_data = Path(source_data).resolve()
    destination = Path(destination).resolve()
    if destination.exists():
        raise ValueError('Папка назначения должна быть новой')
    if not (source_data / 'exam.db').is_file():
        raise ValueError('Исходная база данных не найдена')
    destination.mkdir(parents=True)
    (destination / 'files').mkdir()
    # Online backup captures one consistent DB snapshot. The target is newly created,
    # so deleted student data cannot remain in SQLite free pages.
    with tempfile.TemporaryDirectory(prefix='ege-bank-') as temp:
        source = sqlite3.connect((source_data / 'exam.db').as_uri() + '?mode=ro', uri=True)
        snapshot = sqlite3.connect(Path(temp) / 'snapshot.db')
        try:
            source.backup(snapshot)
        finally:
            source.close()
        target = sqlite3.connect(destination / 'exam.db')
        try:
            schemas = snapshot.execute(
                "SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
            for name, sql in schemas:
                target.execute(sql)
            available = {name for name, _ in schemas}
            for table in CONTENT_TABLES:
                if table not in available:
                    continue
                rows = snapshot.execute('SELECT * FROM ' + table).fetchall()
                if rows:
                    target.executemany(
                        'INSERT INTO ' + table + ' VALUES(' + ','.join('?' for _ in rows[0]) + ')',
                        rows,
                    )
            snapshot.row_factory = sqlite3.Row
            for row in snapshot.execute(
                'SELECT * FROM files WHERE task_id IS NOT NULL AND exam_id IS NULL'
            ):
                fid = row['id']
                if Path(fid).name != fid or '/' in fid or '\\' in fid:
                    raise ValueError('Некорректный идентификатор вложения')
                shutil.copy2(source_data / 'files' / fid, destination / 'files' / fid)
                target.execute(
                    'INSERT INTO files VALUES(' + ','.join('?' for _ in row) + ')', tuple(row)
                )
            target.commit()
            if target.execute('PRAGMA foreign_key_check').fetchall():
                raise ValueError('Нарушены связи между объектами банка')
            for table in (
                'users',
                'sessions',
                'exams',
                'answers',
                'exam_notes',
                'variant_assignments',
                'issued_student_codes',
            ):
                if (
                    table in available
                    and target.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0]
                ):
                    raise ValueError('В экспорт попали персональные данные')
        finally:
            target.close()
            snapshot.close()
    return destination


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, default=ROOT / 'data')
    args = parser.parse_args()
    folder = ROOT / 'dist' / ('Bank-' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
    export_bank(args.source, folder / 'data')
    (folder / 'README.txt').write_text(
        'Переносите папку data только в новую копию приложения без учеников. Сервер должен быть остановлен. Эта база содержит задания, файлы условий, фиксированные варианты с кодами, связки и настройки; учеников и работ нет. При первом запуске создаётся новый учитель. Не заменяйте data действующего кабинета: это заменит его данные.',
        encoding='utf-8',
    )
    print('Архив банка:', shutil.make_archive(str(folder), 'zip', folder))


if __name__ == '__main__':
    main()
