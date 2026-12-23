"""HTTP-интерфейс локального ЕГЭ-Практикума.

Схема базы: schema.py; пакетные запросы: data_access.py; расчёты: scoring.py,
answer_rules.py; отчёты: analytics.py; перенос данных: bank_transfer.py/backups.py.
"""

import datetime
import hashlib
import hmac
import json
import os
import secrets
import shutil
import sqlite3
import tempfile
import time
import asyncio
from collections.abc import Iterator
from contextlib import contextmanager, asynccontextmanager
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from analytics import answers_xlsx, csv_report, report as analytics_report
from audit_log import (
    describe,
    action_context,
    identify as identify_audit,
    record as record_audit,
    build_audit_router,
)
from answer_rules import answer_references, compare_answer, validate_rules
from backups import create_backup, restore_pending, BACKUP_LOCK
from auto_backup import AutoBackupService
from preferences import (
    exam_options,
    exam_scoring,
    snapshot_exam_settings,
    published,
    require_review,
)
from bank_transfer import export_zip, import_zip, read_zip
from task_metadata import metadata_values, save_metadata
from practice import create_practice_variant, explanation_policy, solution_explanation
from routes_variants import build_variant_router
from feedback import build_feedback_router, review_comment
from data_access import ANSWERED_COUNT, answers_by_exam, batches
from exam_sessions import build_exam_session_router
from readiness import check_ready
from schema import initialize as initialize_schema
from routes_backup import build_backup_router
from network_settings import load_port, local_addresses
from routes_lists import Placement, build_lists_router
from routes_source_import import build_source_import_router
from routes_preferences import build_preferences_router
from routes_print import build_print_router
from scoring import evaluate, load_scoring, validate_scoring

ROOT = Path(__file__).parent
DATA = Path(os.environ.get('EGE_DATA', ROOT / 'data'))
DATA.mkdir(parents=True, exist_ok=True)
restore_pending(DATA)
(DATA / 'files').mkdir(exist_ok=True)
maintenance_service = AutoBackupService(DATA)


@asynccontextmanager
async def lifespan(application):
    await asyncio.to_thread(cleanup_files, [])
    maintenance_service.start()
    try:
        yield
    finally:
        await asyncio.to_thread(maintenance_service.stop)


app = FastAPI(title='ЕГЭ-Практикум', lifespan=lifespan)
# Queue answer saves before SQLite's single-writer transaction.
answer_write_lock = Lock()


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    """Открыть соединение с внешними ключами и транзакцией на операцию."""
    con = sqlite3.connect(DATA / 'exam.db', timeout=30)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    try:
        with con:
            yield con
            record_audit(con)
    finally:
        con.close()


def password(value: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    return salt + ':' + hashlib.pbkdf2_hmac('sha256', value.encode(), salt.encode(), 260000).hex()


def issue_numeric_code(c, table, digits):
    minimum = 10 ** (digits - 1)
    capacity = 9 * minimum
    if c.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] >= capacity:
        raise HTTPException(
            409, 'Свободные цифровые коды закончились. Обратитесь к администратору.'
        )
    for _ in range(128):
        code = str(minimum + secrets.randbelow(capacity))
        if c.execute(f'INSERT OR IGNORE INTO {table} VALUES(?)', (code,)).rowcount:
            return code
    used = {r[0] for r in c.execute(f'SELECT code FROM {table}')}
    offset = secrets.randbelow(capacity)
    for n in range(capacity):
        code = str(minimum + (offset + n) % capacity)
        if code not in used:
            c.execute(f'INSERT INTO {table} VALUES(?)', (code,))
            return code


def issue_student_code(c):
    return issue_numeric_code(c, 'issued_student_codes', 5)


def issue_variant_code(c):
    return issue_numeric_code(c, 'issued_variant_codes', 6)


def allow_exam_history(c):
    unique_user = any(
        row['unique']
        and [r['name'] for r in c.execute(f"PRAGMA index_info('{row['name']}')")] == ['user_id']
        for row in c.execute('PRAGMA index_list(exams)').fetchall()
    )
    if unique_user:
        c.commit()
        backups = DATA / 'backups'
        backups.mkdir(exist_ok=True)
        with sqlite3.connect(
            backups / f'before-exam-history-{int(time.time())}-{secrets.token_hex(4)}.sqlite3'
        ) as target:
            c.backup(target)
        c.execute('PRAGMA foreign_keys=OFF')
        try:
            c.execute('BEGIN IMMEDIATE')
            c.execute(
                'CREATE TABLE exams_history_migration(id INTEGER PRIMARY KEY,user_id INTEGER REFERENCES users(id),started REAL NOT NULL,deadline REAL NOT NULL,finished REAL,resume_count INTEGER NOT NULL DEFAULT 0,last_resumed REAL)'
            )
            c.execute(
                'INSERT INTO exams_history_migration SELECT id,user_id,started,deadline,finished,resume_count,last_resumed FROM exams'
            )
            c.execute('DROP TABLE exams')
            c.execute('ALTER TABLE exams_history_migration RENAME TO exams')
            if c.execute('PRAGMA foreign_key_check').fetchone():
                raise RuntimeError('Ошибка связей при обновлении истории экзаменов')
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.execute('PRAGMA foreign_keys=ON')
    c.execute('CREATE INDEX IF NOT EXISTS idx_exams_user ON exams(user_id,id DESC)')


def init():
    """Применить миграции и создать начальные данные при первом запуске."""
    with db() as connection:
        initialize_schema(
            connection,
            DATA,
            password,
            issue_student_code,
            issue_variant_code,
            allow_exam_history,
        )


init()


def image_type(path):
    try:
        with path.open('rb') as f:
            header = f.read(16)
    except OSError:
        return ''
    if header.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if header.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if header.startswith((b'GIF87a', b'GIF89a')):
        return 'image/gif'
    if header[:4] == b'RIFF' and header[8:12] == b'WEBP':
        return 'image/webp'
    return ''


def file_info(row):
    result = dict(row)
    result['image_type'] = (
        image_type(DATA / 'files' / result['id']) if result.get('task_id') else ''
    )
    return result


def checked_answer(row, hide_expected=False):
    answer = dict(row)
    if answer.get('recheck_expected') is not None:
        answer['expected'] = answer['recheck_expected']
    answer['check_result'], answer['partial_score'] = compare_answer(answer)
    answer['reference_answers'] = answer_references(
        answer['expected'],
        answer.get('recheck_rules')
        if answer.get('recheck_rules') is not None
        else answer.get('grading_rules', '{}'),
    )
    if hide_expected:
        answer.pop('expected', None)
        answer.pop('reference_answers', None)
    return answer


def user(request, teacher=False):
    with db() as c:
        u = c.execute(
            'SELECT u.* FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token=? AND s.expires>?',
            (request.cookies.get('session', ''), time.time()),
        ).fetchone()
    if not u:
        raise HTTPException(401, 'Войдите в систему')
    if teacher and u['role'] != 'teacher':
        raise HTTPException(403, 'Доступ только учителю')
    if request.method != 'GET' and request.headers.get('X-Requested-With') != 'EGE':
        raise HTTPException(403, 'Недопустимый запрос')
    if u['role'] == 'teacher':
        identify_audit(request, u)
    return dict(u)


def owned_exam(c, uid, eid=None):
    if eid is None:
        return c.execute(
            'SELECT * FROM exams WHERE user_id=? ORDER BY id DESC LIMIT 1', (uid,)
        ).fetchone()
    e = c.execute('SELECT * FROM exams WHERE user_id=? AND id=?', (uid, eid)).fetchone()
    if not e:
        raise HTTPException(404, 'Работа не найдена')
    return e


from exam_clock import closed as exam_closed, remaining as exam_remaining, status as exam_status


def active(c, uid, eid=None):
    e = owned_exam(c, uid, eid)
    if not e:
        raise HTTPException(400, 'Экзамен не начат')
    if exam_closed(e):
        raise HTTPException(409, 'Экзамен завершён')
    if e['paused_remaining'] is not None:
        raise HTTPException(
            409, 'Работа приостановлена. Откройте её из списка работ для продолжения'
        )
    return e


@app.post('/api/register')
async def register(request: Request):
    v = await request.json()
    first, last = student_names(v)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if not c.execute('SELECT registration FROM settings').fetchone()[0]:
            raise HTTPException(403, 'Регистрация закрыта')
        created = create_student(c, first, last, registration_class(v))
        code = created['access_code']
    from fastapi.responses import JSONResponse

    return JSONResponse(
        {'ok': True, 'first_name': first, 'last_name': last, 'access_code': code},
        headers={'Cache-Control': 'no-store'},
    )


def student_names(v):
    first, last = v.get('first_name', ''), v.get('last_name', '')
    if (
        not isinstance(first, str)
        or not isinstance(last, str)
        or not (1 <= len(first.strip()) <= 100 and 1 <= len(last.strip()) <= 100)
    ):
        raise HTTPException(400, 'Укажите имя и фамилию: каждое поле от 1 до 100 символов')
    return ' '.join(first.split()), ' '.join(last.split())


def registration_class(values):
    number = str(values.get('class_number', '')).strip()
    letter = values.get('class_letter', '')
    if not number and letter == '':
        return ''
    if number not in tuple(map(str, range(1, 12))) or letter not in ('А', 'Б', 'В', 'Г', 'Д'):
        raise HTTPException(400, 'Укажите номер класса от 1 до 11 и букву от А до Д')
    return number + letter


def create_student(c, first, last, class_name=''):
    uid = c.execute(
        'SELECT COALESCE(MAX(id),0)+1 FROM (SELECT id FROM users UNION ALL SELECT id FROM deleted_users)'
    ).fetchone()[0]
    code = issue_student_code(c)
    c.execute(
        "INSERT INTO users(id,login,name,password,role,first_name,last_name,created_at,access_code,class_name) VALUES(?,?,?,'','student',?,?,?,?,?)",
        (
            uid,
            'student_' + secrets.token_hex(16),
            last + ' ' + first,
            first,
            last,
            time.time(),
            code,
            class_name,
        ),
    )
    return {'id': uid, 'first_name': first, 'last_name': last, 'access_code': code}


def name_key(value):
    return ' '.join(value.split()).casefold().replace('ё', 'е')


from routes_roster import build_roster_router

app.include_router(build_roster_router(db, user, create_student, student_names, name_key))


from routes_work_actions import build_work_actions_router

app.include_router(build_work_actions_router(db, user))


app.include_router(build_feedback_router(db, user, checked_answer, issue_variant_code))


app.include_router(
    build_variant_router(
        db,
        user,
        issue_variant_code,
        lambda c, tid: remove_unused_task_files(c, tid),
        lambda files: cleanup_files(files),
    )
)


@app.post('/api/login')
async def login(request: Request):
    v = await request.json()
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if 'first_name' in v or 'last_name' in v or 'access_code' in v:
            last, code = v.get('last_name', ''), v.get('access_code', '')
            if (
                not isinstance(last, str)
                or not 1 <= len(last.strip()) <= 100
                or not isinstance(code, str)
                or len(code) != 5
                or not all('0' <= char <= '9' for char in code)
            ):
                raise HTTPException(400, 'Для входа укажите фамилию и пятизначный цифровой код')
            u = c.execute(
                "SELECT * FROM users WHERE access_code=? AND role='student'", (code,)
            ).fetchone()
            if not u or name_key(u['last_name']) != name_key(last):
                raise HTTPException(401, 'Неверная фамилия или код')
        else:
            u = c.execute(
                "SELECT * FROM users WHERE login=? AND role='teacher'", (str(v.get('login', '')),)
            ).fetchone()
            stored = u['password'] if u else password('dummy')
            if (
                not hmac.compare_digest(
                    password(str(v.get('password', '')), stored.split(':')[0]), stored
                )
                or not u
            ):
                raise HTTPException(
                    401, 'Неверный логин или пароль учителя. Ученики входят по фамилии и коду.'
                )
        token = secrets.token_urlsafe(32)
        c.execute('INSERT INTO sessions VALUES(?,?,?)', (token, u['id'], time.time() + 86400))
    from fastapi.responses import JSONResponse

    r = JSONResponse({'ok': True})
    r.set_cookie('session', token, httponly=True, samesite='strict', max_age=86400)
    return r


