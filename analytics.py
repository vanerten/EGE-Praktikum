"""Teacher-only data preparation and Excel-compatible CSV exports."""

import csv
import datetime
import io
from scoring import load_scoring, evaluate
from preferences import exam_scoring
from data_access import answers_by_exam
from exam_clock import closed as exam_closed, status as exam_status


MOSCOW_TIMEZONE = datetime.timezone(datetime.timedelta(hours=3))
TASK_NUMBERS = range(1, 28)


def _report_filter(session_id, day, include_running, mode, now):
    """Сформировать только параметризованные условия фильтра отчёта."""
    conditions = ['e.mode = ?']
    parameters = ['exam' if mode == 'practice' else mode]
    if mode == 'practice':
        conditions.append('v.practice=1')
    if session_id is not None:
        conditions.append('e.session_id = ?')
        parameters.append(session_id)
    if day:
        start = datetime.datetime.strptime(day, '%Y-%m-%d')
        start = start.replace(tzinfo=MOSCOW_TIMEZONE).timestamp()
        conditions.append('e.started >= ? AND e.started < ?')
        parameters.extend((start, start + 86400))
    if not include_running:
        conditions.append(
            "(e.finished IS NOT NULL OR (e.mode <> 'training' AND e.paused_remaining IS NULL AND e.deadline<>-1 AND e.deadline <= ?))"
        )
        parameters.append(now)
    return ' AND '.join(conditions), parameters


def _empty_statistics():
    return {
        pool: {
            'pool': pool,
            'assigned': 0,
            'checked': 0,
            'correct': 0,
            'partial': 0,
            'zero': 0,
            'pending': 0,
            'points': 0,
            'maximum_checked': 0,
        }
        for pool in TASK_NUMBERS
    }


def _answer_cell(answer, closed, include_details):
    score = answer['awarded_score'] if closed else None
    if score is None:
        status = 'pending'
    elif score == answer['max_score']:
        status = 'correct'
    elif score > 0:
        status = 'partial'
    else:
        status = 'incorrect'
    cell = {
        'score': score,
        'maximum': answer['max_score'],
        'status': status,
        'source': answer['score_source'],
        'task_id': answer['task_id'],
    }
    if include_details:
        cell['answer'] = answer['program_output'] if answer['kind'] == 'code' else answer['text']
        references = answer.get('reference_answers', [answer['expected']])
        cell['expected'] = '\n---\n'.join(references)
    return cell


def _add_to_statistics(statistics, cell):
    statistics['assigned'] += 1
    if cell['score'] is None:
        statistics['pending'] += 1
        return
    statistics['checked'] += 1
    statistics['points'] += cell['score']
    statistics['maximum_checked'] += cell['maximum']
    counter = {'correct': 'correct', 'partial': 'partial', 'incorrect': 'zero'}
    statistics[counter[cell['status']]] += 1


def report(
    connection,
    checked_answer,
    now,
    session_id=None,
    day=None,
    include_running=False,
    mode='exam',
    include_details=True,
    class_name=None,
    subgroup=None,
    variant_id=None,
):
    """Рассчитать матрицу и статистику на одном наборе выбранных работ.

    Текст ответов нужен только подробной выгрузке: браузерная матрица его
    не получает. Чтение ответов выполняется пакетами, а не по каждой строке.
    """
    condition, parameters = _report_filter(session_id, day, include_running, mode, now)
    practice = mode == 'practice'
    if practice and variant_id is not None:
        condition += ' AND e.fixed_variant_id=?'
        parameters.append(variant_id)
    variant_join = 'LEFT JOIN fixed_variants v ON v.id=e.fixed_variant_id' if practice else ''
    variant_title = ', v.title AS practice_title' if practice else ''
    if class_name is not None or subgroup is not None:
        connection.create_function('casefold', 1, lambda value: (value or '').casefold())
        for column, value in (('class_name', class_name), ('subgroup', subgroup)):
            if value is not None:
                condition += f' AND casefold(u.{column})=?'
                parameters.append(value.strip().casefold())
    query = f"""
        SELECT e.*, u.name, s.title AS session_title{variant_title}
        FROM exams e
        JOIN users u ON u.id = e.user_id
        LEFT JOIN exam_sessions s ON s.id = e.session_id
        {variant_join}
        WHERE {condition}
        ORDER BY u.last_name, u.first_name, e.started, e.id
    """
    exams = [dict(row) for row in connection.execute(query, parameters)]
    config = load_scoring(connection)
    answer_groups = answers_by_exam(
        connection, (exam['id'] for exam in exams), include_task_title=practice
    )
    statistics = _empty_statistics()
    task_statistics = {}
    rows = []

    for exam in exams:
        closed = exam_closed(exam, now)
        answers = [checked_answer(answer) for answer in answer_groups.get(exam['id'], [])]
        summary = evaluate(answers, exam_scoring(exam, config), closed)
        if exam['mode'] == 'training' or practice:
            summary['test'] = None
        cells = {}
        answer_cells = {}
        for answer in answers:
            cell = _answer_cell(answer, closed, include_details)
            slot = answer['pool']
            pool = (slot - 1) % 27 + 1
            answer_cells[slot] = cell
            if practice:
                task_id = answer['task_id']
                if task_id not in task_statistics:
                    task_statistics[task_id] = dict.fromkeys(statistics[pool], 0) | {
                        'pool': pool,
                        'task_id': task_id,
                        'task_title': answer['task_title'],
                    }
                _add_to_statistics(task_statistics[task_id], cell)
                if include_details:
                    cell['task_title'] = answer['task_title']
            else:
                _add_to_statistics(statistics[pool], cell)
            if pool not in cells:
                cells[pool] = cell.copy()
            else:
                total = cells[pool]
                total['maximum'] += cell['maximum']
                total['score'] = (
                    total['score'] + cell['score']
                    if total['score'] is not None and cell['score'] is not None
                    else None
                )
                total['status'] = (
                    'pending'
                    if total['score'] is None
                    else 'correct'
                    if total['score'] == total['maximum']
                    else 'partial'
                    if total['score'] > 0
                    else 'incorrect'
                )
        rows.append(
            {
                'exam_id': exam['id'],
                'name': exam['name'],
                'started': exam['started'],
                'session_title': exam['session_title'],
                'closed': closed,
                'mode': exam['mode'],
                **({'variant_title': exam['practice_title']} if practice else {}),
                'status': exam_status(exam),
                'scoring': summary,
                'cells': cells,
                **({'answer_cells': answer_cells} if include_details else {}),
            }
        )

    report_statistics = (
        sorted(task_statistics.values(), key=lambda s: (s['pool'], s['task_id']))
        if practice
        else list(statistics.values())
    )
    for item in report_statistics:
        checked = item['checked']
        maximum = item['maximum_checked']
        item['success_percent'] = round(100 * item['correct'] / checked, 1) if checked else None
        item['points_percent'] = round(100 * item['points'] / maximum, 1) if maximum else None
    return {
        'rows': rows,
        'statistics': report_statistics,
        **({'practice': True} if practice else {}),
        'attempts': len(rows),
        'students': len({exam['user_id'] for exam in exams}),
    }


