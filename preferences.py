"""Настройки проведения и неизменяемые снимки для выданных работ."""

import json
import time

from fastapi import HTTPException

from scoring import load_scoring

DEFAULTS = {
    'backups': {'enabled': False, 'interval_hours': 24, 'keep': 7},
    'conduct': {
        'release': 'immediate',
        'show_score': True,
        'show_errors': True,
        'show_reference': True,
        'python': True,
        'notes': True,
        'show_explanations': False,
        'pause_on_logout': False,
        'warning_minutes': [10, 5, 1],
    },
}


def load_preferences(c):
    row = c.execute('SELECT config FROM application_preferences WHERE id=1').fetchone()
    stored = json.loads(row[0]) if row else {}
    return {section: defaults | stored.get(section, {}) for section, defaults in DEFAULTS.items()}


def validate_section(section, values):
    if not isinstance(values, dict):
        raise HTTPException(400, 'Нужен объект настроек')
    if section == 'backups':
        if (
            type(values.get('enabled')) is not bool
            or type(values.get('interval_hours')) is not int
            or not 1 <= values['interval_hours'] <= 168
            or type(values.get('keep')) is not int
            or not 1 <= values['keep'] <= 50
        ):
            raise HTTPException(400, 'Автокопии: период 1–168 часов, хранение 1–50 копий')
    elif section == 'conduct':
        values = {'pause_on_logout': False, 'show_explanations': False} | values
        if values.get('release') not in ('immediate', 'session', 'teacher') or any(
            type(values.get(key)) is not bool
            for key in (
                'show_score',
                'show_errors',
                'show_reference',
                'python',
                'notes',
                'show_explanations',
                'pause_on_logout',
            )
        ):
            raise HTTPException(400, 'Проверьте публикацию и доступные инструменты')
        warnings = values.get('warning_minutes')
        if (
            not isinstance(warnings, list)
            or len(warnings) > 10
            or any(type(n) is not int or not 1 <= n <= 180 for n in warnings)
        ):
            raise HTTPException(400, 'Предупреждения: до 10 значений, от 1 до 180 минут')
        values = values | {'warning_minutes': sorted(set(warnings), reverse=True)}
    else:
        raise HTTPException(404, 'Раздел настроек не найден')
    return {key: values[key] for key in DEFAULTS[section]}


def snapshot_exam_settings(c, eid, *, practice=False, explanations=None):
    conduct = load_preferences(c)['conduct']
    if not practice:
        conduct['show_explanations'] = False
    elif explanations is not None:
        conduct['show_explanations'] = bool(explanations)
    c.execute(
        'UPDATE exams SET scoring_snapshot=?,exam_options=? WHERE id=?',
        (json.dumps(load_scoring(c)), json.dumps(conduct), eid),
    )


def exam_scoring(exam, fallback):
    value = dict(exam).get('scoring_snapshot')
    return json.loads(value) if value else fallback


def exam_options(exam):
    value = dict(exam).get('exam_options')
    result = DEFAULTS['conduct'] | (json.loads(value) if value else {})
    if exam['mode'] == 'training':
        result.update(release='immediate', show_score=True, show_errors=True, show_reference=True)
    return result


def published(c, exam, now=None, *, session=...):
    now = time.time() if now is None else now
    if exam['mode'] == 'training':
        return True
    from exam_clock import closed

    if not closed(exam, now):
        return False
    options = exam_options(exam)
    if options['release'] == 'immediate' or dict(exam).get('results_released'):
        return True
    if options['release'] == 'session' and exam['session_id']:
        if session is ...:
            session = c.execute(
                'SELECT status,ends_at FROM exam_sessions WHERE id=?', (exam['session_id'],)
            ).fetchone()
        return bool(session and (session['status'] == 'closed' or session['ends_at'] <= now))
    return False


def require_review(c, exam):
    options = exam_options(exam)
    if not published(c, exam):
        raise HTTPException(409, 'Результаты ещё не опубликованы учителем или сессия не завершена')
    if not options['show_errors'] and not options['show_reference']:
        raise HTTPException(403, 'Разбор ответов скрыт настройками проведения')
    return options
