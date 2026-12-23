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
    titles = practice or include_details
    variant_join = 'LEFT JOIN fixed_variants v ON v.id=e.fixed_variant_id' if titles else ''
    variant_title = ', v.title AS fixed_title' if titles else ''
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
                **(
                    {
                        'variant_title': exam['fixed_title']
                        or (exam['variant_title'] if exam['fixed_variant_id'] is not None else '')
                    }
                    if titles
                    else {}
                ),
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


def answers_xlsx(data):
    """Two rows per attempt. Store even numeric-looking answers as literal text."""
    import re
    from xml.sax.saxutils import escape
    from zipfile import ZIP_DEFLATED, ZipFile

    def column(n):
        name = ''
        while n:
            n, digit = divmod(n - 1, 26)
            name = chr(65 + digit) + name
        return name

    def literal(value):
        text = re.sub(r'_([xX][\da-fA-F]{4}_)', r'_x005F_\1', value)
        return escape(re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]', '�', text))

    def number(slot):
        repeat, index = divmod(slot - 1, 27)
        return str(index + 1) + (f'.{repeat + 1}' if repeat else '')

    rows = data['rows']
    slots = sorted({n for r in rows for n in r['answer_cells']}, key=lambda n: ((n - 1) % 27, n))
    ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    pkg = 'http://schemas.openxmlformats.org/package/2006'
    mime = 'application/vnd.openxmlformats-officedocument.spreadsheetml'
    buf = io.BytesIO()
    with ZipFile(buf, 'w', compression=ZIP_DEFLATED) as book:
        book.writestr(
            '[Content_Types].xml',
            f"""<Types xmlns="{pkg}/content-types">
          <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
          <Override PartName="/xl/workbook.xml" ContentType="{mime}.sheet.main+xml"/>
          <Override PartName="/xl/styles.xml" ContentType="{mime}.styles+xml"/>
          <Override PartName="/xl/worksheets/sheet1.xml" ContentType="{mime}.worksheet+xml"/>
          <Override PartName="/xl/worksheets/sheet2.xml" ContentType="{mime}.worksheet+xml"/>
        </Types>""",
        )
        book.writestr(
            '_rels/.rels',
            f"""<Relationships xmlns="{pkg}/relationships">
          <Relationship Id="r1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/>
        </Relationships>""",
        )
        book.writestr(
            'xl/workbook.xml',
            f"""<workbook xmlns="{ns}" xmlns:r="{rel}">
          <sheets><sheet name="Ответы" sheetId="1" r:id="r1"/>
          <sheet name="Баллы" sheetId="2" r:id="r3"/></sheets></workbook>""",
        )
        book.writestr(
            'xl/_rels/workbook.xml.rels',
            f"""<Relationships xmlns="{pkg}/relationships">
          <Relationship Id="r1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/>
          <Relationship Id="r2" Type="{rel}/styles" Target="styles.xml"/>
          <Relationship Id="r3" Type="{rel}/worksheet" Target="worksheets/sheet2.xml"/>
        </Relationships>""",
        )
        # Indices 0–2 are the default, header and ordinary cell. The remaining
        # styles follow the same status values as the teacher's analytics matrix.
        palette = {
            'correct': 'C6EFCE',
            'incorrect': 'FFC7CE',
            'partial': 'FFEB9C',
            'pending': 'E7EAF0',
        }
        styles = {key: i for i, key in enumerate(palette, 3)}
        fills = ''.join(
            f'<fill><patternFill patternType="solid"><fgColor rgb="FF{color}"/></patternFill></fill>'
            for color in ('DCEAF7', *palette.values())
        )
        formats = ''.join(
            f'<xf xfId="0" fontId="{int(i == 1)}" fillId="{fill}" borderId="0" numFmtId="0" '
            'applyFont="1" applyFill="1" applyAlignment="1">'
            '<alignment vertical="center" horizontal="center" wrapText="1"/></xf>'
            for i, fill in enumerate((2, 0, 3, 4, 5, 6), 1)
        )
        book.writestr(
            'xl/styles.xml',
            f"""<styleSheet xmlns="{ns}">
          <fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>
          <font><b/><sz val="11"/><name val="Calibri"/></font></fonts>
          <fills count="7"><fill><patternFill patternType="none"/></fill>
          <fill><patternFill patternType="gray125"/></fill>{fills}</fills>
          <borders count="1"><border/></borders>
          <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
          <cellXfs count="7"><xf xfId="0" fontId="0" fillId="0" borderId="0" numFmtId="0"/>
          {formats}</cellXfs>
          <cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
        </styleSheet>""",
        )

        def line(i, values, style=2, task_styles=()):
            height = ' ht="34" customHeight="1"' if i == 1 else ''
            write(f'<row r="{i}"{height}>')
            for j, value in enumerate(values, 1):
                if value is None:
                    continue
                fmt = task_styles[j - 4] if 4 <= j < 4 + len(task_styles) else style
                attrs = f'r="{column(j)}{i}" s="{fmt}"'
                if isinstance(value, (int, float)):
                    if isinstance(value, float) and value.is_integer():
                        value = int(value)
                    write(f'<c {attrs}><v>{value}</v></c>')
                else:
                    write(
                        f'<c {attrs} t="inlineStr"><is><t xml:space="preserve">{literal(value)}</t></is></c>'
                    )
            write('</row>')

        for index in (1, 2):
            with book.open(f'xl/worksheets/sheet{index}.xml', 'w') as stream:

                def write(xml):
                    stream.write(xml.encode('utf-8'))

                write(f"""<worksheet xmlns="{ns}"><sheetViews><sheetView workbookViewId="0">
                  <pane xSplit="3" ySplit="1" topLeftCell="D2" activePane="bottomRight" state="frozen"/>
                  </sheetView></sheetViews><cols><col min="1" max="1" width="25" customWidth="1"/>
                  <col min="2" max="2" width="32" customWidth="1"/>
                  <col min="3" max="{len(slots) + 5}" width="18" customWidth="1"/></cols><sheetData>""")
                line(
                    1,
                    [
                        'Вариант',
                        'Ученик / работа',
                        'Строка' if index == 1 else 'Статус',
                        *map(number, slots),
                        'Первичный балл',
                        'Тестовый балл',
                    ],
                    1,
                )
                for i, row in enumerate(rows, 1):
                    cells = row['answer_cells']
                    variant = row['variant_title'] or row['exam_id']
                    name = f'{row["name"]}\n№ {row["exam_id"]}'
                    summary = row['scoring']
                    if not row['closed']:
                        totals = ['—', 'В работе']
                    elif summary['pending']:
                        totals = [summary['primary'], 'На проверке']
                    else:
                        totals = [
                            summary['primary'],
                            summary['test'] if summary['test'] is not None else '—',
                        ]
                    colors = [styles[cells[n]['status']] if n in cells else 2 for n in slots]
                    if index == 1:
                        keys = [
                            (cells[n]['expected'] or 'Нет эталона') if n in cells else '—'
                            for n in slots
                        ]
                        answers = [
                            (cells[n]['answer'] or 'Нет ответа') if n in cells else '—'
                            for n in slots
                        ]
                        line(2 * i, [variant, name, 'Эталон', *keys], 1)
                        line(
                            2 * i + 1, [None, None, 'Ответ', *answers, *totals], task_styles=colors
                        )
                    else:
                        points = [
                            ('?' if cells[n]['score'] is None else cells[n]['score'])
                            if n in cells
                            else '—'
                            for n in slots
                        ]
                        line(
                            i + 1,
                            [variant, name, row.get('status', ''), *points, *totals],
                            task_styles=colors,
                        )
                if index == 2 and rows:
                    for j, (key, label) in enumerate(
                        (
                            ('correct', 'Полный балл'),
                            ('incorrect', 'Ноль баллов'),
                            ('partial', 'Частичный балл'),
                            ('pending', 'Оценка не выставлена'),
                        ),
                        len(rows) + 3,
                    ):
                        line(j, [label], styles[key])
                    line(len(rows) + 7, ['—', 'Не назначено или перевод не применяется'])
                write('</sheetData>')
                if index == 1 and rows:
                    write(f'<mergeCells count="{2 * len(rows)}">')
                    for i in range(2, 2 * len(rows) + 1, 2):
                        for col in ('A', 'B'):
                            write(f'<mergeCell ref="{col}{i}:{col}{i + 1}"/>')
                    write('</mergeCells>')
                write('</worksheet>')
    return buf.getvalue()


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
