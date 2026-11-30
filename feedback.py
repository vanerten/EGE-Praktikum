"""Комментарии к ответам и подготовка по ошибкам без изменения исходной работы."""

import hashlib
import json
import secrets
import time

from fastapi import APIRouter, HTTPException, Request

from exam_clock import closed
from preferences import exam_scoring
from scoring import evaluate, load_scoring
from practice import create_practice_variant


def review_comment(exam, options, text, available=True):
    if (
        text
        and closed(exam)
        and available
        and (options['show_errors'] or options['show_reference'])
    ):
        return {'teacher_comment': text}
    return {}


def build_feedback_router(connect, authenticate, checked_answer, issue_code):
    router = APIRouter(prefix='/api/admin/feedback', tags=['Разбор и подготовка'])

    @router.put('/exams/{eid}/comments/{pool}')
    def comment(request: Request, eid: int, pool: int, values: dict):
        authenticate(request, True)
        text, revision = values.get('text'), values.get('base_revision')
        if (
            not isinstance(text, str)
            or len(text) > 5000
            or type(revision) is not int
            or revision < 0
        ):
            raise HTTPException(400, 'Комментарий: текст до 5000 символов и ревизия записи')
        with connect() as c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute(
                'SELECT teacher_comment,comment_revision FROM answers WHERE exam_id=? AND pool=?',
                (eid, pool),
            ).fetchone()
            if not row:
                raise HTTPException(404, 'Ответ не найден')
            if revision != row['comment_revision']:
                raise HTTPException(
                    409,
                    'Комментарий изменён в другом окне. Скопируйте свой текст и обновите работу.',
                )
            if text != row['teacher_comment']:
                revision += 1
                c.execute(
                    'UPDATE answers SET teacher_comment=?,comment_revision=? WHERE exam_id=? AND pool=?',
                    (text, revision, eid, pool),
                )
        return {'ok': True, 'revision': revision}

    def plan(c, eid, values):
        exam = c.execute(
            'SELECT e.*,u.name AS student_name FROM exams e JOIN users u ON u.id=e.user_id WHERE e.id=?',
            (eid,),
        ).fetchone()
        if not exam:
            raise HTTPException(404, 'Работа не найдена')
        if not closed(exam):
            raise HTTPException(409, 'Сначала завершите работу')
        title, duration = values.get('title', f'Разбор работы №{eid}'), values.get('duration', 60)
        if (
            not isinstance(title, str)
            or not 1 <= len(title.strip()) <= 180
            or type(duration) is not int
            or not 0 <= duration <= 1440
        ):
            raise HTTPException(
                400, 'Название: 1–180 символов; время: 0–1440 минут (0 — без ограничения)'
            )
        answers = [
            checked_answer(row)
            for row in c.execute(
                'SELECT a.*,t.kind,t.expected,t.answer_rows,t.answer_cols,t.grading_rules,t.topics FROM answers a JOIN tasks t ON t.id=a.task_id WHERE exam_id=? ORDER BY (a.pool-1)%27,a.pool',
                (eid,),
            )
        ]
        evaluate(answers, exam_scoring(exam, load_scoring(c)))
        failed = {
            (a['pool'] - 1) % 27 + 1: a
            for a in answers
            if a['awarded_score'] is not None and a['awarded_score'] < a['max_score']
        }
        pending = [a['pool'] for a in answers if a['awarded_score'] is None]
        seen = {
            row[0]
            for row in c.execute(
                'SELECT a.task_id FROM answers a JOIN exams e ON e.id=a.exam_id WHERE e.user_id=? UNION SELECT t.task_id FROM variant_assignments v JOIN fixed_variant_tasks t ON t.variant_id=v.variant_id WHERE v.user_id=?',
                (exam['user_id'], exam['user_id']),
            )
        }
        replacements = dict(c.execute('SELECT previous_id,next_id FROM task_replacements'))
        # Новая редакция уже встречавшегося условия тоже считается повторением.
        for tid in list(seen):
            while tid in replacements and replacements[tid] not in seen:
                tid = replacements[tid]
                seen.add(tid)
        tasks = {
            row['id']: dict(row)
            for row in c.execute(
                'SELECT id,pool,title,topics,revision FROM tasks WHERE enabled=1 AND deleted=0'
            )
        }
        topics = {
            pool: {v.casefold() for v in json.loads(a['topics'])} for pool, a in failed.items()
        }

        def matches(task):
            return len(
                topics.get(task['pool'], set()) & {v.casefold() for v in json.loads(task['topics'])}
            )

        selected, missing, warnings = [], [], []
        for pool in sorted(set(failed) - {19, 20, 21}):
            choices = [t for t in tasks.values() if t['pool'] == pool]
            if choices:
                selected.append(min(choices, key=lambda t: (t['id'] in seen, -matches(t), t['id'])))
            else:
                missing.append(pool)
        if set(failed) & {19, 20, 21}:
            groups = [
                [tasks[g[f'task{n}']] for n in (19, 20, 21)]
                for g in c.execute(
                    'SELECT * FROM linked_task_groups WHERE enabled=1 AND deleted=0 ORDER BY id'
                )
                if all(g[f'task{n}'] in tasks for n in (19, 20, 21))
            ]
            if groups:
                selected.extend(
                    min(
                        groups,
                        key=lambda group: (
                            sum(t['id'] in seen for t in group),
                            -sum(matches(t) for t in group),
                            tuple(t['id'] for t in group),
                        ),
                    )
                )
                warnings.append(
                    '19–21 включены полной связкой, в том числе номера без ошибок, чтобы сохранить общее условие.'
                )
            else:
                missing.extend(sorted(set(failed) & {19, 20, 21}))
                warnings.append(
                    'Для ошибок 19–21 нет доступной полной связки; эти номера не включены.'
                )
        rows = []
        for task in sorted(selected, key=lambda t: t['pool']):
            repeat = task['id'] in seen
            match = matches(task) > 0
            if repeat:
                warnings.append(
                    f'№{task["pool"]}: нет полностью нового доступного задания в выбранном составе; используется повторение.'
                )
            if topics.get(task['pool']) and not match:
                warnings.append(
                    f'№{task["pool"]}: тема не совпадает; проверьте выбранное задание вручную.'
                )
            rows.append(
                {
                    'pool': task['pool'],
                    'task_id': task['id'],
                    'title': task['title'],
                    'topics': json.loads(task['topics']),
                    'revision': task['revision'],
                    'repeat': repeat,
                    'topic_match': match,
                }
            )
        result = {
            'rows': rows,
            'missing': missing,
            'pending': pending,
            'warnings': warnings,
            'title': title.strip(),
            'duration': duration,
            'failed_pools': sorted(failed),
            'user_id': exam['user_id'],
            'student_name': exam['student_name'],
        }
        fingerprint = result | {
            'source': [
                (a['pool'], a['task_id'], a['awarded_score'], a['max_score']) for a in answers
            ],
            'finished': exam['finished'],
            'deadline': exam['deadline'],
            'resume_count': exam['resume_count'],
        }
        result['digest'] = hashlib.sha256(
            json.dumps(fingerprint, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
        return result

    @router.post('/exams/{eid}/practice/preview')
    def preview(request: Request, eid: int, values: dict):
        authenticate(request, True)
        with connect() as c:
            return plan(c, eid, values) | {'request_id': secrets.token_urlsafe(24)}

    @router.post('/exams/{eid}/practice/apply')
    def apply(request: Request, eid: int, values: dict):
        teacher = authenticate(request, True)
        token = values.get('request_id')
        if not isinstance(token, str) or not 16 <= len(token) <= 100:
            raise HTTPException(400, 'Откройте предпросмотр подборки')
        with connect() as c:
            c.execute('BEGIN IMMEDIATE')
            previous = c.execute(
                'SELECT * FROM feedback_practice_requests WHERE request_id=?', (token,)
            ).fetchone()
            if previous:
                if (
                    previous['teacher_id'] != teacher['id']
                    or previous['exam_id'] != eid
                    or previous['digest'] != values.get('digest')
                ):
                    raise HTTPException(409, 'Подтверждение относится к другой подборке')
                variant = c.execute(
                    'SELECT id,variant_code FROM fixed_variants WHERE id=? AND deleted=0',
                    (previous['variant_id'],),
                ).fetchone()
                if not variant:
                    raise HTTPException(
                        409, 'Созданная подборка уже удалена. Откройте новый предпросмотр.'
                    )
                return dict(variant)
            data = plan(c, eid, values)
            if values.get('digest') != data['digest']:
                raise HTTPException(
                    409, 'Работа или рекомендации изменились. Откройте новый предпросмотр.'
                )
            if not data['rows']:
                raise HTTPException(
                    400, 'Нет доступных заданий для подборки; проверьте оценки и банк'
                )
            result = create_practice_variant(
                c,
                {
                    'title': data['title'],
                    'duration': data['duration'],
                    'task_ids': [r['task_id'] for r in data['rows']],
                },
                issue_code,
            )
            c.execute(
                'INSERT INTO variant_assignments(variant_id,user_id,assigned) VALUES(?,?,?)',
                (result['id'], data['user_id'], time.time()),
            )
            c.execute(
                'INSERT INTO feedback_practice_requests VALUES(?,?,?,?,?)',
                (token, teacher['id'], eid, data['digest'], result['id']),
            )
        return result

    return router
