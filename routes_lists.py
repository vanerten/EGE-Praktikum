"""Ограниченные списки панели учителя; ответы читаются только для текущей страницы."""

import datetime
from functools import lru_cache
import math
import re
import time
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request

from data_access import answers_by_exam, files_by_task, has_answer
from answer_rules import answer_references
from scoring import TASK_COUNT, effective_rule, evaluate, load_scoring, needs_manual_review
from preferences import exam_scoring
from exam_clock import status as exam_status
from routes_roster import placement

Page = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=100)]
Search = Annotated[str, Query(max_length=200)]
Archive = Literal['active', 'archived', 'all']
Order = Literal['date-desc', 'date-asc', 'surname-asc', 'surname-desc']
StudentOrder = Literal[
    'surname-asc',
    'surname-desc',
    'class-asc',
    'class-desc',
    'subgroup-asc',
    'subgroup-desc',
    'date-desc',
    'date-asc',
]
Placement = Annotated[str | None, Query(max_length=40)]


def natural_key(value):
    return tuple(
        (1, int(part)) if part.isdecimal() else (0, part)
        for part in re.split(r'(\d+)', value.casefold().replace('ё', 'е'))
        if part
    )


def prepare(connection):
    connection.create_function('casefold', 1, lambda value: (value or '').casefold())
    connection.create_collation(
        'RUSSIAN',
        lambda a, b: (
            (a.casefold().replace('ё', 'е') > b.casefold().replace('ё', 'е'))
            - (a.casefold().replace('ё', 'е') < b.casefold().replace('ё', 'е'))
        ),
    )
    connection.create_collation(
        'SCHOOL', lambda a, b: (natural_key(a) > natural_key(b)) - (natural_key(a) < natural_key(b))
    )


def pagination(connection, source, parameters, page, page_size):
    total = connection.execute('SELECT COUNT(*) ' + source, parameters).fetchone()[0]
    pages = max(1, math.ceil(total / page_size))
    page = min(page, pages)
    return {'page': page, 'page_size': page_size, 'total': total, 'pages': pages}


def day_range(day):
    try:
        date = datetime.date.fromisoformat(day)
    except ValueError:
        raise HTTPException(422, 'Неверная дата: требуется ГГГГ-ММ-ДД') from None
    start = datetime.datetime.combine(
        date, datetime.time(), datetime.timezone(datetime.timedelta(hours=3))
    ).timestamp()
    return start, start + 86400


