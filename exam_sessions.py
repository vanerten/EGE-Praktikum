"""Exam session routes and task selection for assigned exams."""

import math
import time

from fastapi import APIRouter, HTTPException, Request

from backups import create_backup
from preferences import snapshot_exam_settings
from readiness import check_ready


def choose_tasks(c, variant_id):
    if variant_id is not None:
        variant = c.execute(
            'SELECT * FROM fixed_variants WHERE id=? AND deleted=0', (variant_id,)
        ).fetchone()
        if not variant:
            raise HTTPException(400, 'Вариант не найден')
        rows = c.execute(
            'SELECT pool,task_id FROM fixed_variant_tasks WHERE variant_id=? ORDER BY pool',
            (variant_id,),
        ).fetchall()
        if not rows or (
            not variant['practice'] and [r['pool'] for r in rows] != list(range(1, 28))
        ):
            raise HTTPException(400, 'Вариант неполный')
        return [(r['pool'], r['task_id']) for r in rows]
    group = c.execute(
        'SELECT g.* FROM linked_task_groups g JOIN tasks a ON a.id=g.task19 JOIN tasks b ON b.id=g.task20 JOIN tasks d ON d.id=g.task21 WHERE g.enabled=1 AND g.deleted=0 AND a.enabled=1 AND b.enabled=1 AND d.enabled=1 AND a.deleted=0 AND b.deleted=0 AND d.deleted=0 ORDER BY RANDOM() LIMIT 1'
    ).fetchone()
    if not group:
        raise HTTPException(400, 'Нет доступной связки 19–21')
    result = []
    for n in range(1, 28):
        if n in (19, 20, 21):
            tid = group['task' + str(n)]
        else:
            row = c.execute(
                'SELECT id FROM tasks WHERE pool=? AND enabled=1 AND deleted=0 ORDER BY RANDOM() LIMIT 1',
                (n,),
            ).fetchone()
            if not row:
                raise HTTPException(400, f'Пул {n} пуст')
            tid = row['id']
        result.append((n, tid))
    return result