def csv_report(data, kind):
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=';', lineterminator='\r\n')
    practice = data.get('practice', False)

    def safe(value):
        if value is None:
            return ''
        text = (
            (str(int(value)) if value.is_integer() else str(value).replace('.', ','))
            if isinstance(value, float)
            else str(value)
        )
        return (
            "'" + text
            if text.lstrip().startswith(('=', '+', '-', '@')) or text.startswith(('\t', '\r'))
            else text
        )

    def row(values):
        writer.writerow([safe(v) for v in values])

    def date(t):
        return datetime.datetime.fromtimestamp(
            t, datetime.timezone(datetime.timedelta(hours=3))
        ).strftime('%d.%m.%Y %H:%M:%S')

    if kind == 'matrix':
        row(
            [
                'Ученик',
                'Работа',
                'Режим',
                'Сессия',
                *(['Подборка'] if practice else []),
                'Начало (Москва)',
                'Статус',
                'Первичные (проверенная часть)',
                'Максимум',
                'Итоговые',
                'Ожидают проверки',
            ]
            + ['№' + str(n) for n in range(1, 28)]
        )
        for r in data['rows']:
            s = r['scoring']
            values = []
            for n in range(1, 28):
                cell = r['cells'].get(n)
                values.append(
                    'Не назначено'
                    if cell is None
                    else 'Не проверено'
                    if cell['score'] is None
                    else cell['score']
                )
            row(
                [
                    r['name'],
                    r['exam_id'],
                    'Подготовка'
                    if practice
                    else 'Тренировка'
                    if r['mode'] == 'training'
                    else 'Экзамен',
                    r['session_title'],
                    *([r['variant_title']] if practice else []),
                    date(r['started']),
                    r['status'],
                    s['primary'] if r['closed'] else None,
                    s['maximum'],
                    s['test'],
                    s['pending'],
                ]
                + values
            )
    elif kind == 'details':
        row(
            [
                'Ученик',
                'Работа',
                'Сессия',
                *(['Подборка'] if practice else []),
                'Задание',
                'ID задания',
                *(['Название задания'] if practice else []),
                'Ответ / вывод',
                'Эталон',
                'Балл',
                'Максимум',
                'Статус',
                'Источник оценки',
            ]
        )
        for r in data['rows']:
            for n, c in r.get('answer_cells', r['cells']).items():
                row(
                    [
                        r['name'],
                        r['exam_id'],
                        r['session_title'],
                        *([r['variant_title']] if practice else []),
                        str((n - 1) % 27 + 1) + (f'.{(n - 1) // 27 + 1}' if n > 27 else ''),
                        c['task_id'],
                        *([c['task_title']] if practice else []),
                        c['answer'],
                        c['expected'],
                        c['score'],
                        c['maximum'],
                        c['status'],
                        c['source'],
                    ]
                )
    else:
        row(
            [
                'Задание',
                *(['ID задания', 'Название задания'] if practice else []),
                'Назначено',
                'Проверено',
                'Полностью верно',
                'Частично',
                'Ноль баллов',
                'Ожидают',
                'Полностью верно среди проверенных, %',
                'Набрано от возможных проверенных, %',
            ]
        )
        for s in data['statistics']:
            row(
                [
                    s[k]
                    for k in (
                        'pool',
                        *(('task_id', 'task_title') if practice else ()),
                        'assigned',
                        'checked',
                        'correct',
                        'partial',
                        'zero',
                        'pending',
                        'success_percent',
                        'points_percent',
                    )
                ]
            )
    return ('\ufeff' + buffer.getvalue()).encode('utf-8')
