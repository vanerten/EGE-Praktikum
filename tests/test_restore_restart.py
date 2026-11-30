from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import backups


class RestoreRestartTest(TestCase):
    def test_restart_after_each_directory_or_database_move(self):
        for destination in ('restore-stage', 'files-before-restore', 'files', 'exam.db'):
            with self.subTest(destination=destination), TemporaryDirectory() as temporary:
                root = Path(temporary)
                current = root / 'current'
                incoming = root / 'incoming'
                for folder, name in ((current, 'old'), (incoming, 'new')):
                    (folder / 'files').mkdir(parents=True)
                    (folder / 'files' / name).write_text(name)
                    connection = sqlite3.connect(folder / 'exam.db')
                    with connection:
                        connection.execute('CREATE TABLE users(role)')
                        connection.execute("INSERT INTO users VALUES ('teacher')")
                        connection.execute('CREATE TABLE files(id)')
                        connection.execute('INSERT INTO files VALUES (?)', (name,))
                    connection.close()
                backups.create_backup(incoming).replace(current / 'restore-pending.zip')

                replace = backups.os.replace

                def interrupt_after_move(source, target):
                    replace(source, target)
                    if Path(target).name == destination:
                        raise SystemExit('simulated interruption')

                with patch.object(backups.os, 'replace', interrupt_after_move):
                    with self.assertRaises(SystemExit):
                        backups.restore_pending(current)

                backups.restore_pending(current)
                backups.restore_pending(current)
                self.assertEqual(['new'], [path.name for path in (current / 'files').iterdir()])
                connection = sqlite3.connect(current / 'exam.db')
                try:
                    self.assertEqual(
                        [('new',)], connection.execute('SELECT id FROM files').fetchall()
                    )
                finally:
                    connection.close()
                self.assertFalse((current / 'restore-pending.zip').exists())
                self.assertEqual(1, len(list((current / 'backups').glob('backup-*.zip'))))