@app.post('/api/logout')
def logout(request: Request):
    u = user(request)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        paused = False
        if u['role'] == 'student':
            for e in c.execute(
                'SELECT * FROM exams WHERE user_id=? AND finished IS NULL AND paused_remaining IS NULL',
                (u['id'],),
            ).fetchall():
                if (
                    e['mode'] == 'exam'
                    and not e['session_id']
                    and e['deadline'] != -1
                    and not exam_closed(e)
                    and exam_options(e)['pause_on_logout']
                ):
                    c.execute(
                        'UPDATE exams SET paused_remaining=? WHERE id=?',
                        (exam_remaining(e), e['id']),
                    )
                    paused = True
        if paused:
            # Другие окна этого ученика не должны продолжать писать во время паузы.
            c.execute('DELETE FROM sessions WHERE user_id=?', (u['id'],))
        else:
            c.execute('DELETE FROM sessions WHERE token=?', (request.cookies.get('session'),))
    return {'ok': True}


@app.post('/api/exams/{eid}/continue')
def continue_exam(eid: int, request: Request):
    u = user(request)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        e = owned_exam(c, u['id'], eid)
        if e['paused_remaining'] is not None and not e['finished']:
            c.execute(
                'UPDATE exams SET deadline=?,paused_remaining=NULL WHERE id=?',
                (time.time() + e['paused_remaining'], eid),
            )
    return {'ok': True}


@app.get('/api/admin/connection')
def classroom_connection(request: Request):
    user(request, True)
    server = request.scope.get('server')
    port = server[1] if server and server[1] else load_port()
    return {'port': port, 'addresses': local_addresses()}


@app.get('/api/me')
def me(request: Request):
    u = user(request)
    return {
        k: u[k] for k in ('id', 'name', 'first_name', 'last_name', 'role', 'access_code', 'theme')
    } | ({'login': u['login']} if u['role'] == 'teacher' else {})


@app.put('/api/me/theme')
def update_theme(request: Request, values: dict):
    u = user(request)
    # В соседней вкладке за это время могли войти под другим профилем.
    if values.get('user_id') != u['id']:
        raise HTTPException(409, 'Профиль изменился. Обновите страницу.')
    theme = values.get('theme')
    if theme not in ('dark', 'light'):
        raise HTTPException(400, 'Выберите светлую или тёмную тему.')
    with db() as c:
        c.execute('UPDATE users SET theme=? WHERE id=?', (theme, u['id']))
    return {'theme': theme}


@app.get('/api/admin/bank/export')
def export_bank_archive(request: Request):
    user(request, True)
    folder = Path(tempfile.mkdtemp(prefix='ege-bank-export-'))
    try:
        path = folder / 'ege-bank.zip'
        export_zip(DATA, path)
        return FileResponse(
            path,
            filename='ege-bank.zip',
            media_type='application/zip',
            background=BackgroundTask(shutil.rmtree, folder),
        )
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(
            400, 'Банк не экспортирован. Проверьте наличие всех вложений через проверку готовности'
        )


@app.post('/api/admin/bank/import')
async def import_bank_archive(request: Request, file: UploadFile = File(...)):
    user(request, True)
    copied = []
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / 'bank.zip'
        size = 0
        with path.open('wb') as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > 1024**3:
                    raise HTTPException(400, 'Архив больше 1 ГБ')
                out.write(chunk)
        try:
            document = read_zip(path, task_values, answer_layout, validate_rules)
        except HTTPException:
            raise
        except Exception as error:
            raise HTTPException(400, 'Архив банка не принят: ' + str(error)[:300])
        safety = create_backup(DATA)
        try:
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                result, copied = import_zip(c, path, document, DATA, issue_variant_code)
            return result | {'backup': safety.name}
        except Exception:
            for f in copied:
                f.unlink(missing_ok=True)
            raise HTTPException(400, 'Импорт отменён. Исходные задания и работы сохранены')


@app.get('/api/admin/readiness')
def readiness(request: Request, variant_id: int | None = None, task_id: int | None = None):
    user(request, True)
    with db() as c:
        scope = 'bank'
        practice = False
        if variant_id is not None:
            v = c.execute(
                'SELECT * FROM fixed_variants WHERE id=? AND deleted=0', (variant_id,)
            ).fetchone()
            if not v:
                raise HTTPException(404, 'Вариант не найден')
            tasks = [
                dict(t)
                for t in c.execute(
                    'SELECT t.* FROM fixed_variant_tasks f JOIN tasks t ON t.id=f.task_id WHERE f.variant_id=? ORDER BY (f.pool-1)%27,f.pool',
                    (variant_id,),
                )
            ]
            scope = 'variant'
            practice = bool(v['practice'])
        elif task_id is not None:
            t = c.execute('SELECT * FROM tasks WHERE id=?', (task_id,)).fetchone()
            if not t:
                raise HTTPException(404, 'Задание не найдено')
            tasks = [dict(t)]
            scope = 'task'
        else:
            tasks = [
                dict(t)
                for t in c.execute(
                    'SELECT * FROM tasks WHERE enabled=1 AND deleted=0 ORDER BY pool,id'
                )
            ]
        return check_ready(c, DATA, tasks, scope, practice)


@app.get('/api/admin/readiness/variants')
def readiness_variants(request: Request):
    user(request, True)
    with db() as c:
        return [
            dict(row)
            for row in c.execute(
                'SELECT id,title,variant_code FROM fixed_variants WHERE deleted=0 ORDER BY id DESC'
            )
        ]


@app.get('/api/admin/preview')
def preview(request: Request, variant_id: int | None = None, task_id: int | None = None):
    user(request, True)
    with db() as c:
        if variant_id is not None:
            v = c.execute(
                'SELECT * FROM fixed_variants WHERE id=? AND deleted=0', (variant_id,)
            ).fetchone()
            if not v:
                raise HTTPException(404, 'Вариант не найдено')
            rows = c.execute(
                'SELECT f.pool,t.* FROM fixed_variant_tasks f JOIN tasks t ON t.id=f.task_id WHERE f.variant_id=? ORDER BY (f.pool-1)%27,f.pool',
                (variant_id,),
            ).fetchall()
            title = v['title']
        elif task_id is not None:
            row = c.execute('SELECT * FROM tasks WHERE id=?', (task_id,)).fetchone()
            if not row:
                raise HTTPException(404, 'Задание не найдено')
            rows = [row]
            title = row['title']
        else:
            raise HTTPException(400, 'Выберите задание или вариант')
        tasks = []
        files = []
        for row in rows:
            tasks.append(
                {
                    k: row[k]
                    for k in ('id', 'pool', 'title', 'body', 'kind', 'answer_rows', 'answer_cols')
                }
            )
            files.extend(
                file_info(f)
                for f in c.execute(
                    'SELECT id,name,task_id FROM files WHERE task_id=?', (row['id'],)
                )
            )
        return {'title': title, 'tasks': tasks, 'files': files}


def analytics_data(
    request,
    session_id,
    day,
    include_running,
    mode,
    include_details=False,
    class_name=None,
    subgroup=None,
    variant_id=None,
):
    user(request, True)
    if mode not in ('exam', 'training', 'practice'):
        raise HTTPException(400, 'Неизвестный режим')
    if day:
        try:
            datetime.datetime.strptime(day, '%Y-%m-%d')
        except ValueError:
            raise HTTPException(400, 'Дата должна иметь формат ГГГГ-ММ-ДД')
    with db() as c:
        if (
            session_id is not None
            and not c.execute('SELECT 1 FROM exam_sessions WHERE id=?', (session_id,)).fetchone()
        ):
            raise HTTPException(404, 'Сессия не найдена')
        return analytics_report(
            c,
            checked_answer,
            time.time(),
            session_id,
            day,
            include_running,
            mode,
            include_details,
            class_name,
            subgroup,
            variant_id,
        )


@app.get('/api/admin/analytics/preparations')
def analytics_preparations(request: Request):
    user(request, True)
    with db() as c:
        return [
            dict(row)
            for row in c.execute(
                'SELECT v.id,v.title FROM fixed_variants v WHERE v.practice=1 AND '
                '(v.deleted=0 OR EXISTS (SELECT 1 FROM exams e WHERE e.fixed_variant_id=v.id)) '
                'ORDER BY v.id DESC'
            )
        ]


@app.get('/api/admin/analytics')
def analytics(
    request: Request,
    session_id: int | None = None,
    day: str | None = None,
    include_running: bool = False,
    mode: str = 'exam',
    class_name: Placement = None,
    subgroup: Placement = None,
    variant_id: int | None = Query(None, ge=1, le=2**63 - 1),
):
    return analytics_data(
        request,
        session_id,
        day,
        include_running,
        mode,
        class_name=class_name,
        subgroup=subgroup,
        variant_id=variant_id,
    )


@app.get('/api/admin/analytics/export')
def export_analytics(
    request: Request,
    kind: str = 'matrix',
    session_id: int | None = None,
    day: str | None = None,
    include_running: bool = False,
    mode: str = 'exam',
    class_name: Placement = None,
    subgroup: Placement = None,
    variant_id: int | None = Query(None, ge=1, le=2**63 - 1),
):
    if kind not in ('matrix', 'details', 'statistics', 'xlsx'):
        raise HTTPException(400, 'Неизвестный вид ведомости')
    data = analytics_data(
        request,
        session_id,
        day,
        include_running,
        mode,
        include_details=kind in ('details', 'xlsx'),
        class_name=class_name,
        subgroup=subgroup,
        variant_id=variant_id,
    )
    if kind == 'xlsx':
        return Response(
            answers_xlsx(data),
            media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            headers={
                'Content-Disposition': f'attachment; filename="ege-{mode}-answers.xlsx"',
                'Cache-Control': 'no-store',
            },
        )
    return Response(
        csv_report(data, kind),
        media_type='text/csv; charset=utf-8',
        headers={
            'Content-Disposition': 'attachment; filename="ege-' + mode + '-' + kind + '.csv"',
            'Cache-Control': 'no-store',
        },
    )


app.include_router(build_exam_session_router(DATA, db, user))


@app.post('/api/exams/{eid}/heartbeat')
def exam_heartbeat(eid: int, request: Request):
    u = user(request)
    with db() as c:
        e = owned_exam(c, u['id'], eid)
        c.execute('UPDATE exams SET last_seen=? WHERE id=?', (time.time(), eid))
    closed = exam_closed(e)
    return {
        'closed': closed,
        'deadline': e['deadline'],
        'remaining': exam_remaining(e),
    }


app.include_router(build_backup_router(DATA, user))


