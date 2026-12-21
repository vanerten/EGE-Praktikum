"""Профили, публикация, пересчёт с предпросмотром, состояние и обратимый архив."""

import datetime
import hashlib
import json
from pathlib import Path
import shutil
import time

from fastapi import APIRouter, HTTPException, Request

from audit_log import describe
from data_access import answers_by_exam
from backups import list_backups
from network_settings import load_port, local_addresses
from preferences import DEFAULTS, exam_scoring, load_preferences, validate_section
from scoring import default_scoring, evaluate, load_scoring, validate_scoring

VERSION_FILE = Path(__file__).with_name('version.txt')
VERSION = (
    VERSION_FILE.read_text(encoding='ascii').strip()
    if VERSION_FILE.is_file()
    else 'сборка из исходников'
)


def selected_ids(values):
    ids = values.get('exam_ids')
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= 500
        or any(type(i) is not int or not 1 <= i <= 2**63 - 1 for i in ids)
    ):
        raise HTTPException(400, 'Выберите от 1 до 500 работ')
    return list(dict.fromkeys(ids))


def build_preferences_router(
    data, connect, authenticate, backup_service, checked_answer, exam_closed
):
    router = APIRouter(prefix='/api/admin', tags=['Настройки проведения'])

    @router.get('/preferences')
    def preferences(request: Request):
        authenticate(request, True)
        with connect() as c:
            return {'config': load_preferences(c), 'backup_status': backup_service.status()}

    @router.put('/preferences/{section}')
    def update_preferences(section: str, request: Request, values: dict):
        authenticate(request, True)
        value = validate_section(section, values)
        with connect() as c:
            c.execute('BEGIN IMMEDIATE')
            config = load_preferences(c)
            config[section] = value
            c.execute(
                'INSERT INTO application_preferences VALUES(1,?) ON CONFLICT(id) DO UPDATE SET config=excluded.config',
                (json.dumps(config),),
            )
        return {'ok': True}

    @router.post('/auto-backup/run')
    def run_backup(request: Request):
        authenticate(request, True)
        if not backup_service.tick(force=True):
            status = backup_service.status()
            raise HTTPException(409, status.get('last_error') or 'Копирование уже выполняется')
        return backup_service.status()

    @router.get('/system-status')
    def system_status(request: Request):
        authenticate(request, True)
        with connect() as c:
            files = c.execute('SELECT COUNT(*),COALESCE(SUM(size),0) FROM files').fetchone()
            sessions = c.execute(
                "SELECT COUNT(DISTINCT s.user_id) FROM sessions s JOIN users u ON u.id=s.user_id WHERE u.role='student' AND s.expires>?",
                (time.time(),),
            ).fetchone()[0]
        space = shutil.disk_usage(data)
        port = load_port()
        archives = list_backups(data)
        return {
            'version': VERSION,
            'port': port,
            'urls': [f'http://{host}:{port}' for host in local_addresses()],
            'free_bytes': space.free,
            'disk_total_bytes': space.total,
            'database_bytes': sum(
                path.stat().st_size
                for path in (Path(data) / 'exam.db', Path(data) / 'exam.db-wal')
                if path.exists()
            ),
            'files_count': files[0],
            'files_bytes': files[1],
            'backup_count': len(archives),
            'backup_bytes': sum(item['size'] for item in archives),
            'student_sessions': sessions,
        }

    def builtin_profiles():
        return [
            {
                'id': -i,
                'title': title,
                'payload': {
                    'duration': minutes,
                    'conduct': DEFAULTS['conduct'] | {'release': release},
                    'scoring': default_scoring(),
                },
            }
            for i, (title, minutes, release) in enumerate(
                [
                    ('Пробный ЕГЭ — 235 минут', 235, 'session'),
                    ('Короткая контрольная — 45 минут', 45, 'teacher'),
                    ('Подготовка — 60 минут', 60, 'immediate'),
                ],
                1,
            )
        ]

    @router.get('/conduct-profiles')
    def profiles(request: Request):
        authenticate(request, True)
        with connect() as c:
            return {
                'profiles': [
                    {'id': p['id'], 'title': p['title'], 'builtin': True}
                    for p in builtin_profiles()
                ]
                + [
                    dict(r) | {'builtin': False}
                    for r in c.execute('SELECT id,title FROM conduct_profiles ORDER BY id')
                ]
            }

    @router.post('/conduct-profiles')
    def save_profile(request: Request, values: dict):
        authenticate(request, True)
        title = values.get('title')
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 80:
            raise HTTPException(400, 'Название профиля: 1–80 символов')
        with connect() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute('SELECT COUNT(*) FROM conduct_profiles').fetchone()[0] >= 20:
                raise HTTPException(400, 'Можно сохранить до 20 профилей')
            payload = {
                'duration': c.execute('SELECT duration FROM settings').fetchone()[0],
                'conduct': load_preferences(c)['conduct'],
                'scoring': load_scoring(c),
            }
            pid = c.execute(
                'INSERT INTO conduct_profiles(title,payload) VALUES(?,?)',
                (title.strip(), json.dumps(payload)),
            ).lastrowid
        return {'id': pid}

    @router.delete('/conduct-profiles/{pid}')
    def remove_profile(request: Request, pid: int):
        authenticate(request, True)
        with connect() as c:
            if not c.execute('DELETE FROM conduct_profiles WHERE id=?', (pid,)).rowcount:
                raise HTTPException(404, 'Сохранённый профиль не найден')
        return {'ok': True}

    @router.post('/conduct-profiles/{pid}/apply')
    def apply_profile(request: Request, pid: int):
        authenticate(request, True)
        with connect() as c:
            c.execute('BEGIN IMMEDIATE')
            if pid < 0:
                profile = next((p for p in builtin_profiles() if p['id'] == pid), None)
                payload = profile['payload'] if profile else None
            else:
                row = c.execute(
                    'SELECT payload FROM conduct_profiles WHERE id=?', (pid,)
                ).fetchone()
                payload = json.loads(row[0]) if row else None
            if not payload:
                raise HTTPException(404, 'Профиль не найден')
            config = load_preferences(c)
            config['conduct'] = validate_section('conduct', payload['conduct'])
            scoring = validate_scoring(payload['scoring'])
            c.execute(
                'INSERT INTO application_preferences VALUES(1,?) ON CONFLICT(id) DO UPDATE SET config=excluded.config',
                (json.dumps(config),),
            )
            c.execute(
                'INSERT INTO scoring_settings VALUES(1,?) ON CONFLICT(id) DO UPDATE SET config=excluded.config',
                (json.dumps(scoring),),
            )
            c.execute('UPDATE settings SET duration=? WHERE id=1', (payload['duration'],))
        return {'ok': True}

    @router.post('/exams/{eid}/publication')
    def publication(request: Request, eid: int, values: dict):
        authenticate(request, True)
        if type(values.get('released')) is not bool:
            raise HTTPException(400, 'Укажите released: true/false')
        with connect() as c:
            row = c.execute('SELECT * FROM exams WHERE id=?', (eid,)).fetchone()
            if not row:
                raise HTTPException(404, 'Работа не найдена')
            if not exam_closed(row):
                raise HTTPException(409, 'Сначала завершите работу')
            describe(
                'Разрешена публикация' if values['released'] else 'Снято разрешение публикации',
                [eid],
            )
            c.execute('UPDATE exams SET results_released=? WHERE id=?', (values['released'], eid))
        return {'ok': True}

    @router.post('/scoring/recalculate/{action}')
    def recalculate(request: Request, action: str, values: dict):
        authenticate(request, True)
        if action not in ('preview', 'apply'):
            raise HTTPException(404, 'Неизвестное действие')
        ids = selected_ids(values)
        with connect() as c:
            if action == 'apply':
                c.execute('BEGIN IMMEDIATE')
            config = load_scoring(c)
            digest = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
            if action == 'apply' and values.get('digest') != digest:
                raise HTTPException(409, 'Настройки оценивания изменились. Повторите предпросмотр.')
            marks = ','.join('?' for _ in ids)
            exams = c.execute(
                f'SELECT * FROM exams WHERE id IN ({marks}) ORDER BY id', ids
            ).fetchall()
            groups = answers_by_exam(c, ids)
            result = []
            for exam in exams:
                if not exam_closed(exam):
                    result.append({'id': exam['id'], 'skipped': True})
                    continue
                answers = [checked_answer(a) for a in groups.get(exam['id'], [])]
                before = evaluate(answers, exam_scoring(exam, config))
                after = evaluate(answers, config)
                if exam['mode'] == 'training':
                    before['test'] = after['test'] = None
                result.append(
                    {'id': exam['id'], 'before': before, 'after': after, 'skipped': False}
                )
                if action == 'apply':
                    c.execute(
                        'UPDATE exams SET scoring_snapshot=? WHERE id=?',
                        (json.dumps(config), exam['id']),
                    )
        return {
            'digest': digest,
            'rows': result,
            'missing': [eid for eid in ids if eid not in {e['id'] for e in exams}],
        }

    @router.get('/archive')
    def archive_list(request: Request):
        authenticate(request, True)
        with connect() as c:
            labels = {
                row[0]
                for row in c.execute(
                    "SELECT archive_label FROM exams WHERE archive_label<>'' UNION SELECT archive_label FROM users WHERE archive_label<>''"
                )
            }
            return {
                'archives': [
                    {
                        'label': label,
                        'students': c.execute(
                            'SELECT COUNT(*) FROM users WHERE archive_label=?', (label,)
                        ).fetchone()[0],
                        'exams': c.execute(
                            'SELECT COUNT(*) FROM exams WHERE archive_label=?', (label,)
                        ).fetchone()[0],
                    }
                    for label in sorted(labels)
                ]
            }

    @router.post('/archive/{action}')
    def archive_change(request: Request, action: str, values: dict):
        authenticate(request, True)
        label = values.get('label')
        if not isinstance(label, str) or not 1 <= len(label.strip()) <= 80:
            raise HTTPException(400, 'Название архива: 1–80 символов')
        label = label.strip()
        with connect() as c:
            c.execute('BEGIN IMMEDIATE')
            if action == 'restore':
                students = c.execute(
                    "UPDATE users SET archive_label='' WHERE archive_label=?", (label,)
                ).rowcount
                exams = c.execute(
                    "UPDATE exams SET archive_label='' WHERE archive_label=?", (label,)
                ).rowcount
            elif action == 'create':
                try:
                    date = datetime.date.fromisoformat(values.get('before', ''))
                    limit = datetime.datetime.combine(
                        date, datetime.time(), datetime.timezone(datetime.timedelta(hours=3))
                    ).timestamp()
                except (ValueError, TypeError):
                    raise HTTPException(
                        400, 'Укажите дату: архивируются завершённые работы, начатые раньше неё'
                    ) from None
                class_name = values.get('class_name', '')
                if (
                    not isinstance(class_name, str)
                    or len(class_name) > 40
                    or type(values.get('students', False)) is not bool
                ):
                    raise HTTPException(400, 'Проверьте класс и признак архивирования учеников')
                where = "archive_label='' AND started<? AND (finished IS NOT NULL OR (mode<>'training' AND paused_remaining IS NULL AND deadline<>-1 AND deadline<=?))"
                c.create_function('fold', 1, lambda value: value.casefold())
                args = [limit, time.time()]
                if class_name:
                    where += ' AND user_id IN (SELECT id FROM users WHERE fold(class_name)=?)'
                    args.append(class_name.casefold())
                exams = c.execute(
                    'UPDATE exams SET archive_label=? WHERE ' + where, [label, *args]
                ).rowcount
                students = 0
                if values.get('students'):
                    if not class_name:
                        raise HTTPException(
                            400, 'Для архивирования учеников выберите конкретный класс'
                        )
                    # Pupils with a running attempt stay in the active list.
                    students = c.execute(
                        "UPDATE users SET archive_label=? WHERE role='student' AND fold(class_name)=? AND archive_label='' AND NOT EXISTS(SELECT 1 FROM exams e WHERE e.user_id=users.id AND e.finished IS NULL AND (e.mode='training' OR e.paused_remaining IS NOT NULL OR e.deadline=-1 OR e.deadline>?))",
                        (label, class_name.casefold(), time.time()),
                    ).rowcount
            else:
                raise HTTPException(404, 'Неизвестное действие')
        return {'students': students, 'exams': exams}

    return router
