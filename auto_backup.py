"""Расписание действует только при запущенном сервере; рабочие копии не удаляются."""

from contextlib import contextmanager
import json
import logging
from pathlib import Path
import sqlite3
from threading import Event, Lock, Thread
import time

from backups import create_backup
from preferences import load_preferences


class AutoBackupService:
    def __init__(self, data):
        self.data = Path(data)
        self.stop_event = Event()
        self.lock = Lock()
        self.thread = None

    @contextmanager
    def connection(self):
        c = sqlite3.connect(self.data / 'exam.db', timeout=30)
        try:
            with c:
                yield c
        finally:
            c.close()

    def status(self):
        with self.connection() as c:
            row = c.execute('SELECT state FROM automatic_backup_state WHERE id=1').fetchone()
            state = json.loads(row[0]) if row else {}
            config = load_preferences(c)['backups']
        filename = state.get('last_file')
        missing = bool(
            filename
            and (
                Path(filename).name != filename or not (self.data / 'backups' / filename).is_file()
            )
        )
        if missing:
            state.update(
                last_file='',
                last_error='Файл последней автоматической копии отсутствует. Требуется новая копия.',
            )
        base = state.get('last_attempt') if state.get('last_error') else state.get('last_success')
        interval = 300 if state.get('last_error') else config['interval_hours'] * 3600
        return state | {
            'running': self.lock.locked(),
            'next_due': (base + interval if base and not missing else 0)
            if config['enabled']
            else None,
        }

    def tick(self, force=False, now=None):
        now = time.time() if now is None else now
        with self.connection() as c:
            config = load_preferences(c)['backups']
        status = self.status()
        if not force and (not config['enabled'] or status.get('next_due', now + 1) > now):
            return False
        if not self.lock.acquire(blocking=False):
            return False
        state = {key: value for key, value in status.items() if key not in ('running', 'next_due')}
        state.update(last_attempt=now, last_error='')
        try:
            archive = create_backup(self.data, automatic=True)
            state.update(last_success=now, last_file=archive.name)
            # Cleanup happens only after a complete new archive exists.
            automatic = sorted(
                (
                    path
                    for path in (self.data / 'backups').glob('backup-auto-*.zip')
                    if path != archive
                ),
                reverse=True,
            )
            for old in automatic[config['keep'] - 1 :]:
                old.unlink()
        except Exception as error:
            state['last_error'] = str(error)
            logging.getLogger('uvicorn.error').error('Автоматическая резервная копия: %s', error)
        finally:
            try:
                with self.connection() as c:
                    c.execute(
                        'INSERT INTO automatic_backup_state VALUES(1,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state',
                        (json.dumps(state),),
                    )
            finally:
                self.lock.release()
        return not bool(state['last_error'])

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = Thread(target=self._loop, name='ege-auto-backup', daemon=True)
        self.thread.start()

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                self.tick()
            except Exception:
                logging.getLogger('uvicorn.error').exception(
                    'Не удалось проверить расписание резервных копий'
                )
            self.stop_event.wait(30)

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join()