@app.post('/api/admin/profile')
async def teacher_profile(request: Request):
    u = user(request, True)
    v = await request.json()
    if not hmac.compare_digest(
        password(str(v.get('old', '')), u['password'].split(':')[0]), u['password']
    ):
        raise HTTPException(400, 'Неверный текущий пароль')
    login = v.get('login', '')
    new = v.get('new', '')
    if (
        not isinstance(login, str)
        or not 1 <= len(login.strip()) <= 100
        or any(ch.isspace() for ch in login.strip())
    ):
        raise HTTPException(400, 'Логин: 1–100 символов без пробелов')
    if not isinstance(new, str) or (new and not 8 <= len(new) <= 200):
        raise HTTPException(400, 'Новый пароль: 8–200 символов')
    with db() as c:
        try:
            c.execute(
                'UPDATE users SET login=?,password=? WHERE id=?',
                (login.strip(), password(new) if new else u['password'], u['id']),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(409, 'Этот логин уже занят')
    return {'ok': True}


@app.post('/api/admin/scoring')
async def scoring_settings(request: Request):
    user(request, True)
    config = validate_scoring(await request.json())
    with db() as c:
        c.execute(
            'INSERT INTO scoring_settings VALUES(1,?) ON CONFLICT(id) DO UPDATE SET config=excluded.config',
            (json.dumps(config),),
        )
    return {'ok': True}


@app.post('/api/password')
async def change_password(request: Request):
    u = user(request, True)
    v = await request.json()
    if not hmac.compare_digest(
        password(str(v.get('old', '')), u['password'].split(':')[0]), u['password']
    ):
        raise HTTPException(400, 'Неверный текущий пароль')
    if not 8 <= len(str(v.get('new', ''))) <= 200:
        raise HTTPException(400, 'Пароль: 8–200 символов')
    with db() as c:
        c.execute('UPDATE users SET password=? WHERE id=?', (password(v['new']), u['id']))
    return {'ok': True}


@app.post('/api/training/start')
async def start_training(request: Request):
    u = user(request)
    if u['role'] != 'student':
        raise HTTPException(403, 'Войдите как ученик')
    v = await request.json()
    pools = v.get('pools')
    if (
        not isinstance(pools, list)
        or not pools
        or any(type(n) is not int or not 1 <= n <= 27 for n in pools)
        or len(set(pools)) != len(pools)
    ):
        raise HTTPException(400, 'Выберите номера заданий 1–27 без повторов')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        tasks = []
        group = None
        if any(n in (19, 20, 21) for n in pools):
            group = c.execute(
                'SELECT g.* FROM linked_task_groups g JOIN tasks a ON a.id=g.task19 JOIN tasks b ON b.id=g.task20 JOIN tasks d ON d.id=g.task21 WHERE g.enabled=1 AND g.deleted=0 AND a.enabled=1 AND b.enabled=1 AND d.enabled=1 AND a.deleted=0 AND b.deleted=0 AND d.deleted=0 ORDER BY RANDOM() LIMIT 1'
            ).fetchone()
            if not group:
                raise HTTPException(400, 'Нет доступной связки 19–21')
        for n in sorted(pools):
            row = c.execute(
                'SELECT id FROM tasks WHERE pool=? AND enabled=1 AND deleted=0 ORDER BY RANDOM() LIMIT 1',
                (n,),
            ).fetchone()
            if not row:
                raise HTTPException(400, f'Пул {n} пуст')
            tasks.append((n, group['task' + str(n)] if n in (19, 20, 21) else row['id']))
        now = time.time()
        eid = c.execute(
            'SELECT COALESCE(MAX(id),0)+1 FROM (SELECT id FROM exams UNION ALL SELECT id FROM deleted_exams)'
        ).fetchone()[0]
        c.execute(
            "INSERT INTO exams(id,user_id,started,deadline,mode,variant_title) VALUES(?,?,?,?,'training','Самостоятельная тренировка')",
            (eid, u['id'], now, 253402300799),
        )
        snapshot_exam_settings(c, eid, practice=True)
        c.executemany(
            'INSERT INTO answers(exam_id,pool,task_id) VALUES(?,?,?)',
            [(eid, n, t) for n, t in tasks],
        )
    return {'exam_id': eid}


@app.post('/api/start')
def start(request: Request, new: bool = False):
    u = user(request)
    if u['role'] != 'student':
        raise HTTPException(403, 'Войдите как ученик')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        e = c.execute(
            'SELECT * FROM exams WHERE user_id=? AND mode="exam" AND finished IS NULL AND (paused_remaining IS NOT NULL OR deadline=-1 OR deadline>?) ORDER BY id DESC LIMIT 1',
            (u['id'], time.time()),
        ).fetchone()
        if e:
            return {'ok': True, 'exam_id': e['id']}
        latest = c.execute(
            'SELECT * FROM exams WHERE user_id=? AND mode="exam" ORDER BY id DESC LIMIT 1',
            (u['id'],),
        ).fetchone()
        if latest and not new:
            return {'ok': True, 'exam_id': latest['id']}
        s = c.execute('SELECT * FROM settings').fetchone()
        if not s['exam_open']:
            raise HTTPException(403, 'Начало экзамена закрыто')
        tasks = []
        group = c.execute("""SELECT g.* FROM linked_task_groups g
            JOIN tasks a ON a.id=g.task19 AND a.pool=19 AND a.enabled=1 AND a.deleted=0
            JOIN tasks b ON b.id=g.task20 AND b.pool=20 AND b.enabled=1 AND b.deleted=0
            JOIN tasks d ON d.id=g.task21 AND d.pool=21 AND d.enabled=1 AND d.deleted=0
            WHERE g.enabled=1 AND g.deleted=0 ORDER BY RANDOM() LIMIT 1""").fetchone()
        if not group:
            raise HTTPException(
                400,
                'Нет полной включённой связки заданий 19–21. Учитель должен создать группу с одной игровой ситуацией.',
            )
        for n in range(1, 28):
            if n in (19, 20, 21):
                tasks.append(group[f'task{n}'])
                continue
            t = c.execute(
                'SELECT id FROM tasks WHERE pool=? AND enabled=1 AND deleted=0 ORDER BY RANDOM() LIMIT 1',
                (n,),
            ).fetchone()
            if not t:
                raise HTTPException(400, f'Пул {n} пуст')
            tasks.append(t[0])
        now = time.time()
        eid = c.execute(
            'SELECT COALESCE(MAX(id),0)+1 FROM (SELECT id FROM exams UNION ALL SELECT id FROM deleted_exams)'
        ).fetchone()[0]
        c.execute(
            'INSERT INTO exams(id,user_id,started,deadline) VALUES(?,?,?,?)',
            (eid, u['id'], now, now + s['duration'] * 60),
        )
        snapshot_exam_settings(c, eid)
        c.executemany(
            'INSERT INTO answers(exam_id,pool,task_id) VALUES(?,?,?)',
            [(eid, n, t) for n, t in enumerate(tasks, 1)],
        )
    return {'ok': True, 'exam_id': eid}


@app.get('/api/notes/{eid}')
def get_notes(eid: int, request: Request):
    u = user(request)
    with db() as c:
        note_exam = owned_exam(c, u['id'], eid)
        if not note_exam:
            raise HTTPException(404, 'Работа не найдена')
        if u['role'] == 'student' and not exam_options(note_exam)['notes']:
            raise HTTPException(403, 'Заметки отключены для этой работы')
        row = c.execute('SELECT text,drawing FROM exam_notes WHERE exam_id=?', (eid,)).fetchone()
        return dict(row) if row else {'text': '', 'drawing': ''}


@app.put('/api/notes/{eid}')
async def save_notes(eid: int, request: Request):
    u = user(request)
    v = await request.json()
    text, drawing = v.get('text', ''), v.get('drawing', '')
    if (
        not isinstance(text, str)
        or len(text) > 200000
        or not isinstance(drawing, str)
        or len(drawing) > 2000000
        or (drawing and not drawing.startswith('data:image/png;base64,'))
    ):
        raise HTTPException(400, 'Заметки: текст до 200000 символов, рисунок PNG до 2 МБ')
    with db() as c:
        note_exam = owned_exam(c, u['id'], eid)
        if not note_exam:
            raise HTTPException(404, 'Работа не найдена')
        if u['role'] == 'student' and not exam_options(note_exam)['notes']:
            raise HTTPException(403, 'Заметки отключены для этой работы')
        c.execute(
            'INSERT INTO exam_notes VALUES(?,?,?) ON CONFLICT(exam_id) DO UPDATE SET text=excluded.text,drawing=excluded.drawing',
            (eid, text, drawing),
        )
    return {'ok': True}


@app.get('/api/my-exams')
def my_exams(request: Request, history_page: int | None = Query(None, ge=1)):
    u = user(request)
    history = None
    counts_sql = (
        f'(SELECT COUNT(*) FROM answers WHERE exam_id=e.id) total, {ANSWERED_COUNT} answered'
    )
    counts_columns = f', {counts_sql}' if history_page is None else ''
    with db() as c:
        # Keep page selection and answer counts on the same snapshot during teacher edits.
        c.execute('BEGIN')
        now = time.time()
        rows = c.execute(
            f"""
            SELECT e.*, s.status AS session_status, s.ends_at AS session_ends_at {counts_columns}
            FROM exams e LEFT JOIN exam_sessions s ON s.id=e.session_id
            WHERE e.user_id=? ORDER BY e.started DESC,e.id DESC
            """,
            (u['id'],),
        ).fetchall()
        settings = dict(c.execute('SELECT * FROM settings').fetchone())
        result = [dict(row) for row in rows]
        for e in result:
            e['closed'] = exam_closed(e, now)
            ended_at = e['finished'] or (e['deadline'] if e['closed'] else None)
            e['local_drafts_expired'] = bool(ended_at and now - ended_at >= 16 * 86400)
        if history_page is not None:
            completed = [e for e in result if e['closed']]
            page_size = 10
            pages = max(1, (len(completed) + page_size - 1) // page_size)
            page = min(history_page, pages)
            offset = (page - 1) * page_size
            history = {
                'page': page,
                'pages': pages,
                'started': len(result),
                'completed': len(completed),
                'expired_exam_ids': [e['id'] for e in result if e['local_drafts_expired']],
            }
            visible_ids = {e['id'] for e in completed[offset : offset + page_size]}
            result = [e for e in result if not e['closed'] or e['id'] in visible_ids]
            counts = {}
            for batch in batches(e['id'] for e in result):
                placeholders = ','.join('?' for _ in batch)
                counts.update(
                    (row['id'], dict(row))
                    for row in c.execute(
                        f'SELECT e.id, {counts_sql} FROM exams e WHERE e.id IN ({placeholders})',
                        batch,
                    )
                )
            for e in result:
                e.update(counts[e['id']])
        scoring = load_scoring(c)
        for e in result:
            session = {'status': e.pop('session_status'), 'ends_at': e.pop('session_ends_at')}
            e['status'] = (
                'Разрешено продолжить'
                if not e['closed'] and e['paused_remaining'] is None and e['resume_count']
                else exam_status(e)
            )
            e['remaining'] = exam_remaining(e, now)
            e['results_available'] = published(
                c, e, now, session=session if session['status'] else None
            )
        answer_groups = answers_by_exam(
            c, (e['id'] for e in result if e['closed'] and e['results_available'])
        )
        for e in result:
            visibility = exam_options(e)
            if e['closed'] and e['results_available']:
                answers = [checked_answer(a) for a in answer_groups.get(e['id'], [])]
                e['scoring'] = evaluate(answers, exam_scoring(e, scoring))
                if e['mode'] == 'training':
                    e['scoring']['test'] = None
                e['correct'] = sum(a['check_result'] == 'correct' for a in answers)
                e['incorrect'] = sum(a['check_result'] == 'incorrect' for a in answers)
                e['incorrect_pools'] = [
                    a['pool'] for a in answers if a['check_result'] == 'incorrect'
                ]
            if not visibility['show_score']:
                e.pop('scoring', None)
            if not visibility['show_errors']:
                for key in ('correct', 'incorrect', 'incorrect_pools'):
                    e.pop(key, None)
            e.pop('scoring_snapshot', None)
            e.pop('exam_options', None)
        assignments = [
            dict(a)
            for a in c.execute(
                'SELECT a.id,v.title,v.duration,a.assigned FROM variant_assignments a JOIN fixed_variants v ON v.id=a.variant_id WHERE a.user_id=? AND a.exam_id IS NULL AND v.deleted=0 ORDER BY a.assigned,a.id',
                (u['id'],),
            )
        ]
        sessions = [
            dict(r)
            for r in c.execute(
                "SELECT s.id,s.title,s.group_name,s.starts_at,s.ends_at,s.duration,s.status,m.exam_id FROM exam_session_members m JOIN exam_sessions s ON s.id=m.session_id WHERE m.user_id=? AND s.status<>'draft' ORDER BY s.starts_at DESC",
                (u['id'],),
            )
        ]
        for session in sessions:
            session['available'] = (
                session['status'] == 'running' and session['starts_at'] <= now < session['ends_at']
            )
            if not session['available'] and session['status'] == 'running':
                session['unavailable_reason'] = 'early' if now < session['starts_at'] else 'expired'
        deleted_exam_ids = [
            row[0]
            for row in c.execute(
                'SELECT id FROM deleted_exams WHERE user_id=? OR user_id IS NULL ORDER BY id',
                (u['id'],),
            )
        ]
    return {
        'exams': result,
        'sessions': sessions,
        'assignments': assignments,
        'exam_open': bool(settings['exam_open']),
        'deleted_exam_ids': deleted_exam_ids,
        **({'history': history} if history is not None else {}),
    }


@app.get('/api/exam')
def exam(request: Request, exam_id: int | None = None):
    u = user(request)
    with db() as c:
        e = owned_exam(c, u['id'], exam_id)
        if not e:
            return {'exam': None}
        result = dict(e)
        result['closed'] = exam_closed(e)
        visibility = exam_options(e)
        available = published(c, e)
        result['tools'] = {key: visibility[key] for key in ('python', 'notes', 'warning_minutes')}
        result['review_show_errors'] = visibility['show_errors']
        result['review_available'] = available and (
            visibility['show_errors'] or visibility['show_reference']
        )
        result.pop('scoring_snapshot', None)
        result.pop('exam_options', None)
        result['remaining'] = exam_remaining(e)
        rows = c.execute(
            'SELECT a.teacher_comment,a.training_checked,a.last_request_id,a.answer_revision,a.flagged,a.pool,a.task_id,a.text,a.program_output,a.scratch_code,a.stdin,a.recheck_expected,a.recheck_rules,t.title,t.body,t.kind,t.expected,t.answer_rows,t.answer_cols,t.grading_rules,CASE WHEN ? THEN t.solution_explanation END AS solution_explanation FROM answers a JOIN tasks t ON t.id=a.task_id WHERE exam_id=? ORDER BY (a.pool-1)%27,a.pool',
            (visibility['show_explanations'], e['id']),
        ).fetchall()
        answers = []
        for row in rows:
            a = (
                checked_answer(row)
                if (available and result['closed'])
                or (e['mode'] == 'training' and row['training_checked'])
                else dict(row)
            )
            a.pop('grading_rules', None)
            a.pop('recheck_rules', None)
            a.pop('recheck_expected', None)
            a.pop('expected')
            if not a.get('solution_explanation'):
                a.pop('solution_explanation', None)
            a.update(review_comment(e, visibility, a.pop('teacher_comment', ''), available))
            if not available or not visibility['show_errors']:
                for key in ('check_result', 'partial_score'):
                    a.pop(key, None)
            if not available or not visibility['show_reference']:
                a.pop('reference_answers', None)
            answers.append(a)
        return {
            'exam': result,
            'answers': answers,
            'files': [
                file_info(f)
                for f in c.execute(
                    'SELECT id,name,task_id,exam_id,pool FROM files WHERE exam_id=? OR task_id IN (SELECT task_id FROM answers WHERE exam_id=?)',
                    (e['id'], e['id']),
                )
            ],
        }


@app.get('/api/exam/check-all')
def check_all_after_finish(request: Request, exam_id: int | None = None):
    u = user(request)
    with db() as c:
        e = owned_exam(c, u['id'], exam_id)
        if not e:
            raise HTTPException(404, 'Работа не найдена')
        if not exam_closed(e) and e['mode'] != 'training':
            raise HTTPException(409, 'Проверка доступна только после завершения работы')
        visibility = require_review(c, e)
        answers = [
            checked_answer(a)
            for a in c.execute(
                'SELECT a.*,t.kind,t.expected,t.answer_rows,t.answer_cols,t.grading_rules FROM answers a JOIN tasks t ON t.id=a.task_id WHERE a.exam_id=? ORDER BY (a.pool-1)%27,a.pool',
                (e['id'],),
            )
        ]
        if e['mode'] == 'training':
            c.execute('UPDATE answers SET training_checked=1 WHERE exam_id=?', (e['id'],))
    return {
        'answers': [
            {
                'pool': a['pool'],
                **review_comment(e, visibility, a.get('teacher_comment', '')),
                'check_result': a['check_result'] if visibility['show_errors'] else 'hidden',
                'expected': '\n---\n'.join(a['reference_answers'])
                if visibility['show_reference']
                else '',
            }
            for a in answers
        ]
    }


@app.get('/api/exam/check/{pool}')
def check_after_finish(pool: int, request: Request, exam_id: int | None = None):
    u = user(request)
    with db() as c:
        e = owned_exam(c, u['id'], exam_id)
        if not e:
            raise HTTPException(404, 'Работа не найдена')
        if not e:
            raise HTTPException(404, 'Работа не найдена')
        if not exam_closed(e) and e['mode'] != 'training':
            raise HTTPException(409, 'Проверка доступна только после завершения работы')
        visibility = require_review(c, e)
        row = c.execute(
            'SELECT a.*,t.kind,t.expected,t.answer_rows,t.answer_cols,t.grading_rules FROM answers a JOIN tasks t ON t.id=a.task_id WHERE a.exam_id=? AND a.pool=?',
            (e['id'], pool),
        ).fetchone()
        if not row:
            raise HTTPException(404, 'Задание не найдено')
        if e['mode'] == 'training':
            c.execute(
                'UPDATE answers SET training_checked=1 WHERE exam_id=? AND pool=?', (e['id'], pool)
            )
    checked = checked_answer(row)
    return {
        **review_comment(e, visibility, checked.get('teacher_comment', '')),
        'check_result': checked['check_result'] if visibility['show_errors'] else 'hidden',
        'expected': '\n---\n'.join(checked['reference_answers'])
        if visibility['show_reference']
        else '',
    }


@app.put('/api/exams/{eid}/flags/{pool}')
async def set_answer_flag(eid: int, pool: int, request: Request):
    u = user(request)
    v = await request.json()
    if type(v.get('flagged')) is not bool:
        raise HTTPException(400, 'Укажите отметку true/false')
    with db() as c:
        owned_exam(c, u['id'], eid)
        if not c.execute(
            'UPDATE answers SET flagged=? WHERE exam_id=? AND pool=?', (v['flagged'], eid, pool)
        ).rowcount:
            raise HTTPException(404, 'Задание не найдено')
    return {'ok': True}


@app.put('/api/answers/{pool}')
async def save(pool: int, request: Request):
    u = await run_in_threadpool(user, request)
    v = await request.json()
    return await run_in_threadpool(save_answer, pool, u['id'], v)


def save_answer(pool, user_id, v):
    value = str(v.get('text', ''))
    output = str(v.get('program_output', '')) if 'program_output' in v else None
    scratch = str(v['scratch_code']) if 'scratch_code' in v else None
    stdin = str(v['stdin']) if 'stdin' in v else None
    if any(x is not None and len(x) > 200000 for x in (value, output, scratch, stdin)):
        raise HTTPException(400, 'Ответ слишком большой')
    with answer_write_lock, db() as c:
        c.execute('BEGIN IMMEDIATE')
        e = active(c, user_id, v.get('exam_id'))
        if 'exam_id' in v and v['exam_id'] != e['id']:
            raise HTTPException(409, 'Работа изменилась. Обновите страницу')
        existing = c.execute(
            'SELECT answer_revision,last_request_id FROM answers WHERE exam_id=? AND pool=?',
            (e['id'], pool),
        ).fetchone()
        if not existing:
            raise HTTPException(404, 'Задание не найдено')
        request_id = v.get('request_id')
        if request_id is not None and (
            not isinstance(request_id, str) or not 1 <= len(request_id) <= 100
        ):
            raise HTTPException(400, 'Некорректный идентификатор сохранения')
        if request_id and request_id == existing['last_request_id']:
            return {'ok': True, 'answer_revision': existing['answer_revision']}
        if 'base_revision' in v and (
            type(v['base_revision']) is not int or v['base_revision'] != existing['answer_revision']
        ):
            raise HTTPException(
                409, 'Ответ изменён в другом окне. Сравните локальный черновик с серверным ответом'
            )
        cur = c.execute(
            """UPDATE answers SET training_checked=0,answer_revision=answer_revision+1,last_request_id=?,
            score=CASE WHEN text<>? OR (program_output<>COALESCE(?,program_output) AND task_id IN (SELECT id FROM tasks WHERE kind='code')) THEN NULL ELSE score END,
            text=?,program_output=COALESCE(?,program_output),scratch_code=COALESCE(?,scratch_code),stdin=COALESCE(?,stdin)
            WHERE exam_id=? AND pool=?""",
            (request_id, value, output, value, output, scratch, stdin, e['id'], pool),
        )
        if not cur.rowcount:
            raise HTTPException(404, 'Задание не найдено')
        c.execute(
            'UPDATE exams SET last_saved=?,last_seen=? WHERE id=?',
            (time.time(), time.time(), e['id']),
        )
    return {'ok': True, 'answer_revision': existing['answer_revision'] + 1}


@app.post('/api/finish')
def finish(request: Request, exam_id: int | None = None):
    u = user(request)
    with db() as c:
        e = owned_exam(c, u['id'], exam_id)
        if not e:
            raise HTTPException(404, 'Работа не найдена')
        c.execute(
            'UPDATE exams SET finished=COALESCE(finished,CASE WHEN deadline=-1 THEN ? ELSE MIN(deadline,?) END),paused_remaining=NULL WHERE id=?',
            (time.time(), time.time(), e['id']),
        )
    return {'ok': True}


def answer_layout(v):
    try:
        rows = int(v.get('answer_rows', 0))
        cols = int(v.get('answer_cols', 0))
    except (ValueError, TypeError):
        raise HTTPException(400, 'Размер таблицы должен быть целым числом')
    if not ((rows == cols == 0) or (1 <= rows <= 50 and 1 <= cols <= 20)) or (
        rows and v.get('kind') == 'code'
    ):
        raise HTTPException(
            400, 'Таблица: 1–50 строк, 1–20 столбцов; для кода используйте обычный ответ'
        )
    return rows, cols


def task_values(v):
    try:
        pool = int(v['pool'])
        title = str(v['title'])
        body = str(v['body'])
        kind = v.get('kind', 'text')
        expected = str(v.get('expected', ''))
        assert (
            1 <= pool <= 27
            and 1 <= len(title) <= 200
            and 1 <= len(body) <= 100000
            and kind in ('text', 'number', 'code')
            and len(expected) <= 200000
        )
        return pool, title, body, kind, expected
    except (KeyError, ValueError, TypeError, AssertionError):
        raise HTTPException(
            400, 'Проверьте pool (1–27), title, body, kind (text/number/code), expected'
        )


@app.get('/api/admin')
def admin(request: Request):
    user(request, True)
    with db() as c:
        config = load_scoring(c)
        graded = {}
        for a in c.execute(
            'SELECT a.*,t.kind,t.expected,t.answer_rows,t.answer_cols,t.grading_rules FROM answers a JOIN tasks t ON t.id=a.task_id ORDER BY a.exam_id,a.pool'
        ):
            graded.setdefault(a['exam_id'], []).append(checked_answer(a))
        exams = [
            dict(e)
            for e in c.execute(
                f'SELECT e.*,(SELECT COUNT(*) FROM answers WHERE exam_id=e.id) total,u.name,u.first_name,u.last_name,{ANSWERED_COUNT} answered FROM exams e JOIN users u ON u.id=e.user_id ORDER BY e.id DESC'
            )
        ]
        for e in exams:
            e['closed'] = exam_closed(e)
            e['scoring'] = evaluate(graded.get(e['id'], []), exam_scoring(e, config), e['closed'])
            if e['mode'] == 'training':
                e['scoring']['test'] = None
            e.pop('scoring_snapshot', None)
            e.pop('exam_options', None)
        return {
            'files': [
                file_info(f)
                for f in c.execute(
                    'SELECT id,name,task_id FROM files WHERE task_id IN (SELECT id FROM tasks WHERE deleted=0)'
                )
            ],
            'tasks': [
                dict(t) for t in c.execute('SELECT * FROM tasks WHERE deleted=0 ORDER BY pool,id')
            ],
            'scoring': load_scoring(c),
            'settings': dict(c.execute('SELECT * FROM settings').fetchone()),
            'exams': exams,
        }


@app.get('/api/admin/students')
def students(request: Request):
    user(request, True)
    with db() as c:
        rows = c.execute(
            "SELECT u.id,u.name,u.first_name,u.last_name,u.created_at,u.access_code,u.class_name,u.subgroup,e.id AS exam_id,e.finished,e.deadline,e.paused_remaining FROM users u LEFT JOIN exams e ON e.id=(SELECT MAX(id) FROM exams WHERE user_id=u.id) WHERE u.role='student' ORDER BY u.last_name COLLATE NOCASE,u.first_name COLLATE NOCASE,u.id"
        ).fetchall()
        exams = {r['id']: [] for r in rows}
        for e in c.execute(
            f"SELECT (SELECT COUNT(*) FROM answers WHERE exam_id=e.id) total,e.id,e.user_id,e.started,e.deadline,e.finished,e.mode,e.paused_remaining,e.resume_count,e.variant_title,{ANSWERED_COUNT} AS answered FROM exams e JOIN users u ON u.id=e.user_id WHERE u.role='student' ORDER BY e.started DESC,e.id DESC"
        ):
            exams[e['user_id']].append(dict(e) | {'status': exam_status(e)})
    return {
        'students': [
            dict(r)
            | {
                'exams': exams[r['id']],
                'status': (
                    'Нет работы'
                    if r['exam_id'] is None
                    else 'Завершена'
                    if r['finished']
                    or (
                        r['deadline'] != -1
                        and r['paused_remaining'] is None
                        and time.time() >= r['deadline']
                    )
                    else 'Приостановлена'
                    if r['paused_remaining'] is not None
                    else 'В работе'
                ),
            }
            for r in rows
        ]
    }


@app.put('/api/admin/students/{uid}')
async def edit_student(uid: int, request: Request):
    user(request, True)
    first, last = student_names(await request.json())
    with db() as c:
        if not c.execute(
            "UPDATE users SET first_name=?,last_name=?,name=? WHERE id=? AND role='student'",
            (first, last, last + ' ' + first, uid),
        ).rowcount:
            raise HTTPException(404, 'Ученик не найден')
    return {'ok': True}


@app.post('/api/admin/students/{uid}/password')
def retired_student_password(uid: int, request: Request):
    user(request, True)
    raise HTTPException(410, 'Пароли учеников отменены. Вход по фамилии и пятизначному коду.')


@app.post('/api/admin/students/{uid}/access-code')
def replace_student_code(uid: int, request: Request):
    user(request, True)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if not c.execute("SELECT 1 FROM users WHERE id=? AND role='student'", (uid,)).fetchone():
            raise HTTPException(404, 'Ученик не найден')
        code = issue_student_code(c)
        c.execute('UPDATE users SET access_code=? WHERE id=?', (code, uid))
        c.execute('DELETE FROM sessions WHERE user_id=?', (uid,))
    return {'ok': True, 'access_code': code}


def remove_exam(c, eid):
    c.execute(
        'INSERT INTO deleted_exams(id,user_id) SELECT id,user_id FROM exams WHERE id=?', (eid,)
    )
    c.execute('DELETE FROM exam_notes WHERE exam_id=?', (eid,))
    c.execute('DELETE FROM feedback_practice_requests WHERE exam_id=?', (eid,))
    tasks = [
        r[0] for r in c.execute('SELECT DISTINCT task_id FROM answers WHERE exam_id=?', (eid,))
    ]
    files = [r[0] for r in c.execute('SELECT id FROM files WHERE exam_id=?', (eid,))]
    c.executemany('INSERT OR IGNORE INTO pending_file_cleanup VALUES(?)', [(fid,) for fid in files])
    c.execute('DELETE FROM files WHERE exam_id=?', (eid,))
    c.execute('DELETE FROM answers WHERE exam_id=?', (eid,))
    c.execute('UPDATE variant_assignments SET exam_id=NULL WHERE exam_id=?', (eid,))
    c.execute('DELETE FROM exams WHERE id=?', (eid,))
    for tid in tasks:
        if c.execute('SELECT 1 FROM tasks WHERE id=? AND deleted=1', (tid,)).fetchone():
            files.extend(remove_unused_task_files(c, tid))
    return files


def remove_unused_task_files(c, tid):
    if not c.execute('SELECT 1 FROM tasks WHERE id=? AND deleted=1', (tid,)).fetchone():
        return []
    if c.execute('SELECT 1 FROM answers WHERE task_id=?', (tid,)).fetchone():
        return []
    if c.execute(
        'SELECT 1 FROM fixed_variant_tasks f JOIN fixed_variants v ON v.id=f.variant_id WHERE f.task_id=? AND v.deleted=0',
        (tid,),
    ).fetchone():
        return []
    files = [r[0] for r in c.execute('SELECT id FROM files WHERE task_id=?', (tid,))]
    c.executemany('INSERT OR IGNORE INTO pending_file_cleanup VALUES(?)', [(fid,) for fid in files])
    c.execute('DELETE FROM files WHERE task_id=?', (tid,))
    return files


def cleanup_files(files):
    failed = 0
    with BACKUP_LOCK:
        with db() as c:
            pending_files = [
                row[0]
                for row in c.execute(
                    'SELECT p.id FROM pending_file_cleanup p WHERE NOT EXISTS (SELECT 1 FROM files f WHERE f.id=p.id) LIMIT 200'
                )
            ]
        removed = []
        for fid in dict.fromkeys([*files, *pending_files]):
            if Path(fid).name != fid or fid in ('', '.', '..'):
                failed += fid in files
                continue
            try:
                (DATA / 'files' / fid).unlink(missing_ok=True)
                removed.append((fid,))
            except OSError:
                failed += fid in files
        if removed:
            with db() as c:
                c.executemany('DELETE FROM pending_file_cleanup WHERE id=?', removed)
    return failed


@app.delete('/api/admin/students/{uid}')
def delete_student(uid: int, request: Request):
    user(request, True)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if not c.execute("SELECT 1 FROM users WHERE id=? AND role='student'", (uid,)).fetchone():
            raise HTTPException(404, 'Ученик не найден')
        exams = c.execute('SELECT id FROM exams WHERE user_id=?', (uid,)).fetchall()
        files = []
        for e in exams:
            files.extend(remove_exam(c, e[0]))
        c.execute('DELETE FROM variant_assignments WHERE user_id=?', (uid,))
        c.execute('DELETE FROM sessions WHERE user_id=?', (uid,))
        c.execute('DELETE FROM users WHERE id=?', (uid,))
        c.execute('INSERT INTO deleted_users VALUES(?)', (uid,))
    return {'ok': True, 'cleanup_failed': cleanup_files(files)}


@app.post('/api/admin/tasks')
async def add_task(request: Request):
    user(request, True)
    values = await request.json()
    v = task_values(values)
    layout = answer_layout(values)
    rules = validate_rules(values)
    explanation = solution_explanation(values.get('solution_explanation', ''))
    with db() as c:
        tid = c.execute(
            'INSERT INTO tasks(pool,title,body,kind,expected) VALUES(?,?,?,?,?)', v
        ).lastrowid
        c.execute(
            'UPDATE tasks SET answer_rows=?,answer_cols=?,grading_rules=?,solution_explanation=? WHERE id=?',
            (*layout, rules, explanation, tid),
        )
        save_metadata(c, tid, values)
    return {'id': tid}


def correction_ids(c, old):
    """Only follow recorded predecessors with the same statement and attachments."""

    def attachments(tid):
        files = []
        for f in c.execute('SELECT id,name FROM files WHERE task_id=?', (tid,)):
            with (DATA / 'files' / f['id']).open('rb') as stream:
                files.append((f['name'], hashlib.file_digest(stream, 'sha256').digest()))
        return sorted(files)

    ids = [old['id']]
    keys = ('pool', 'body', 'kind', 'answer_rows', 'answer_cols')
    while True:
        previous = c.execute(
            'SELECT t.* FROM tasks t JOIN task_replacements r ON t.id=r.previous_id WHERE r.next_id=?',
            (ids[-1],),
        ).fetchall()
        if len(previous) != 1:
            break
        prior = previous[0]
        if prior['id'] in ids or any(prior[k] != old[k] for k in keys):
            break
        try:
            if attachments(prior['id']) != attachments(ids[-1]):
                break
        except OSError:
            break
        ids.append(prior['id'])
    return ids


def correct_shared_task(c, old, task, rules, values, regrade):
    ids = correction_ids(c, old)
    marks = ','.join('?' for _ in ids)
    answers = c.execute(
        f'SELECT exam_id,pool,score FROM answers WHERE task_id IN ({marks}) ORDER BY exam_id,pool',
        ids,
    ).fetchall()
    variants = c.execute(
        f'SELECT DISTINCT variant_id FROM fixed_variant_tasks WHERE task_id IN ({marks}) ORDER BY variant_id',
        ids,
    ).fetchall()
    can_grade = bool(answer_references(task[4], rules))
    preview = dict(
        works=len({a['exam_id'] for a in answers}),
        manual=sum(a['score'] is not None for a in answers),
        versions=len(ids),
        variants=len(variants),
        regrade=regrade,
        automatic=can_grade,
        typo=task[2] != old['body'],
    )
    if answers or variants or len(ids) > 1 or preview['typo']:
        scope = [
            ids,
            old['revision'],
            task,
            rules,
            regrade,
            [tuple(a) for a in answers],
            [row[0] for row in variants],
        ]
        token = hashlib.sha256(json.dumps(scope).encode()).hexdigest()
        if not values.get('confirmation'):
            return {'preview': preview | {'token': token}}
        if values['confirmation'] != token:
            raise HTTPException(
                409, 'Состав работ или оценки изменились. Проверьте данные ещё раз.'
            )
    if regrade:
        # Store an explicit exception only for existing attempts with manual grading.
        auto_rules = json.dumps(json.loads(rules) | {'auto_correction': True}, ensure_ascii=False)
        config = load_scoring(c)
        exams = c.execute(
            f'SELECT DISTINCT e.id,e.scoring_snapshot FROM exams e JOIN answers a ON a.exam_id=e.id WHERE a.task_id IN ({marks})',
            ids,
        )
        for exam in exams:
            manual = exam_scoring(exam, config)['tasks'][old['pool'] - 1]['mode'] == 'manual'
            c.execute(
                f'UPDATE answers SET recheck_expected=NULL,recheck_rules=?,score=CASE WHEN ? THEN NULL ELSE score END WHERE exam_id=? AND task_id IN ({marks})',
                (auto_rules if manual and can_grade else None, can_grade, exam['id'], *ids),
            )
    for prior in ids[1:]:
        if regrade:
            c.execute(
                'UPDATE tasks SET expected=?,grading_rules=?,revision=revision+1 WHERE id=?',
                (task[4], rules, prior),
            )
        if preview['typo']:
            c.execute('UPDATE tasks SET body=?,revision=revision+1 WHERE id=?', (task[2], prior))
    describe('Исправлено задание в связанных работах', ids)
    return {'corrected': preview}


@app.put('/api/admin/tasks/{tid}')
async def edit_task(tid: int, request: Request):
    user(request, True)
    values = await request.json()
    task = task_values(values)
    layout = answer_layout(values)
    rules = validate_rules(values)
    copied = []
    try:
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            old = c.execute('SELECT * FROM tasks WHERE id=? AND deleted=0', (tid,)).fetchone()
            if not old:
                raise HTTPException(404, 'Задание не найдено')
            metadata = metadata_values(dict(old) | values)
            if task[0] != old['pool']:
                raise HTTPException(
                    400,
                    'Номер пула при редактировании не меняется. Создайте задание в другом пуле.',
                )
            if 'revision' in values and values['revision'] != old['revision']:
                raise HTTPException(
                    409, 'Задание уже изменено. Обновите страницу перед сохранением.'
                )
            mode = values.get('edit_mode')
            if mode and task[2] == old['body'].replace('\r\n', '\n').replace('\r', '\n'):
                task = (*task[:2], old['body'], *task[3:])
            same_format = task[3] == old['kind'] and layout == (
                old['answer_rows'],
                old['answer_cols'],
            )
            typo = task[2] != old['body']
            if mode == 'typo' and not same_format:
                raise HTTPException(
                    400, 'Изменение формата требует новой версии. Снимите отметку об опечатке.'
                )
            correct = same_format and (mode == 'typo' or (mode == 'correct' and not typo))
            if not correct and values.get('sync_previous') is True:
                raise HTTPException(
                    400,
                    'Для перепроверки сохраните исходный формат и условие или подтвердите исправление опечатки.',
                )
            if correct and values.get('revision') != old['revision']:
                raise HTTPException(409, 'Обновите задание перед исправлением.')
            regrade = (
                task[4] != old['expected']
                or json.loads(rules) != json.loads(validate_rules(dict(old), check_table=False))
                or values.get('sync_previous') is True
            )
            if (
                not regrade
                and not typo
                and same_format
                and task[1] == old['title']
                and metadata == metadata_values(dict(old))
            ):
                return {'id': tid, 'versioned': False, 'unchanged': True}
            protected = bool(
                c.execute(
                    'SELECT 1 FROM answers WHERE task_id=? UNION ALL SELECT 1 FROM fixed_variant_tasks WHERE task_id=? LIMIT 1',
                    (tid, tid),
                ).fetchone()
            )
            correction = {}
            if correct and (regrade or typo):
                correction = correct_shared_task(c, old, task, rules, values, regrade)
                if 'preview' in correction:
                    return correction
            if not protected or correct:
                c.execute(
                    'UPDATE tasks SET title=?,body=?,kind=?,expected=?,revision=revision+1 WHERE id=?',
                    (*task[1:], tid),
                )
                result = {'id': tid, 'versioned': False, **correction}
            else:
                newid = c.execute(
                    'INSERT INTO tasks(pool,title,body,kind,expected,enabled) VALUES(?,?,?,?,?,?)',
                    (*task, old['enabled']),
                ).lastrowid
                c.execute(
                    'UPDATE tasks SET source_url=?,source_id=?,solution_explanation=? WHERE id=?',
                    (old['source_url'], old['source_id'], old['solution_explanation'], newid),
                )
                for f in c.execute('SELECT * FROM files WHERE task_id=?', (tid,)).fetchall():
                    fid = secrets.token_hex(24)
                    copied.append(fid)
                    if not (DATA / 'files' / f['id']).is_file():
                        raise HTTPException(
                            409, 'Не найден исходный файл задания. Редактирование отменено.'
                        )
                    shutil.copyfile(DATA / 'files' / f['id'], DATA / 'files' / fid)
                    c.execute(
                        'INSERT INTO files(id,name,size,task_id) VALUES(?,?,?,?)',
                        (fid, f['name'], f['size'], newid),
                    )
                groups = c.execute(
                    'SELECT * FROM linked_task_groups WHERE deleted=0 AND (task19=? OR task20=? OR task21=?)',
                    (tid, tid, tid),
                ).fetchall()
                for g in groups:
                    ids = [newid if g[f'task{n}'] == tid else g[f'task{n}'] for n in (19, 20, 21)]
                    if all(
                        c.execute('SELECT 1 FROM tasks WHERE id=? AND deleted=0', (i,)).fetchone()
                        for i in ids
                    ):
                        c.execute(
                            'INSERT OR IGNORE INTO linked_task_groups(title,task19,task20,task21,enabled) VALUES(?,?,?,?,?)',
                            (g['title'][:175] + ' · новая редакция', *ids, g['enabled']),
                        )
                c.execute(
                    'UPDATE tasks SET deleted=1,enabled=0,revision=revision+1 WHERE id=?', (tid,)
                )
                c.execute('INSERT INTO task_replacements VALUES(?,?)', (tid, newid))
                result = {'id': newid, 'previous_id': tid, 'versioned': True}
            c.execute(
                'UPDATE tasks SET answer_rows=?,answer_cols=?,grading_rules=? WHERE id=?',
                (*layout, rules, result['id']),
            )
            save_metadata(c, result['id'], dict(old) | values)
        return result
    except Exception:
        cleanup_files(copied)
        raise


@app.put('/api/admin/tasks/{tid}/explanation')
async def edit_explanation(tid: int, request: Request):
    user(request, True)
    values = await request.json()
    explanation = solution_explanation(values.get('solution_explanation'))
    with db() as c:
        updated = c.execute(
            'UPDATE tasks SET solution_explanation=? WHERE id=?', (explanation, tid)
        )
        if not updated.rowcount:
            raise HTTPException(404, 'Задание не найдено')
    return {'ok': True}


@app.get('/api/admin/fixed-variants')
def fixed_variants(request: Request):
    user(request, True)
    with db() as c:
        variants = []
        for row in c.execute(
            'SELECT * FROM fixed_variants WHERE deleted=0 ORDER BY id DESC'
        ).fetchall():
            v = dict(row)
            v['tasks'] = [
                dict(t)
                for t in c.execute(
                    'SELECT f.pool,t.id,t.title,t.body,t.kind,t.expected,t.answer_rows,t.answer_cols,t.solution_explanation FROM fixed_variant_tasks f JOIN tasks t ON t.id=f.task_id WHERE f.variant_id=? ORDER BY (f.pool-1)%27,f.pool',
                    (v['id'],),
                )
            ]
            triple = [t['id'] for t in v['tasks'] if t['pool'] in (19, 20, 21)]
            v['linked_group_valid'] = (
                bool(v.get('practice'))
                or len(triple) == 3
                and bool(
                    c.execute(
                        'SELECT 1 FROM linked_task_groups WHERE task19=? AND task20=? AND task21=?',
                        tuple(triple),
                    ).fetchone()
                )
            )
            v['files'] = [
                file_info(f)
                for f in c.execute(
                    'SELECT id,name,task_id FROM files WHERE task_id IN (SELECT task_id FROM fixed_variant_tasks WHERE variant_id=?)',
                    (v['id'],),
                )
            ]
            v['assignments'] = [
                dict(a)
                for a in c.execute(
                    'SELECT a.id,a.exam_id,u.name FROM variant_assignments a JOIN users u ON u.id=a.user_id WHERE a.variant_id=? ORDER BY u.name',
                    (v['id'],),
                )
            ]
            variants.append(v)
        pupils = [
            dict(s)
            for s in c.execute("SELECT id,name FROM users WHERE role='student' ORDER BY name,id")
        ]
    return {'variants': variants, 'students': pupils}


@app.get('/api/admin/linked-groups')
def linked_groups(request: Request):
    user(request, True)
    with db() as c:
        groups = []
        for row in c.execute(
            'SELECT * FROM linked_task_groups WHERE deleted=0 ORDER BY id DESC'
        ).fetchall():
            g = dict(row)
            g['tasks'] = [
                dict(t)
                for t in c.execute(
                    'SELECT id,pool,title,body,enabled,deleted FROM tasks WHERE id IN (?,?,?) ORDER BY pool',
                    (g['task19'], g['task20'], g['task21']),
                )
            ]
            g['available'] = bool(
                g['enabled']
                and len(g['tasks']) == 3
                and all(t['enabled'] and not t['deleted'] for t in g['tasks'])
            )
            groups.append(g)
    return {'groups': groups}


@app.post('/api/admin/linked-groups')
async def create_linked_group(request: Request):
    user(request, True)
    v = await request.json()
    title = v.get('title', '')
    ids = v.get('task_ids')
    if (
        not isinstance(title, str)
        or not 1 <= len(title.strip()) <= 200
        or not isinstance(ids, list)
        or len(ids) != 3
        or any(type(t) is not int for t in ids)
    ):
        raise HTTPException(
            400, 'Укажите название группы и три номера заданий в порядке 19, 20, 21'
        )
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        for pool, tid in zip((19, 20, 21), ids):
            if not c.execute(
                'SELECT 1 FROM tasks WHERE id=? AND pool=? AND enabled=1 AND deleted=0', (tid, pool)
            ).fetchone():
                raise HTTPException(400, f'Задание №{tid} недоступно или не из пула {pool}')
        previous = c.execute(
            'SELECT id,deleted FROM linked_task_groups WHERE task19=? AND task20=? AND task21=?',
            tuple(ids),
        ).fetchone()
        if previous:
            if not previous['deleted']:
                raise HTTPException(
                    409, 'Эта тройка уже связана. При необходимости включите существующую группу.'
                )
            gid = previous['id']
            c.execute(
                'UPDATE linked_task_groups SET title=?,enabled=1,deleted=0 WHERE id=?',
                (title.strip(), gid),
            )
        else:
            gid = c.execute(
                'INSERT INTO linked_task_groups(title,task19,task20,task21) VALUES(?,?,?,?)',
                (title.strip(), *ids),
            ).lastrowid
    return {'id': gid}


@app.post('/api/admin/linked-groups/{gid}/toggle')
def toggle_linked_group(gid: int, request: Request):
    user(request, True)
    with db() as c:
        if not c.execute(
            'UPDATE linked_task_groups SET enabled=1-enabled WHERE id=? AND deleted=0', (gid,)
        ).rowcount:
            raise HTTPException(404, 'Группа не найдена')
    return {'ok': True}


@app.delete('/api/admin/linked-groups/{gid}')
def delete_linked_group(gid: int, request: Request):
    user(request, True)
    with db() as c:
        if not c.execute(
            'UPDATE linked_task_groups SET deleted=1,enabled=0 WHERE id=? AND deleted=0', (gid,)
        ).rowcount:
            raise HTTPException(404, 'Группа не найдена')
    return {'ok': True}


@app.post('/api/admin/practice')
async def create_practice(request: Request):
    user(request, True)
    v = await request.json()
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        return create_practice_variant(c, v, issue_variant_code)


@app.post('/api/admin/fixed-variants')
async def create_fixed_variant(request: Request):
    user(request, True)
    v = await request.json()
    if not isinstance(v, dict):
        raise HTTPException(400, 'Ожидается объект варианта')
    title = v.get('title', '')
    duration = v.get('duration', 235)
    if (
        not isinstance(title, str)
        or not 1 <= len(title.strip()) <= 200
        or type(duration) is not int
        or not 0 <= duration <= 1440
    ):
        raise HTTPException(400, 'Укажите название (1–200 символов) и длительность (1–1440 минут)')
    if ('task_ids' in v) == ('tasks' in v):
        raise HTTPException(400, 'Укажите либо task_ids, либо tasks: ровно 27 заданий')
    values = None
    if 'tasks' in v:
        if not isinstance(v['tasks'], list) or len(v['tasks']) != 27:
            raise HTTPException(400, 'Нужно ровно 27 заданий')
        values = [task_values(t) for t in v['tasks']]
        extras = {int(t['pool']): (answer_layout(t), validate_rules(t), t) for t in v['tasks']}
        if sorted(t[0] for t in values) != list(range(1, 28)):
            raise HTTPException(400, 'Должно быть одно задание из каждого пула 1–27')
        values.sort(key=lambda t: t[0])
    else:
        ids = v['task_ids']
        if not isinstance(ids, list) or len(ids) != 27 or any(type(t) is not int for t in ids):
            raise HTTPException(400, 'task_ids — список из 27 номеров заданий по порядку пулов')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if values:
            ids = [
                c.execute(
                    'INSERT INTO tasks(pool,title,body,kind,expected) VALUES(?,?,?,?,?)', t
                ).lastrowid
                for t in values
            ]
            for pool, tid in enumerate(ids, 1):
                layout, rules, details = extras[pool]
                save_metadata(c, tid, details)
                c.execute(
                    'UPDATE tasks SET answer_rows=?,answer_cols=?,grading_rules=? WHERE id=?',
                    (*layout, rules, tid),
                )
            c.execute(
                'INSERT INTO linked_task_groups(title,task19,task20,task21) VALUES(?,?,?,?)',
                (title.strip()[:180] + ' · 19–21', *ids[18:21]),
            )
        else:
            for pool, tid in enumerate(ids, 1):
                if not c.execute(
                    'SELECT 1 FROM tasks WHERE id=? AND pool=? AND enabled=1 AND deleted=0',
                    (tid, pool),
                ).fetchone():
                    raise HTTPException(
                        400, f'Задание №{tid} недоступно или не относится к пулу {pool}'
                    )
            if not c.execute(
                'SELECT 1 FROM linked_task_groups WHERE task19=? AND task20=? AND task21=? AND deleted=0',
                tuple(ids[18:21]),
            ).fetchone():
                raise HTTPException(
                    400,
                    'Задания 19–21 выбраны из разных или несвязанных групп. Сначала создайте связку одной игровой ситуации.',
                )
        code = issue_variant_code(c)
        vid = c.execute(
            'INSERT INTO fixed_variants(title,duration,created,variant_code) VALUES(?,?,?,?)',
            (title.strip(), duration, time.time(), code),
        ).lastrowid
        c.executemany(
            'INSERT INTO fixed_variant_tasks VALUES(?,?,?)',
            [(vid, n, tid) for n, tid in enumerate(ids, 1)],
        )
    return {'id': vid, 'variant_code': code}


@app.post('/api/admin/fixed-variants/{vid}/assign')
async def assign_fixed_variant(vid: int, request: Request):
    user(request, True)
    v = await request.json()
    override = explanation_policy(v.get('show_explanations'))
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if not c.execute(
            'SELECT 1 FROM fixed_variants WHERE id=? AND deleted=0', (vid,)
        ).fetchone():
            raise HTTPException(404, 'Вариант не найден')
        if v.get('all_students') is True:
            ids = [r[0] for r in c.execute("SELECT id FROM users WHERE role='student'")]
        else:
            ids = v.get('student_ids')
            if not isinstance(ids, list) or not ids or any(type(i) is not int for i in ids):
                raise HTTPException(400, 'Выберите учеников')
            ids = list(dict.fromkeys(ids))
        if not ids:
            raise HTTPException(400, 'Нет зарегистрированных учеников')
        for uid in ids:
            if not c.execute(
                "SELECT 1 FROM users WHERE id=? AND role='student'", (uid,)
            ).fetchone():
                raise HTTPException(400, 'В списке есть несуществующий ученик')
        created = 0
        for uid in ids:
            created += c.execute(
                'INSERT OR IGNORE INTO variant_assignments(variant_id,user_id,assigned,show_explanations) VALUES(?,?,?,?)',
                (vid, uid, time.time(), override),
            ).rowcount
    return {'created': created, 'already_assigned': len(ids) - created}


def begin_fixed_exam(c, uid, a):
    if a['exam_id'] is not None:
        return {'exam_id': a['exam_id']}
    if not c.execute(
        'SELECT 1 FROM fixed_variants WHERE id=? AND deleted=0', (a['variant_id'],)
    ).fetchone():
        raise HTTPException(404, 'Вариант удалён из выдачи')
    if c.execute(
        'SELECT 1 FROM exams WHERE user_id=? AND mode="exam" AND finished IS NULL AND (paused_remaining IS NOT NULL OR deadline=-1 OR deadline>?)',
        (uid, time.time()),
    ).fetchone():
        raise HTTPException(
            409, 'Сначала завершите текущую работу. Она доступна в списке «Мои работы».'
        )
    tasks = c.execute(
        'SELECT pool,task_id FROM fixed_variant_tasks WHERE variant_id=? ORDER BY pool',
        (a['variant_id'],),
    ).fetchall()
    variant = c.execute(
        'SELECT practice,show_explanations FROM fixed_variants WHERE id=?', (a['variant_id'],)
    ).fetchone()
    practice = bool(variant['practice'])
    if not tasks or (not practice and [t['pool'] for t in tasks] != list(range(1, 28))):
        raise HTTPException(400, 'Вариант неполный, обратитесь к учителю')
    now = time.time()
    eid = c.execute(
        'SELECT COALESCE(MAX(id),0)+1 FROM (SELECT id FROM exams UNION ALL SELECT id FROM deleted_exams)'
    ).fetchone()[0]
    c.execute(
        'INSERT INTO exams(id,user_id,started,deadline,fixed_variant_id,variant_title) VALUES(?,?,?,?,?,?)',
        (
            eid,
            uid,
            now,
            now + a['duration'] * 60 if a['duration'] else -1,
            a['variant_id'],
            a['title'],
        ),
    )
    override = a['show_explanations']
    snapshot_exam_settings(
        c,
        eid,
        practice=practice,
        explanations=variant['show_explanations'] if override is None else override,
    )
    c.executemany(
        'INSERT INTO answers(exam_id,pool,task_id) VALUES(?,?,?)',
        [(eid, t['pool'], t['task_id']) for t in tasks],
    )
    c.execute('UPDATE variant_assignments SET exam_id=? WHERE id=?', (eid, a['id']))
    return {'exam_id': eid}


@app.post('/api/assignments/{aid}/start')
def start_fixed_assignment(aid: int, request: Request):
    u = user(request)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        a = c.execute(
            'SELECT a.*,v.title,v.duration FROM variant_assignments a JOIN fixed_variants v ON v.id=a.variant_id WHERE a.id=? AND a.user_id=?',
            (aid, u['id']),
        ).fetchone()
        if not a:
            raise HTTPException(404, 'Назначение не найдено')
        return begin_fixed_exam(c, u['id'], a)


@app.post('/api/fixed-variants/start')
async def start_fixed_by_code(request: Request):
    u = user(request)
    if u['role'] != 'student':
        raise HTTPException(403, 'Войдите как ученик')
    values = await request.json()
    code = values.get('variant_code', '')
    if not isinstance(code, str) or len(code) != 6 or not all('0' <= char <= '9' for char in code):
        raise HTTPException(400, 'Введите шестизначный цифровой код фиксированного варианта')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        v = c.execute(
            'SELECT id FROM fixed_variants WHERE variant_code=? AND deleted=0', (code,)
        ).fetchone()
        if not v:
            raise HTTPException(404, 'Фиксированный вариант с таким кодом не найден')
        c.execute(
            'INSERT OR IGNORE INTO variant_assignments(variant_id,user_id,assigned) VALUES(?,?,?)',
            (v['id'], u['id'], time.time()),
        )
        a = c.execute(
            'SELECT a.*,v.title,v.duration FROM variant_assignments a JOIN fixed_variants v ON v.id=a.variant_id WHERE a.variant_id=? AND a.user_id=?',
            (v['id'], u['id']),
        ).fetchone()
        return begin_fixed_exam(c, u['id'], a)


@app.post('/api/admin/import')
async def import_tasks(request: Request):
    user(request, True)
    v = await request.json()
    if not isinstance(v, list) or not 1 <= len(v) <= 1000:
        raise HTTPException(400, 'Ожидается массив из 1–1000 заданий')
    values = [task_values(t) for t in v]
    extras = [(answer_layout(t), validate_rules(t), t) for t in v]
    with db() as c:
        for value, (layout, rules, details) in zip(values, extras):
            tid = c.execute(
                'INSERT INTO tasks(pool,title,body,kind,expected) VALUES(?,?,?,?,?)', value
            ).lastrowid
            c.execute(
                'UPDATE tasks SET answer_rows=?,answer_cols=?,grading_rules=? WHERE id=?',
                (*layout, rules, tid),
            )
            save_metadata(c, tid, details)
    return {'count': len(values)}


@app.post('/api/admin/tasks/{tid}/toggle')
def toggle_task(tid: int, request: Request):
    user(request, True)
    with db() as c:
        if not c.execute(
            'UPDATE tasks SET enabled=1-enabled,revision=revision+1 WHERE id=? AND deleted=0',
            (tid,),
        ).rowcount:
            raise HTTPException(404, 'Задание не найдено')
    return {'ok': True}


@app.delete('/api/admin/tasks/{tid}')
def delete_task(tid: int, request: Request):
    user(request, True)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if not c.execute(
            'UPDATE tasks SET deleted=1,enabled=0 WHERE id=? AND deleted=0', (tid,)
        ).rowcount:
            raise HTTPException(404, 'Задание не найдено')
        retained = bool(c.execute('SELECT 1 FROM answers WHERE task_id=?', (tid,)).fetchone())
        retained_variant = bool(
            c.execute(
                'SELECT 1 FROM fixed_variant_tasks f JOIN fixed_variants v ON v.id=f.variant_id WHERE f.task_id=? AND v.deleted=0',
                (tid,),
            ).fetchone()
        )
        files = remove_unused_task_files(c, tid)
    return {
        'ok': True,
        'retained_in_exams': retained,
        'retained_in_variants': retained_variant,
        'cleanup_failed': cleanup_files(files),
    }


@app.put('/api/admin/tasks/{tid}/expected')
async def set_expected(tid: int, request: Request):
    user(request, True)
    v = await request.json()
    expected = str(v.get('expected', ''))
    if len(expected) > 200000:
        raise HTTPException(400, 'Эталон слишком большой')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        task = c.execute('SELECT * FROM tasks WHERE id=? AND deleted=0', (tid,)).fetchone()
        if not task:
            raise HTTPException(404, 'Задание не найдено')
        validate_rules(dict(task) | {'expected': expected})
        c.execute('UPDATE tasks SET expected=?,revision=revision+1 WHERE id=?', (expected, tid))
    return {'ok': True}


@app.post('/api/admin/settings')
async def settings(request: Request):
    user(request, True)
    v = await request.json()
    try:
        duration = int(v['duration'])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(400, 'Неверная длительность')
    if not 1 <= duration <= 1440:
        raise HTTPException(400, 'Длительность: 1–1440 минут')
    with db() as c:
        c.execute(
            'UPDATE settings SET duration=?,registration=?,exam_open=?',
            (duration, bool(v.get('registration')), bool(v.get('exam_open'))),
        )
    return {'ok': True}


@app.post('/api/admin/exams/{eid}/recheck')
def recheck_exam(eid: int, request: Request):
    user(request, True)
    describe('Перепроверена работа', [eid])
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        e = c.execute('SELECT * FROM exams WHERE id=?', (eid,)).fetchone()
        if not e:
            raise HTTPException(404, 'Работа не найдена')
        if not exam_closed(e):
            raise HTTPException(
                409,
                'Сначала завершите работу: перепроверка доступна после сдачи или окончания времени',
            )
        config = exam_scoring(e, load_scoring(c))
        count = 0
        for a in c.execute('SELECT * FROM answers WHERE exam_id=?', (eid,)).fetchall():
            tid = a['task_id']
            seen = set()
            while tid not in seen:
                seen.add(tid)
                replacement = c.execute(
                    'SELECT next_id FROM task_replacements WHERE previous_id=?', (tid,)
                ).fetchone()
                if not replacement:
                    break
                tid = replacement['next_id']
            latest = c.execute(
                """
                SELECT replacement.expected,replacement.grading_rules
                FROM tasks original JOIN tasks replacement
                    ON replacement.answer_rows=original.answer_rows
                    AND replacement.answer_cols=original.answer_cols
                    AND replacement.kind=original.kind
                WHERE original.id=? AND replacement.id=?
                """,
                (a['task_id'], tid),
            ).fetchone()
            # Override belongs to this attempt; original condition and task stay fixed.
            if latest:
                auto = config['tasks'][(a['pool'] - 1) % 27]['mode'] == 'auto'
                rules = latest['grading_rules']
                if (
                    not auto
                    and a['recheck_rules']
                    and json.loads(a['recheck_rules']).get('auto_correction')
                ):
                    rules = json.dumps(
                        json.loads(rules) | {'auto_correction': True}, ensure_ascii=False
                    )
                    auto = bool(answer_references(latest['expected'], rules))
                c.execute(
                    'UPDATE answers SET recheck_expected=?,recheck_rules=?,score=CASE WHEN ? THEN NULL ELSE score END WHERE exam_id=? AND pool=?',
                    (latest['expected'], rules, auto, eid, a['pool']),
                )
                if auto:
                    count += 1
    return {'ok': True, 'rechecked': count}


def review_token(answer, rule, closed):
    """Bind the teacher's edit to this answer, reference and grading policy."""
    state = [
        answer[k]
        for k in (
            'exam_id',
            'pool',
            'task_id',
            'task_revision',
            'answer_revision',
            'recheck_expected',
            'recheck_rules',
            'score',
        )
    ]
    return hashlib.sha256(json.dumps([state, rule, closed], sort_keys=True).encode()).hexdigest()


@app.get('/api/admin/results/{eid}')
def results(eid: int, request: Request):
    user(request, True)
    with db() as c:
        c.execute('BEGIN')
        e = c.execute(
            """SELECT e.*,u.name,u.class_name,u.subgroup,v.title AS fixed_title
               FROM exams e JOIN users u ON u.id=e.user_id
               LEFT JOIN fixed_variants v ON v.id=e.fixed_variant_id WHERE e.id=?""",
            (eid,),
        ).fetchone()
        if not e:
            raise HTTPException(404, 'Работа не найдена')
        answers = [
            checked_answer(a)
            for a in c.execute(
                'SELECT a.*,t.revision AS task_revision,t.title,t.body,t.expected,t.kind,t.answer_rows,t.answer_cols,t.grading_rules FROM answers a JOIN tasks t ON t.id=a.task_id WHERE exam_id=? ORDER BY pool',
                (eid,),
            )
        ]
        config = exam_scoring(e, load_scoring(c))
        closed = exam_closed(e)
        summary = evaluate(answers, config, closed)
        for answer in answers:
            answer['review_token'] = review_token(
                answer, config['tasks'][(answer['pool'] - 1) % 27], closed
            )
        if e['mode'] == 'training':
            summary['test'] = None
        return {
            'review': dict(
                id=eid,
                name=e['name'],
                class_name=e['class_name'],
                subgroup=e['subgroup'],
                variant=e['fixed_title']
                or (e['variant_title'] if e['fixed_variant_id'] else '')
                or str(eid),
                status=exam_status(e),
            ),
            'mode': e['mode'],
            'closed': closed,
            'answers': answers,
            'scoring': summary,
            'publication': {
                'released': bool(e['results_released']),
                'available': published(c, e),
                'policy': exam_options(e)['release'],
            },
            'files': [
                file_info(f)
                for f in c.execute(
                    'SELECT id,name,pool,task_id,exam_id FROM files WHERE exam_id=? OR task_id IN (SELECT task_id FROM answers WHERE exam_id=?)',
                    (eid, eid),
                )
            ],
        }


@app.post('/api/admin/exams/bulk-delete')
def delete_exams(request: Request, values: dict):
    user(request, True)
    identifiers = values.get('exam_ids')
    if (
        not isinstance(identifiers, list)
        or not 1 <= len(identifiers) <= 500
        or any(type(eid) is not int or not 1 <= eid <= 2**63 - 1 for eid in identifiers)
    ):
        raise HTTPException(
            400, 'Выберите от 1 до 500 работ; номера должны быть положительными целыми числами'
        )
    identifiers = list(dict.fromkeys(identifiers))
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        placeholders = ','.join('?' for _ in identifiers)
        existing = {
            row[0]
            for row in c.execute(f'SELECT id FROM exams WHERE id IN ({placeholders})', identifiers)
        }
        describe('Удалены выбранные работы', [eid for eid in identifiers if eid in existing])
        files = []
        for eid in identifiers:
            if eid in existing:
                files.extend(remove_exam(c, eid))
    return {
        'deleted': [eid for eid in identifiers if eid in existing],
        'missing': [eid for eid in identifiers if eid not in existing],
        'cleanup_failed': cleanup_files(files),
    }


@app.delete('/api/admin/exams/{eid}')
def delete_exam(eid: int, request: Request):
    user(request, True)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if not c.execute('SELECT 1 FROM exams WHERE id=?', (eid,)).fetchone():
            raise HTTPException(404, 'Работа не найдена')
        # Never reuse a deleted id: stale teacher pages must not target a new attempt.
        files = remove_exam(c, eid)
    return {'ok': True, 'cleanup_failed': cleanup_files(files)}


@app.post('/api/admin/exams/{eid}/resume')
async def resume_exam(eid: int, request: Request):
    user(request, True)
    v = await request.json()
    minutes = v.get('minutes')
    if type(minutes) is not int or not 1 <= minutes <= 1440:
        raise HTTPException(400, 'Дополнительное время: целое число от 1 до 1440 минут')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        e = c.execute('SELECT * FROM exams WHERE id=?', (eid,)).fetchone()
        if not e:
            raise HTTPException(404, 'Работа не найдена')
        describe(
            'Разрешено продолжение без ограничения времени'
            if e['deadline'] == -1
            else f'Добавлено время: {minutes} мин.',
            [eid],
        )
        from exam_clock import extend

        deadline = extend(c, e, minutes)
    return {'ok': True, 'deadline': deadline, 'minutes': minutes}


@app.post('/api/admin/results/{eid}/{pool}')
async def grade(eid: int, pool: int, request: Request):
    user(request, True)
    v = await request.json()
    try:
        score = float(v['score'])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(400, 'Укажите балл')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if not 1 <= pool <= 729:
            raise HTTPException(400, 'Некорректный ключ задания')
        e = c.execute('SELECT * FROM exams WHERE id=?', (eid,)).fetchone()
        if not e:
            raise HTTPException(404, 'Работа не найдена')
        rule = exam_scoring(e, load_scoring(c))['tasks'][(pool - 1) % 27]
        maximum = rule['points']
        if not score.is_integer() or not 0 <= score <= maximum:
            raise HTTPException(400, f'Балл: целое число 0–{maximum}')
        answer = c.execute(
            'SELECT a.*,t.revision AS task_revision FROM answers a JOIN tasks t ON t.id=a.task_id WHERE a.exam_id=? AND a.pool=?',
            (eid, pool),
        ).fetchone()
        if not answer:
            raise HTTPException(404, 'Ответ не найден')
        if 'review_token' in v and v['review_token'] != review_token(answer, rule, exam_closed(e)):
            raise HTTPException(
                409, 'Ответ, эталон или оценка изменились. Обновите работу и сравните данные.'
            )
        c.execute('UPDATE answers SET score=? WHERE exam_id=? AND pool=?', (score, eid, pool))
        if 'review_token' in v:
            updated = dict(answer) | {'score': score}
            return {'ok': True, 'review_token': review_token(updated, rule, exam_closed(e))}
    return {'ok': True}


@app.post('/api/upload')
async def upload(
    request: Request,
    file: UploadFile = File(...),
    task_id: int | None = None,
    pool: int | None = None,
    exam_id: int | None = None,
):
    u = user(request)
    eid = None
    with db() as c:
        if task_id is not None:
            if u['role'] != 'teacher':
                raise HTTPException(403, 'Только учитель')
            if not c.execute('SELECT 1 FROM tasks WHERE id=? AND deleted=0', (task_id,)).fetchone():
                raise HTTPException(404, 'Нет задания')
        else:
            e = active(c, u['id'], exam_id)
            eid = e['id']
            if not c.execute(
                'SELECT 1 FROM answers WHERE exam_id=? AND pool=?', (eid, pool)
            ).fetchone():
                raise HTTPException(400, 'Нет задания')
    fid = secrets.token_hex(24)
    path = DATA / 'files' / fid
    size = 0
    try:
        with path.open('wb') as out:
            while chunk := await file.read(65536):
                size += len(chunk)
                if size > 20 * 1024 * 1024:
                    raise HTTPException(413, 'Максимум 20 МБ')
                out.write(chunk)
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if (
                task_id is not None
                and not c.execute(
                    'SELECT 1 FROM tasks WHERE id=? AND deleted=0', (task_id,)
                ).fetchone()
            ):
                raise HTTPException(404, 'Задание было удалено')
            if eid is not None and active(c, u['id'], eid)['id'] != eid:
                raise HTTPException(409, 'Работа была удалена. Обновите страницу')
            c.execute(
                'INSERT INTO files VALUES(?,?,?,?,?,?)',
                (fid, Path(file.filename or 'file').name[:200], size, task_id, eid, pool),
            )
    except Exception:
        path.unlink(missing_ok=True)
        raise
    finally:
        await file.close()
    return {'id': fid}


@app.get('/api/files/{fid}')
def download(fid: str, request: Request, inline: bool = False):
    u = user(request)
    with db() as c:
        f = c.execute('SELECT * FROM files WHERE id=?', (fid,)).fetchone()
        if not f:
            raise HTTPException(404, 'Нет файла')
        if u['role'] != 'teacher':
            allowed = c.execute(
                'SELECT 1 FROM exams e JOIN answers a ON a.exam_id=e.id WHERE e.user_id=? AND (e.id=? OR a.task_id=?)',
                (u['id'], f['exam_id'], f['task_id']),
            ).fetchone()
            if not allowed:
                raise HTTPException(403, 'Нет доступа')
    path = DATA / 'files' / fid
    mime = image_type(path) if inline and f['task_id'] else ''
    if inline and not mime:
        raise HTTPException(
            400, 'Встроенный просмотр доступен для изображений PNG, JPEG, GIF и WebP в условии'
        )
    if not path.is_file():
        raise HTTPException(404, 'Файл отсутствует на диске')
    return FileResponse(
        path,
        filename=f['name'],
        media_type=mime or 'application/octet-stream',
        content_disposition_type='inline' if inline else 'attachment',
        headers={'X-Content-Type-Options': 'nosniff'},
    )


@app.middleware('http')
async def runner_headers(request: Request, call_next):
    audit_token = action_context.set(None)
    try:
        response = await call_next(request)
    finally:
        action_context.reset(audit_token)
    if request.url.path in (
        '/',
        '/index.html',
        '/app.js',
        '/style.css',
        '/python-runner.js',
        '/condition-format.js',
        '/python-editor.js',
        '/python-window.js',
        '/notes.js',
        '/answer-save.js',
        '/student-tools.js',
        '/background.js',
        '/roster.js',
        '/teacher-lists.js',
        '/settings.js',
        '/source-import.js',
        '/print-view.js',
        '/print.css',
    ) or request.url.path.startswith('/api/'):
        response.headers['Cache-Control'] = 'no-store'
    if request.url.path.startswith('/vendor/pyodide/'):
        response.headers['Access-Control-Allow-Origin'] = '*'
        response.headers['Cross-Origin-Resource-Policy'] = 'cross-origin'
    return response


@app.get('/')
@app.get('/index.html')
def interface():
    html = (ROOT / 'static' / 'index.html').read_text(encoding='utf-8')
    for filename in (
        'app.js',
        'style.css',
        'python-runner.js',
        'condition-format.js',
        'python-editor.js',
        'python-window.js',
        'notes.js',
        'answer-save.js',
        'student-tools.js',
        'background.js',
        'teacher-lists.js',
        'roster.js',
        'settings.js',
        'source-import.js',
    ):
        version = hashlib.sha256((ROOT / 'static' / filename).read_bytes()).hexdigest()[:16]
        html = html.replace(f'"/{filename}"', f'"/{filename}?v={version}"')
    return Response(html, media_type='text/html', headers={'Cache-Control': 'no-store'})


@app.get('/sandbox/python-worker.mjs')
def runner_worker(request: Request):
    base = str(request.base_url).rstrip('/')
    # A dedicated worker's response policy applies to code and runtime imports.
    csp = (
        "default-src 'none'; "
        f"script-src {base}/vendor/pyodide/ 'wasm-unsafe-eval' 'unsafe-eval'; "
        f"connect-src {base}/vendor/pyodide/; worker-src 'none'; "
        "base-uri 'none'; form-action 'none'; frame-src 'none'"
    )
    return FileResponse(
        ROOT / 'static' / 'python-worker.mjs',
        media_type='text/javascript',
        headers={'Content-Security-Policy': csp, 'Cache-Control': 'no-store'},
    )


app.include_router(
    build_lists_router(db, user, checked_answer, exam_closed, file_info, recheck_exam)
)
app.include_router(
    build_source_import_router(DATA, db, user, task_values, answer_layout, image_type)
)
app.include_router(
    build_preferences_router(DATA, db, user, maintenance_service, checked_answer, exam_closed)
)
app.include_router(build_audit_router(db, user))
app.include_router(build_print_router(db, user, checked_answer, file_info))
app.mount('/', StaticFiles(directory=ROOT / 'static', html=True), name='static')
