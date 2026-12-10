"""Отдельные локальные печатные формы без эталонов в ученических документах."""

import html
import json
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, Path
from fastapi.responses import HTMLResponse

from analytics import report

Kind = Literal['tasks', 'answers', 'reference']


def printable(payload):
    title = html.escape(payload['title'])
    data = (
        json.dumps(payload, ensure_ascii=False)
        .replace('<', '\\u003c')
        .replace('>', '\\u003e')
        .replace('&', '\\u0026')
    )
    warning = (
        '<p class="teacher-only">ТОЛЬКО ДЛЯ УЧИТЕЛЯ</p>' if payload['kind'] == 'reference' else ''
    )
    return HTMLResponse(
        f"""<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><link rel="stylesheet" href="/print.css"><link rel="stylesheet" href="/vendor/katex/katex.min.css"><body><nav class="print-toolbar"><button id="print-document" type="button">Печать / Сохранить PDF</button><span>Выберите формат A4 в окне печати. Дождитесь загрузки изображений.</span></nav>{warning}<main id="print-content"></main><script type="application/json" id="print-data">{data}</script><script src="/vendor/katex/katex.min.js"></script><script src="/condition-format.js"></script><script src="/print-view.js"></script></body></html>""",
        headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'},
    )


def build_print_router(connect, authenticate, checked_answer, file_info):
    router = APIRouter(prefix='/api/admin/print', tags=['Печать'])

    def tasks_payload(c, rows, kind, title, subtitle):
        tasks = []
        for row in rows:
            task = {
                key: row[key]
                for key in ('pool', 'title', 'body', 'kind', 'answer_rows', 'answer_cols')
            }
            if kind == 'reference':
                task['reference'] = checked_answer(row)['reference_answers']
            if kind == 'tasks':
                task['files'] = [
                    file_info(f)
                    for f in c.execute(
                        'SELECT id,name,task_id FROM files WHERE task_id=?', (row['task_id'],)
                    )
                ]
            if kind == 'answers':
                task.pop('body')
            tasks.append(task)
        return {'kind': kind, 'title': title, 'subtitle': subtitle, 'tasks': tasks}

    @router.get('/variant/{vid}', response_class=HTMLResponse)
    def variant(request: Request, vid: int = Path(ge=1, le=2**63 - 1), kind: Kind = 'tasks'):
        authenticate(request, True)
        with connect() as c:
            variant = c.execute(
                'SELECT * FROM fixed_variants WHERE id=? AND deleted=0', (vid,)
            ).fetchone()
            if not variant:
                raise HTTPException(404, 'Вариант не найден')
            rows = c.execute(
                "SELECT f.pool,t.*,t.id AS task_id,'' AS text FROM fixed_variant_tasks f JOIN tasks t ON t.id=f.task_id WHERE variant_id=? ORDER BY (f.pool-1)%27,f.pool",
                (vid,),
            ).fetchall()
            payload = tasks_payload(
                c,
                rows,
                kind,
                variant['title'],
                f'Вариант №{vid} · '
                + (
                    f'Время: {variant["duration"]} мин.'
                    if variant['duration']
                    else 'Без ограничения времени'
                ),
            )
        return printable(payload)

    @router.get('/exam/{eid}', response_class=HTMLResponse)
    def exam(request: Request, eid: int = Path(ge=1, le=2**63 - 1), kind: Kind = 'tasks'):
        authenticate(request, True)
        with connect() as c:
            exam = c.execute(
                'SELECT e.*,u.name FROM exams e JOIN users u ON u.id=e.user_id WHERE e.id=?', (eid,)
            ).fetchone()
            if not exam:
                raise HTTPException(404, 'Работа не найдена')
            rows = c.execute(
                'SELECT a.*,t.title,t.body,t.kind,t.expected,t.answer_rows,t.answer_cols,t.grading_rules FROM answers a JOIN tasks t ON t.id=a.task_id WHERE exam_id=? ORDER BY (a.pool-1)%27,a.pool',
                (eid,),
            ).fetchall()
            payload = tasks_payload(
                c,
                rows,
                kind,
                exam['variant_title'] or 'Индивидуальный вариант',
                f'Работа №{eid} · {exam["name"]}',
            )
        return printable(payload)

    @router.get('/report', response_class=HTMLResponse)
    def grade_report(
        request: Request,
        session_id: int | None = Query(None, ge=1, le=2**63 - 1),
        day: str | None = Query(None, max_length=10),
        mode: Literal['exam', 'training', 'practice'] = 'exam',
        include_running: bool = False,
        class_name: str | None = Query(None, max_length=40),
        subgroup: str | None = Query(None, max_length=40),
        variant_id: int | None = Query(None, ge=1, le=2**63 - 1),
    ):
        authenticate(request, True)
        if day:
            from audit_log import day_bound

            day_bound(day)
        with connect() as c:
            result = report(
                c,
                checked_answer,
                time.time(),
                session_id,
                day,
                include_running,
                mode,
                False,
                class_name,
                subgroup,
                variant_id,
            )
        rows = [
            {
                key: row[key]
                for key in ('exam_id', 'name', 'status', 'session_title', 'scoring', 'closed')
            }
            for row in result['rows']
        ]
        return printable(
            {
                'kind': 'report',
                'title': 'Ведомость результатов',
                'subtitle': f'{ {"exam": "Экзамены", "training": "Тренировки", "practice": "Подготовка"}[mode] } · Дата: {day or "все"} · Сессия: {session_id or "все"} · Работ: {len(rows)}',
                'rows': rows,
            }
        )

    return router