def build_lists_router(connect, authenticate, checked_answer, exam_closed, file_info, recheck):
    router = APIRouter(prefix='/api/admin/lists', tags=['Списки учителя'])

    @router.get('/overview')
    def overview(request: Request):
        authenticate(request, True)
        with connect() as c:
            return {
                'settings': dict(c.execute('SELECT * FROM settings').fetchone()),
                'scoring': load_scoring(c),
            }

    @router.get('/tasks')
    def tasks(
        request: Request,
        page: Page = 1,
        page_size: PageSize = 20,
        q: Search = '',
        pool: Annotated[int, Query(ge=0, le=27)] = 0,
        choices: bool = False,
        topic: Annotated[str, Query(max_length=60)] = '',
        difficulty: Literal['', 'basic', 'medium', 'hard', 'unset'] = '',
        max_minutes: Annotated[int, Query(ge=0, le=1440)] = 0,
    ):
        authenticate(request, True)
        with connect() as c:
            prepare(c)
            source = 'FROM tasks WHERE deleted=0'
            parameters = []
            if pool:
                source += ' AND pool=?'
                parameters.append(pool)
            if choices:
                source += ' AND enabled=1'
            if topic.strip():
                source += (
                    ' AND EXISTS(SELECT 1 FROM json_each(tasks.topics) WHERE casefold(value)=?)'
                )
                parameters.append(topic.strip().casefold())
            if difficulty:
                source += ' AND difficulty=?'
                parameters.append('' if difficulty == 'unset' else difficulty)
            if max_minutes:
                source += ' AND estimated_minutes<=?'
                parameters.append(max_minutes)
            if re.fullmatch(r'#[0-9]+', q.strip()):
                source += ' AND id=?'
                parameters.append(q.strip()[1:])
            elif q.strip():
                source += ' AND (instr(casefold(title),?)>0 OR CAST(id AS TEXT)=? OR EXISTS(SELECT 1 FROM json_each(tasks.topics) WHERE instr(casefold(value),?)>0))'
                parameters.extend([q.strip().casefold(), q.strip(), q.strip().casefold()])
            info = pagination(c, source, parameters, page, page_size)
            columns = (
                'id,pool,title,enabled,topics,difficulty,estimated_minutes' if choices else '*'
            )
            rows = [
                dict(r)
                for r in c.execute(
                    f'SELECT {columns} {source} ORDER BY pool,id LIMIT ? OFFSET ?',
                    [*parameters, page_size, (info['page'] - 1) * page_size],
                )
            ]
            attachments = {} if choices else files_by_task(c, [r['id'] for r in rows])
            return info | {
                'tasks': rows,
                'topics': [
                    r[0]
                    for r in c.execute(
                        'SELECT MIN(value) FROM tasks,json_each(tasks.topics) WHERE tasks.deleted=0 GROUP BY casefold(value) ORDER BY casefold(value)'
                    )
                ],
                'files': [file_info(f) for group in attachments.values() for f in group],
                'pools': {
                    r['pool']: r['n']
                    for r in c.execute(
                        'SELECT pool,COUNT(*) n FROM tasks WHERE deleted=0 GROUP BY pool'
                    )
                },
            }

    def exam_page(
        c,
        page,
        page_size,
        q,
        order,
        uid=0,
        day='',
        archive='active',
        class_name=None,
        subgroup=None,
        manual_review=False,
    ):
        prepare(c)
        source = 'FROM exams e JOIN users u ON u.id=e.user_id WHERE 1=1'
        if archive != 'all':
            source += ' AND e.archive_label' + ("=''" if archive == 'active' else "<>''")
        parameters = []
        for column, value in (('class_name', class_name), ('subgroup', subgroup)):
            if value is not None:
                source += f' AND casefold(u.{column})=?'
                parameters.append(value.strip().casefold())
        if uid:
            source += ' AND e.user_id=?'
            parameters.append(uid)
        if q.strip():
            source += ' AND (instr(casefold(u.name),?)>0 OR CAST(e.id AS TEXT)=?)'
            parameters.extend([q.strip().casefold(), q.strip()])
        if day:
            start, end = day_range(day)
            source += ' AND e.started>=? AND e.started<?'
            parameters.extend([start, end])
        config = load_scoring(c)
        if manual_review:
            now = time.time()

            @lru_cache(maxsize=32)
            def rules_for(snapshot):
                return exam_scoring({'scoring_snapshot': snapshot}, config)['tasks']

            def pending_score(snapshot, pool, score, expected, rules, override):
                rule = effective_rule(rules_for(snapshot)[(pool - 1) % TASK_COUNT], override)
                has_reference = (
                    score is None
                    and rule['mode'] == 'auto'
                    and bool(answer_references(expected, rules))
                )
                return needs_manual_review(score, rule, has_reference)

            def closed_at_request(mode, finished, deadline, paused_remaining):
                return exam_closed(
                    {
                        'mode': mode,
                        'finished': finished,
                        'deadline': deadline,
                        'paused_remaining': paused_remaining,
                    },
                    now,
                )

            c.create_function('pending_score', 6, pending_score, deterministic=True)
            c.create_function('closed_at_request', 4, closed_at_request, deterministic=True)
            source += """
                AND closed_at_request(e.mode,e.finished,e.deadline,e.paused_remaining)
                AND EXISTS (
                    SELECT 1 FROM answers a JOIN tasks t ON t.id=a.task_id
                    WHERE a.exam_id=e.id AND pending_score(
                        e.scoring_snapshot,a.pool,a.score,
                        COALESCE(a.recheck_expected,t.expected),
                        COALESCE(a.recheck_rules,t.grading_rules),a.recheck_rules
                    )
                )
            """
        sorting = {
            'date-desc': 'e.started DESC,e.id DESC',
            'date-asc': 'e.started,e.id',
            'surname-asc': 'u.last_name COLLATE RUSSIAN,u.first_name COLLATE RUSSIAN,e.started DESC,e.id DESC',
            'surname-desc': 'u.last_name COLLATE RUSSIAN DESC,u.first_name COLLATE RUSSIAN DESC,e.started DESC,e.id DESC',
        }[order]
        if order.startswith('surname-'):
            # Match the interface: Moscow days stay grouped; names sort within a day.
            sorting = 'CAST((e.started+10800)/86400 AS INTEGER) DESC,' + sorting
        info = pagination(c, source, parameters, page, page_size)
        rows = [
            dict(r)
            for r in c.execute(
                'SELECT e.*,u.name,u.first_name,u.last_name '
                + source
                + f' ORDER BY {sorting} LIMIT ? OFFSET ?',
                [*parameters, page_size, (info['page'] - 1) * page_size],
            )
        ]
        answers = answers_by_exam(c, [r['id'] for r in rows])
        for row in rows:
            graded = [checked_answer(a) for a in answers.get(row['id'], [])]
            row['closed'] = exam_closed(row)
            row['total'] = len(graded)
            row['answered'] = sum(map(has_answer, graded))
            row['scoring'] = evaluate(graded, exam_scoring(row, config), row['closed'])
            row['status'] = exam_status(row)
            if row['mode'] == 'training':
                row['scoring']['test'] = None
            row.pop('scoring_snapshot', None)
            row.pop('exam_options', None)
        return info | {'exams': rows}

    @router.get('/exams')
    def exams(
        request: Request,
        page: Page = 1,
        page_size: PageSize = 20,
        q: Search = '',
        order: Order = 'date-desc',
        day: str = '',
        archive: Archive = 'active',
        class_name: Placement = None,
        subgroup: Placement = None,
        manual_review: bool = False,
    ):
        authenticate(request, True)
        with connect() as c:
            return exam_page(
                c,
                page,
                page_size,
                q,
                order,
                day=day,
                archive=archive,
                class_name=class_name,
                subgroup=subgroup,
                manual_review=manual_review,
            ) | placement_options(c, class_name)

    def placement_options(c, class_name=None):
        classes = [
            row[0]
            for row in c.execute(
                "SELECT MIN(class_name) value FROM users WHERE role='student' AND class_name<>'' GROUP BY casefold(class_name) ORDER BY value COLLATE SCHOOL"
            )
        ]
        source = "FROM users WHERE role='student' AND subgroup<>''"
        parameters = []
        if class_name is not None:
            source += ' AND casefold(class_name)=?'
            parameters.append(class_name.strip().casefold())
        subgroups = [
            row[0]
            for row in c.execute(
                'SELECT MIN(subgroup) value '
                + source
                + ' GROUP BY casefold(subgroup) ORDER BY value COLLATE SCHOOL',
                parameters,
            )
        ]
        return {'classes': classes, 'subgroups': subgroups}

    @router.put('/students/{uid}/placement')
    def assign_placement(request: Request, uid: int, values: dict):
        authenticate(request, True)
        fields = placement(values)
        with connect() as c:
            if not c.execute(
                "UPDATE users SET class_name=?,subgroup=? WHERE id=? AND role='student'",
                (*fields, uid),
            ).rowcount:
                raise HTTPException(404, 'Ученик не найден')
        return {'ok': True, 'class_name': fields[0], 'subgroup': fields[1]}

    @router.get('/students')
    def students(
        request: Request,
        page: Page = 1,
        page_size: PageSize = 20,
        q: Search = '',
        class_name: Placement = None,
        subgroup: Placement = None,
        order: StudentOrder = 'surname-asc',
        archive: Archive = 'active',
    ):
        authenticate(request, True)
        with connect() as c:
            prepare(c)
            source = "FROM users WHERE role='student'"
            if archive != 'all':
                source += ' AND archive_label' + ("=''" if archive == 'active' else "<>''")
            parameters = []
            for column, value in (('class_name', class_name), ('subgroup', subgroup)):
                if value is not None:
                    source += f' AND casefold({column})=?'
                    parameters.append(value.strip().casefold())
            if q.strip():
                source += ' AND instr(casefold(name),?)>0'
                parameters.append(q.strip().casefold())
            info = pagination(c, source, parameters, page, page_size)
            names = 'last_name COLLATE RUSSIAN,first_name COLLATE RUSSIAN,id'
            sorting = {
                'surname-asc': names,
                'surname-desc': 'last_name COLLATE RUSSIAN DESC,first_name COLLATE RUSSIAN DESC,id',
                'class-asc': "(class_name=''),class_name COLLATE SCHOOL,(subgroup=''),subgroup COLLATE SCHOOL,"
                + names,
                'class-desc': "(class_name=''),class_name COLLATE SCHOOL DESC,(subgroup=''),subgroup COLLATE SCHOOL,"
                + names,
                'subgroup-asc': "(subgroup=''),subgroup COLLATE SCHOOL,(class_name=''),class_name COLLATE SCHOOL,"
                + names,
                'subgroup-desc': "(subgroup=''),subgroup COLLATE SCHOOL DESC,(class_name=''),class_name COLLATE SCHOOL,"
                + names,
                'date-asc': '(created_at IS NULL),created_at,id',
                'date-desc': '(created_at IS NULL),created_at DESC,id DESC',
            }[order]
            rows = [
                dict(r)
                for r in c.execute(
                    'SELECT id,name,first_name,last_name,created_at,access_code,class_name,subgroup,archive_label '
                    + source
                    + f' ORDER BY {sorting} LIMIT ? OFFSET ?',
                    [*parameters, page_size, (info['page'] - 1) * page_size],
                )
            ]
            return info | {'students': rows} | placement_options(c, class_name)

    @router.get('/students/{uid}')
    def student(request: Request, uid: int, page: Page = 1, page_size: PageSize = 20):
        authenticate(request, True)
        with connect() as c:
            row = c.execute(
                "SELECT id,name,first_name,last_name,created_at,access_code,class_name,subgroup,archive_label FROM users WHERE id=? AND role='student'",
                (uid,),
            ).fetchone()
            if not row:
                raise HTTPException(404, 'Ученик не найден')
            counts = c.execute(
                "SELECT COUNT(*),COALESCE(SUM(finished IS NOT NULL OR (mode<>'training' AND paused_remaining IS NULL AND deadline<>-1 AND deadline<=?)),0) FROM exams WHERE user_id=?",
                (time.time(), uid),
            ).fetchone()
            result = exam_page(c, page, page_size, '', 'date-desc', uid=uid, archive='all')
            return (
                result
                | placement_options(c)
                | {
                    'students': [
                        dict(row)
                        | {
                            'exams': result['exams'],
                            'started_count': counts[0],
                            'completed_count': counts[1],
                        }
                    ]
                }
            )

    @router.post('/recheck-day')
    def recheck_day(request: Request, day: str):
        authenticate(request, True)
        start, end = day_range(day)
        with connect() as c:
            rows = c.execute(
                'SELECT id,finished,deadline,mode,paused_remaining FROM exams WHERE started>=? AND started<? ORDER BY id',
                (start, end),
            ).fetchall()
        checked = skipped = 0
        errors = []
        for row in rows:
            if not exam_closed(row):
                skipped += 1
                continue
            try:
                recheck(row['id'], request)
                checked += 1
            except HTTPException as error:
                errors.append(f'№{row["id"]}: {error.detail}')
        return {'checked': checked, 'skipped': skipped, 'errors': errors}

    return router