def build_exam_session_router(data, db, user):
    router = APIRouter(prefix='/api')

    @router.get('/admin/exam-sessions')
    def list_exam_sessions(request: Request):
        user(request, True)
        with db() as c:
            return {
                'sessions': [
                    dict(r)
                    for r in c.execute(
                        'SELECT s.*,v.title AS variant_title,(SELECT COUNT(*) FROM exam_session_members WHERE session_id=s.id) participants FROM exam_sessions s LEFT JOIN fixed_variants v ON v.id=s.variant_id ORDER BY s.starts_at DESC,s.id DESC'
                    )
                ],
                'students': [
                    dict(r)
                    for r in c.execute(
                        "SELECT id,name,class_name FROM users WHERE role='student' ORDER BY last_name,first_name"
                    )
                ],
                'variants': [
                    dict(r)
                    for r in c.execute(
                        'SELECT id,title FROM fixed_variants WHERE deleted=0 ORDER BY id DESC'
                    )
                ],
            }

    @router.post('/admin/exam-sessions')
    async def create_exam_session(request: Request):
        user(request, True)
        v = await request.json()
        title = v.get('title', '')
        group = v.get('group_name', '')
        ids = v.get('student_ids')
        duration = v.get('duration')
        start = v.get('starts_at')
        end = v.get('ends_at')
        variant = v.get('variant_id')
        if (
            not isinstance(title, str)
            or not 1 <= len(title.strip()) <= 200
            or not isinstance(group, str)
            or len(group) > 100
        ):
            raise HTTPException(400, 'Укажите название и группу')
        if (
            type(duration) is not int
            or not 1 <= duration <= 1440
            or any(type(t) not in (int, float) or not math.isfinite(t) for t in (start, end))
            or not start < end
            or end - start > 31 * 86400
        ):
            raise HTTPException(
                400, 'Проверьте время: длительность 1–1440 минут, окно начала и окончания до 31 дня'
            )
        if (
            not isinstance(ids, list)
            or not ids
            or len(ids) > 1000
            or any(type(i) is not int for i in ids)
            or variant is not None
            and type(variant) is not int
        ):
            raise HTTPException(400, 'Выберите участников и вариант')
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if (
                variant is not None
                and not c.execute(
                    'SELECT 1 FROM fixed_variants WHERE id=? AND deleted=0', (variant,)
                ).fetchone()
            ):
                raise HTTPException(400, 'Вариант не найден')
            for uid in set(ids):
                if not c.execute(
                    "SELECT 1 FROM users WHERE id=? AND role='student'", (uid,)
                ).fetchone():
                    raise HTTPException(400, 'Участник не найден')
            sid = c.execute(
                'INSERT INTO exam_sessions(title,group_name,variant_id,duration,starts_at,ends_at,created) VALUES(?,?,?,?,?,?,?)',
                (title.strip(), group.strip(), variant, duration, start, end, time.time()),
            ).lastrowid
            c.executemany(
                'INSERT INTO exam_session_members(session_id,user_id) VALUES(?,?)',
                [(sid, uid) for uid in set(ids)],
            )
        return {'id': sid}

    @router.post('/admin/exam-sessions/{sid}/launch')
    def launch_exam_session(sid: int, request: Request):
        user(request, True)
        with db() as c:
            s = c.execute('SELECT * FROM exam_sessions WHERE id=?', (sid,)).fetchone()
            if not s:
                raise HTTPException(404, 'Сессия не найдена')
            if s['status'] == 'running':
                return {'ok': True, 'backup': s['backup_name']}
            if s['status'] != 'draft' or s['ends_at'] <= time.time():
                raise HTTPException(409, 'Сессию нельзя запустить: она завершена или истекло время')
            if s['variant_id'] is None:
                tasks = [
                    dict(t) for t in c.execute('SELECT * FROM tasks WHERE enabled=1 AND deleted=0')
                ]
                scope = 'bank'
                practice = False
            else:
                v = c.execute(
                    'SELECT * FROM fixed_variants WHERE id=? AND deleted=0', (s['variant_id'],)
                ).fetchone()
                tasks = [
                    dict(t)
                    for t in c.execute(
                        'SELECT t.* FROM fixed_variant_tasks f JOIN tasks t ON t.id=f.task_id WHERE variant_id=?',
                        (s['variant_id'],),
                    )
                ]
                scope = 'variant'
                practice = bool(v['practice'])
            report = check_ready(c, data, tasks, scope, practice)
            if not report['ready']:
                raise HTTPException(
                    400,
                    'Не пройдена проверка готовности: '
                    + '; '.join(i['message'] for i in report['issues'] if i['level'] == 'error'),
                )
        backup = create_backup(data)
        with db() as c:
            cur = c.execute(
                "UPDATE exam_sessions SET status='running',backup_name=? WHERE id=? AND status='draft' AND ends_at>?",
                (backup.name, sid, time.time()),
            )
            if not cur.rowcount:
                raise HTTPException(409, 'Состояние сессии изменилось. Обновите список')
        return {'ok': True, 'backup': backup.name, 'warnings': report['warnings']}

    @router.post('/admin/exam-sessions/{sid}/close')
    def close_exam_session(sid: int, request: Request):
        user(request, True)
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if not c.execute('SELECT 1 FROM exam_sessions WHERE id=?', (sid,)).fetchone():
                raise HTTPException(404, 'Сессия не найдена')
            c.execute("UPDATE exam_sessions SET status='closed' WHERE id=?", (sid,))
            c.execute(
                'UPDATE exams SET finished=COALESCE(finished,CASE WHEN deadline=-1 THEN ? ELSE MIN(deadline,?) END) WHERE session_id=?',
                (time.time(), time.time(), sid),
            )
        return {'ok': True}

    @router.get('/admin/exam-sessions/{sid}/monitor')
    def monitor_exam_session(sid: int, request: Request):
        user(request, True)
        now = time.time()
        with db() as c:
            s = c.execute('SELECT * FROM exam_sessions WHERE id=?', (sid,)).fetchone()
            if not s:
                raise HTTPException(404, 'Сессия не найдена')
            rows = c.execute(
                "SELECT u.id,u.name,e.id AS exam_id,e.started,e.deadline,e.finished,e.last_saved,e.last_seen,(SELECT COUNT(*) FROM answers a WHERE a.exam_id=e.id AND (LENGTH(TRIM(a.text,char(9)||char(10)||char(13)||' '))>0 OR a.program_output<>'')) answered,(SELECT COUNT(*) FROM answers WHERE exam_id=e.id) total FROM exam_session_members m JOIN users u ON u.id=m.user_id LEFT JOIN exams e ON e.id=m.exam_id WHERE m.session_id=? ORDER BY u.last_name,u.first_name,u.id",
                (sid,),
            ).fetchall()
            result = []
            for row in rows:
                r = dict(row)
                r['closed'] = bool(r['exam_id'] and (r['finished'] or r['deadline'] <= now))
                r['status'] = (
                    'Не приступил'
                    if not r['exam_id']
                    else 'Завершена'
                    if r['closed']
                    else 'В работе'
                )
                r['remaining'] = (
                    max(0, r['deadline'] - now) if r['exam_id'] and not r['closed'] else 0
                )
                r['online'] = bool(r['last_seen'] and now - r['last_seen'] < 45)
                result.append(r)
            return {'session': dict(s), 'students': result, 'server_time': now}

    @router.get('/my-sessions')
    def my_exam_sessions(request: Request):
        u = user(request)
        with db() as c:
            return {
                'sessions': [
                    dict(r)
                    for r in c.execute(
                        "SELECT s.id,s.title,s.group_name,s.starts_at,s.ends_at,s.duration,s.status,m.exam_id FROM exam_session_members m JOIN exam_sessions s ON s.id=m.session_id WHERE m.user_id=? AND s.status<>'draft' ORDER BY s.starts_at DESC",
                        (u['id'],),
                    )
                ],
                'server_time': time.time(),
            }

    @router.post('/exam-sessions/{sid}/start')
    def start_session_exam(sid: int, request: Request):
        u = user(request)
        if u['role'] != 'student':
            raise HTTPException(403, 'Войдите как ученик')
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            m = c.execute(
                'SELECT * FROM exam_session_members WHERE session_id=? AND user_id=?',
                (sid, u['id']),
            ).fetchone()
            if not m:
                raise HTTPException(404, 'Сессия не назначена')
            if m['exam_id']:
                return {'exam_id': m['exam_id']}
            s = c.execute('SELECT * FROM exam_sessions WHERE id=?', (sid,)).fetchone()
            now = time.time()
            if s['status'] != 'running' or not s['starts_at'] <= now < s['ends_at']:
                raise HTTPException(409, 'Сессия ещё не открыта или время завершилось')
            if c.execute(
                'SELECT 1 FROM exams WHERE user_id=? AND mode="exam" AND finished IS NULL AND (paused_remaining IS NOT NULL OR deadline=-1 OR deadline>?)',
                (u['id'], now),
            ).fetchone():
                raise HTTPException(409, 'Сначала завершите текущую работу')
            tasks = choose_tasks(c, s['variant_id'])
            eid = c.execute(
                'SELECT COALESCE(MAX(id),0)+1 FROM (SELECT id FROM exams UNION ALL SELECT id FROM deleted_exams)'
            ).fetchone()[0]
            c.execute(
                'INSERT INTO exams(id,user_id,started,deadline,fixed_variant_id,variant_title,session_id,last_seen) VALUES(?,?,?,?,?,?,?,?)',
                (
                    eid,
                    u['id'],
                    now,
                    min(s['ends_at'], now + s['duration'] * 60),
                    s['variant_id'],
                    s['title'],
                    sid,
                    now,
                ),
            )
            snapshot_exam_settings(c, eid)
            c.executemany(
                'INSERT INTO answers(exam_id,pool,task_id) VALUES(?,?,?)',
                [(eid, n, tid) for n, tid in tasks],
            )
            c.execute(
                'UPDATE exam_session_members SET exam_id=? WHERE session_id=? AND user_id=?',
                (eid, sid, u['id']),
            )
            return {'exam_id': eid}

    return router
