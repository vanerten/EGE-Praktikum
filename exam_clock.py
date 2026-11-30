"""Серверный срок экзамена и явная пауза с сохранённым остатком секунд."""

import time


def unlimited(exam):
    """deadline=-1 — работа без срока; mode остаётся экзаменационным."""
    return exam['mode'] == 'training' or exam['deadline'] == -1


def remaining(exam, now=None):
    now = time.time() if now is None else now
    if exam['finished'] or unlimited(exam):
        return 0
    paused = dict(exam).get('paused_remaining')
    return paused if paused is not None else max(0, exam['deadline'] - now)


def closed(exam, now=None):
    return bool(exam['finished'] or (not unlimited(exam) and remaining(exam, now) <= 0))


def status(exam):
    if closed(exam):
        return 'Завершена'
    return 'Приостановлена' if dict(exam).get('paused_remaining') is not None else 'В работе'


def extend(c, exam, minutes, now=None):
    """Добавить время без изменения ответов; пауза сохраняется до открытия работы."""
    now = time.time() if now is None else now
    if exam['deadline'] == -1:
        if exam['finished']:
            c.execute(
                'UPDATE exams SET finished=NULL,paused_remaining=NULL,resume_count=resume_count+1,last_resumed=? WHERE id=?',
                (now, exam['id']),
            )
        return -1
    if exam['paused_remaining'] is not None and not exam['finished']:
        c.execute(
            'UPDATE exams SET paused_remaining=paused_remaining+? WHERE id=?',
            (minutes * 60, exam['id']),
        )
        return exam['deadline']
    deadline = (max(now, exam['deadline']) if not exam['finished'] else now) + minutes * 60
    if not exam['finished'] and exam['deadline'] > now:
        c.execute('UPDATE exams SET deadline=? WHERE id=?', (deadline, exam['id']))
    else:
        c.execute(
            'UPDATE exams SET finished=NULL,deadline=?,paused_remaining=NULL,resume_count=resume_count+1,last_resumed=? WHERE id=?',
            (deadline, now, exam['id']),
        )
    return deadline
