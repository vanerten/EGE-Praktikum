"""Импорт класса с предпросмотром и атомарные действия над выбранными учениками."""

from audit_log import describe

import csv
import hashlib
import io
import json
import time

from fastapi import APIRouter, HTTPException, Request


def placement(values):
    fields = []
    for key in ('class_name', 'subgroup'):
        value = values.get(key)
        if (
            not isinstance(value, str)
            or len(value.strip()) > 40
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)
        ):
            raise HTTPException(
                400,
                'Класс и подгруппа: до 40 символов без переносов. Пустое поле снимает назначение.',
            )
        fields.append(value.strip())
    return fields


def build_roster_router(connect, authenticate, create_student, student_names, name_key):
    router = APIRouter(prefix='/api/admin/roster', tags=['Списки класса'])

    def preview(c, values):
        text = values.get('csv')
        if not isinstance(text, str) or len(text.encode('utf-8')) > 1_000_000:
            raise HTTPException(400, 'CSV: не более 1 МБ')
        text = text.lstrip('\ufeff')
        reader = csv.reader(
            io.StringIO(text), delimiter=';' if ';' in text.partition('\n')[0] else ',', strict=True
        )
        try:
            header = next(reader, [])
            if header != ['Фамилия', 'Имя', 'Класс', 'Подгруппа']:
                raise HTTPException(400, 'Заголовок CSV: Фамилия;Имя;Класс;Подгруппа')
            existing = {}
            for row in c.execute(
                "SELECT id,last_name,first_name,class_name,subgroup FROM users WHERE role='student'"
            ):
                key = tuple(
                    name_key(row[k]) for k in ('last_name', 'first_name', 'class_name', 'subgroup')
                )
                existing.setdefault(key, []).append(row['id'])
            rows, seen = [], set()
            for number, cells in enumerate(reader, 2):
                if not cells or all(not cell.strip() for cell in cells):
                    continue
                if len(rows) >= 500 or len(cells) != 4:
                    raise HTTPException(
                        400, f'Строка {number}: нужны 4 поля; не более 500 учеников'
                    )
                first, last = student_names({'last_name': cells[0], 'first_name': cells[1]})
                class_name, subgroup = placement(dict(zip(('class_name', 'subgroup'), cells[2:])))
                key = tuple(name_key(v) for v in (last, first, class_name, subgroup))
                matches = existing.get(key, [])
                rows.append(
                    {
                        'line': number,
                        'last_name': last,
                        'first_name': first,
                        'class_name': class_name,
                        'subgroup': subgroup,
                        'status': 'existing' if matches else 'duplicate' if key in seen else 'new',
                        'matches': matches,
                    }
                )
                seen.add(key)
        except (csv.Error, UnicodeError) as error:
            raise HTTPException(400, 'Не удалось прочитать CSV: ' + str(error)) from None
        if not rows:
            raise HTTPException(400, 'CSV не содержит учеников')
        digest = hashlib.sha256(
            json.dumps(rows, ensure_ascii=False, sort_keys=True).encode()
        ).hexdigest()
        return {'rows': rows, 'digest': digest}

    @router.post('/preview')
    def import_preview(request: Request, values: dict):
        authenticate(request, True)
        with connect() as c:
            return preview(c, values)

    @router.post('/import')
    def import_students(request: Request, values: dict):
        authenticate(request, True)
        with connect() as c:
            c.execute('BEGIN IMMEDIATE')
            data = preview(c, values)
            if values.get('digest') != data['digest']:
                raise HTTPException(
                    409, 'Список изменился. Повторите предпросмотр; ученики не добавлены.'
                )
            created = []
            for row in data['rows']:
                if row['status'] != 'new':
                    continue
                student = create_student(c, row['first_name'], row['last_name'])
                c.execute(
                    'UPDATE users SET class_name=?,subgroup=? WHERE id=?',
                    (row['class_name'], row['subgroup'], student['id']),
                )
                created.append(
                    student | {'class_name': row['class_name'], 'subgroup': row['subgroup']}
                )
        return {'students': created}

    @router.post('/bulk')
    def bulk_students(request: Request, values: dict):
        authenticate(request, True)
        ids = values.get('student_ids')
        if (
            not isinstance(ids, list)
            or not 1 <= len(ids) <= 500
            or any(type(i) is not int or i < 1 for i in ids)
            or len(set(ids)) != len(ids)
        ):
            raise HTTPException(400, 'Выберите от 1 до 500 разных учеников')
        action = values.get('action')
        if action not in ('placement', 'archive', 'restore'):
            raise HTTPException(400, 'Неизвестное действие')
        fields = placement(values) if action == 'placement' else None
        label = values.get('label', '')
        if action == 'archive' and (
            not isinstance(label, str)
            or not 1 <= len(label.strip()) <= 80
            or any(ord(ch) < 32 for ch in label)
        ):
            raise HTTPException(400, 'Название архива: 1–80 символов без переносов')
        marks = ','.join('?' for _ in ids)
        with connect() as c:
            c.execute('BEGIN IMMEDIATE')
            found = c.execute(
                f"SELECT id FROM users WHERE role='student' AND id IN ({marks})", ids
            ).fetchall()
            if len(found) != len(ids):
                raise HTTPException(
                    404, 'Часть учеников удалена. Обновите список; изменения не применены.'
                )
            skipped = []
            for uid in ids:
                if action == 'placement':
                    c.execute('UPDATE users SET class_name=?,subgroup=? WHERE id=?', (*fields, uid))
                elif action == 'restore':
                    c.execute("UPDATE users SET archive_label='' WHERE id=?", (uid,))
                    c.execute("UPDATE exams SET archive_label='' WHERE user_id=?", (uid,))
                elif c.execute(
                    "SELECT 1 FROM exams WHERE user_id=? AND finished IS NULL AND (mode='training' OR paused_remaining IS NOT NULL OR deadline=-1 OR deadline>?)",
                    (uid, time.time()),
                ).fetchone():
                    skipped.append(uid)
                else:
                    c.execute('UPDATE users SET archive_label=? WHERE id=?', (label.strip(), uid))
                    c.execute(
                        "UPDATE exams SET archive_label=? WHERE user_id=? AND archive_label=''",
                        (label.strip(), uid),
                    )
            describe(
                {
                    'placement': 'Назначены класс и подгруппа',
                    'archive': 'Ученики архивированы',
                    'restore': 'Ученики возвращены из архива',
                }[action],
                [uid for uid in ids if uid not in skipped],
            )
        return {'changed': len(ids) - len(skipped), 'skipped': skipped}

    return router
