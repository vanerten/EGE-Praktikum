"""Журнал успешных изменений без чтения или хранения тела запроса."""

from contextvars import ContextVar
import datetime
import re
import time

from fastapi import APIRouter, HTTPException, Query, Request

action_context = ContextVar('teacher_action', default=None)
CATEGORIES = {
    'settings': 'Настройки',
    'tasks': 'Задания и эталоны',
    'works': 'Работы и оценки',
    'students': 'Ученики',
    'variants': 'Варианты',
    'sessions': 'Экзаменационные сессии',
    'backups': 'Копии и перенос',
    'archive': 'Архивирование',
    'other': 'Другие изменения',
}


def identify(request, teacher):
    if request.method not in ('POST', 'PUT', 'DELETE', 'PATCH'):
        return
    path = request.url.path
    if not (
        path.startswith('/api/admin/') or path.startswith('/api/files/') or path == '/api/upload'
    ):
        return
    category, label = 'other', 'Изменены данные'
    if '/scoring/recalculate/' in path:
        category, label = 'works', 'Пересчитаны баллы работ'
    elif any(
        part in path
        for part in ('/preferences', '/settings', '/scoring', '/profile', '/conduct-profiles')
    ):
        category, label = 'settings', 'Изменены настройки'
    elif (
        any(part in path for part in ('/tasks', '/linked-groups', '/source-import'))
        or path == '/api/admin/import'
    ):
        category, label = 'tasks', 'Изменён банк заданий'
        if path.endswith('/expected'):
            label = 'Изменён эталон задания'
    elif '/fixed-variants' in path or path == '/api/admin/practice':
        category, label = 'variants', 'Изменён вариант'
    elif '/exam-sessions' in path:
        category, label = 'sessions', 'Изменена экзаменационная сессия'
    elif any(part in path for part in ('/exams', '/results', '/recheck-day', '/work-actions')):
        category, label = 'works', 'Изменена работа'
        if '/publication' in path:
            label = 'Изменена публикация результатов'
        elif path.endswith('/resume'):
            label = 'Добавлено время / разрешено продолжение'
        elif '/recheck' in path:
            label = 'Перепроверены работы'
        elif '/results/' in path:
            label = 'Сохранён ручной балл'
        elif '/comments/' in path:
            label = 'Сохранён комментарий учителя'
        elif '/practice/' in path:
            label = 'Создана подготовка по ошибкам'
    elif '/students' in path or '/roster' in path:
        category, label = 'students', 'Изменены данные учеников'
        if '/access-code' in path:
            label = 'Выдан новый код входа'
    elif '/archive/' in path:
        category, label = 'archive', 'Изменено архивирование'
    elif any(part in path for part in ('/backups', '/bank/', '/restore', '/auto-backup')):
        category, label = 'backups', 'Выполнена операция с копией или банком'
    elif path.startswith('/api/files/') or path == '/api/upload':
        category, label = 'tasks', 'Изменены вложения'
    if request.method == 'DELETE':
        label = 'Удаление: ' + CATEGORIES[category].lower()
    # Никогда не сохраняем URL, query string, токены предпросмотра или значения полей.
    identifiers = re.findall(r'/(?P<id>\d+)(?=/|$)', path) if '/source-import/' not in path else []
    target = ', '.join('№' + value for value in identifiers) or 'Группа / новые записи'
    if len(identifiers) == 2 and ('/results/' in path or '/comments/' in path):
        target = f'Работа №{identifiers[0]}, задание №{identifiers[1]}'
    action_context.set(
        {
            'teacher_id': teacher['id'],
            'teacher_name': teacher['name'],
            'category': category,
            'action': label,
            'target': target,
        }
    )


def describe(action, identifiers):
    """Уточнить групповое действие: только фиксированный текст и числовые ID."""
    event = action_context.get()
    if (
        event
        and isinstance(identifiers, list)
        and all(type(i) is int and 1 <= i <= 2**63 - 1 for i in identifiers)
    ):
        action_context.set(
            event | {'action': action, 'target': ', '.join('№' + str(i) for i in identifiers[:500])}
        )


def record(connection):
    event = action_context.get()
    if event and connection.total_changes:
        connection.execute(
            'INSERT INTO teacher_audit(created,teacher_id,teacher_name,category,action,target) VALUES(?,?,?,?,?,?)',
            (
                time.time(),
                event['teacher_id'],
                event['teacher_name'],
                event['category'],
                event['action'],
                event['target'],
            ),
        )


def day_bound(value, end=False):
    if not value:
        return None
    try:
        day = datetime.date.fromisoformat(value)
        if day.isoformat() != value:
            raise ValueError('ISO date required')
    except ValueError:
        raise HTTPException(422, 'Дата должна иметь вид ГГГГ-ММ-ДД') from None
    return datetime.datetime.combine(
        day, datetime.time(), datetime.timezone(datetime.timedelta(hours=3))
    ).timestamp() + (86400 if end else 0)


def build_audit_router(connect, authenticate):
    router = APIRouter(prefix='/api/admin', tags=['Журнал учителя'])

    @router.get('/audit')
    def audit(
        request: Request,
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=100),
        category: str = Query('', max_length=30),
        date_from: str = Query('', max_length=10),
        date_to: str = Query('', max_length=10),
    ):
        authenticate(request, True)
        if category and category not in CATEGORIES:
            raise HTTPException(422, 'Неизвестный раздел журнала')
        start, end = day_bound(date_from), day_bound(date_to, True)
        if start is not None and end is not None and start >= end:
            raise HTTPException(422, 'Начальная дата должна быть не позже конечной')
        source, params = 'FROM teacher_audit WHERE 1=1', []
        if category:
            source += ' AND category=?'
            params.append(category)
        if start is not None:
            source += ' AND created>=?'
            params.append(start)
        if end is not None:
            source += ' AND created<?'
            params.append(end)
        with connect() as c:
            total = c.execute('SELECT COUNT(*) ' + source, params).fetchone()[0]
            pages = max(1, (total + page_size - 1) // page_size)
            page = min(page, pages)
            rows = [
                dict(row)
                for row in c.execute(
                    'SELECT id,created,teacher_id,teacher_name,category,action,target '
                    + source
                    + ' ORDER BY id DESC LIMIT ? OFFSET ?',
                    [*params, page_size, (page - 1) * page_size],
                )
            ]
        return {
            'events': rows,
            'total': total,
            'page': page,
            'pages': pages,
            'page_size': page_size,
            'categories': CATEGORIES,
        }

    return router
