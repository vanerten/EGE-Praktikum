"""Предпросмотр и атомарное применение групповых действий с работами."""

import hashlib
import json
import time

from fastapi import APIRouter, HTTPException, Request

from audit_log import describe
from exam_clock import closed, extend, remaining, status


def build_work_actions_router(connect, authenticate):
    router = APIRouter(prefix='/api/admin/work-actions', tags=['Групповые действия с работами'])

    def preview(c, values, now):
        ids = values.get('exam_ids')
        action = values.get('action')
        minutes = values.get('minutes')
        if (
            not isinstance(ids, list)
            or not 1 <= len(ids) <= 500
            or any(type(i) is not int or i < 1 for i in ids)
            or len(set(ids)) != len(ids)
        ):
            raise HTTPException(400, 'Выберите от 1 до 500 разных работ')
        if action not in ('time', 'publish'):
            raise HTTPException(400, 'Неизвестное действие')
        if action == 'time' and (type(minutes) is not int or not 1 <= minutes <= 1440):
            raise HTTPException(400, 'Дополнительное время: целое число от 1 до 1440 минут')
        marks = ','.join('?' for _ in ids)
        exams = {
            row['id']: dict(row)
            for row in c.execute(
                f'SELECT e.id,e.user_id,e.started,e.deadline,e.finished,e.paused_remaining,e.resume_count,e.mode,e.results_released,e.exam_options,e.session_id,e.variant_title,u.name FROM exams e JOIN users u ON u.id=e.user_id WHERE e.id IN ({marks})',
                ids,
            )
        }
        rows, fingerprints = [], []
        missing = [eid for eid in ids if eid not in exams]
        for eid in ids:
            if eid not in exams:
                continue
            exam = exams[eid]
            is_closed = closed(exam, now)
            reason = ''
            if exam['mode'] == 'training':
                reason = 'Тренировка без таймера; разбор уже доступен'
            elif action == 'time' and exam['deadline'] == -1 and not is_closed:
                reason = 'Работа уже доступна без ограничения времени'
            elif action == 'publish' and not is_closed:
                reason = 'Работа не завершена'
            elif action == 'publish' and exam['results_released']:
                reason = 'Разрешение на публикацию уже выдано'
            paused = exam['paused_remaining'] is not None and not exam['finished']
            effect = reason or (
                'Разрешить публикацию по правилам видимости работы'
                if action == 'publish'
                else 'Разрешить продолжение без ограничения времени'
                if exam['deadline'] == -1
                else f'Добавить {minutes} мин. к сохранённому остатку, сохранить паузу'
                if paused
                else f'Разрешить продолжение на {minutes} мин. с момента подтверждения'
                if is_closed
                else f'Добавить {minutes} мин. к текущему сроку'
            )
            rows.append(
                {
                    'id': eid,
                    'name': exam['name'],
                    'variant_title': exam['variant_title'],
                    'status': status(exam),
                    'session_id': exam['session_id'],
                    'eligible': not reason,
                    'effect': effect,
                    'deadline': exam['deadline'],
                    'remaining': remaining(exam, now),
                    'paused': paused,
                }
            )
            # Остаток текущего таймера не включается: обычное течение времени не
            # делает подтверждение устаревшим. Переход в завершённое состояние — делает.
            fingerprints.append(exam | {'closed': is_closed})
        digest = hashlib.sha256(
            json.dumps(
                {
                    'action': action,
                    'minutes': minutes if action == 'time' else None,
                    'ids': ids,
                    'exams': fingerprints,
                },
                sort_keys=True,
                ensure_ascii=False,
            ).encode()
        ).hexdigest()
        return {
            'rows': rows,
            'missing': missing,
            'eligible': sum(row['eligible'] for row in rows),
            'digest': digest,
        }

    @router.post('/preview')
    def show_preview(request: Request, values: dict):
        authenticate(request, True)
        with connect() as c:
            return preview(c, values, time.time())

    @router.post('/apply')
    def apply(request: Request, values: dict):
        authenticate(request, True)
        with connect() as c:
            c.execute('BEGIN IMMEDIATE')
            now = time.time()
            data = preview(c, values, now)
            if values.get('digest') != data['digest']:
                raise HTTPException(
                    409,
                    'Состав или состояние работ изменились. Повторное применение не выполнено. Обновите список и предпросмотр: предыдущий запрос мог уже выполниться.',
                )
            describe(
                f'Добавлено {values["minutes"]} мин. выбранным работам'
                if values['action'] == 'time'
                else 'Опубликованы выбранные работы',
                [row['id'] for row in data['rows'] if row['eligible']],
            )
            for row in data['rows']:
                if not row['eligible']:
                    continue
                if values['action'] == 'time':
                    exam = c.execute('SELECT * FROM exams WHERE id=?', (row['id'],)).fetchone()
                    extend(c, exam, values['minutes'], now)
                else:
                    c.execute('UPDATE exams SET results_released=1 WHERE id=?', (row['id'],))
        return {
            'changed': data['eligible'],
            'skipped': [row['id'] for row in data['rows'] if not row['eligible']],
            'missing': data['missing'],
        }

    return router
