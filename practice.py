"""Создание подготовительной подборки с прежними правилами связок."""

import time
from fastapi import HTTPException


def explanation_policy(value):
    if value is not None and type(value) is not bool:
        raise HTTPException(400, 'Выберите режим показа пояснений')
    return value


def solution_explanation(value):
    if not isinstance(value, str) or len(value) > 20000:
        raise HTTPException(400, 'Пояснение должно содержать до 20 000 символов')
    return value.strip()


def practice_slots(tasks):
    """Сохранить прежние ключи; повторения получают свободный ключ через 27.

    Поле pool в составе варианта и ответах — ключ позиции, а не номер банка.
    Номер банка: (ключ - 1) % 27 + 1. Это сохраняет старые работы без миграции.
    """
    counts = {}
    selected = {}
    for task in sorted(tasks, key=lambda task: (task['pool'], task['id'])):
        pool = task['pool']
        slot = pool + 27 * counts.get(pool, 0)
        counts[pool] = counts.get(pool, 0) + 1
        selected[slot] = task['id']
    return selected


def validate_practice_links(c, selected):
    groups = {}
    for slot, tid in selected.items():
        pool = (slot - 1) % 27 + 1
        if pool in (19, 20, 21):
            groups.setdefault(pool, []).append(tid)
    if len(groups) < 2:
        return
    # Каждое выбранное игровое задание должно иметь партнёров из своей связки.
    for pool, ids in groups.items():
        for tid in ids:
            clauses = [f'task{pool}=?']
            values = [tid]
            for other, partners in groups.items():
                if other != pool:
                    clauses.append(f'task{other} IN ({",".join("?" for _ in partners)})')
                    values.extend(partners)
            if not c.execute(
                'SELECT 1 FROM linked_task_groups WHERE deleted=0 AND ' + ' AND '.join(clauses),
                values,
            ).fetchone():
                raise HTTPException(400, 'Выберите задания 19–21 из соответствующих связок')


def create_practice_variant(c, v, issue_variant_code):
    explanations = explanation_policy(v.get('show_explanations'))
    ids = v.get('task_ids')
    duration = v.get('duration', 60)
    title = v.get('title', '')
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= 27
        or any(type(i) is not int or not 1 <= i <= 2**63 - 1 for i in ids)
        or len(set(ids)) != len(ids)
    ):
        raise HTTPException(400, 'Выберите от 1 до 27 разных заданий')
    if (
        type(duration) is not int
        or not 0 <= duration <= 1440
        or not isinstance(title, str)
        or not 1 <= len(title.strip()) <= 180
    ):
        raise HTTPException(400, 'Укажите название и время 0–1440 минут (0 — без ограничения)')
    tasks = []
    for tid in ids:
        t = c.execute(
            'SELECT id,pool FROM tasks WHERE id=? AND deleted=0 AND enabled=1', (tid,)
        ).fetchone()
        if not t:
            raise HTTPException(400, 'Выбрано недоступное задание')
        tasks.append(t)
    selected = practice_slots(tasks)
    validate_practice_links(c, selected)
    code = issue_variant_code(c)
    vid = c.execute(
        'INSERT INTO fixed_variants(title,duration,created,variant_code,practice,show_explanations) VALUES(?,?,?,?,1,?)',
        ('Подготовка: ' + title.strip(), duration, time.time(), code, explanations),
    ).lastrowid
    c.executemany(
        'INSERT INTO fixed_variant_tasks VALUES(?,?,?)',
        [(vid, slot, tid) for slot, tid in selected.items()],
    )
    return {'id': vid, 'variant_code': code}
