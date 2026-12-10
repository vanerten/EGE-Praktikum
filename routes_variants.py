"""Безопасная правка и снятие с выдачи фиксированных вариантов и подборок."""

import time

from fastapi import APIRouter, HTTPException, Request
from practice import explanation_policy, practice_slots, validate_practice_links


def build_variant_router(connect, authenticate, issue_code, remove_unused_files, cleanup_files):
    router = APIRouter(prefix='/api/admin/fixed-variants', tags=['Редактирование вариантов'])

    def current(c, vid, values):
        row = c.execute('SELECT * FROM fixed_variants WHERE id=? AND deleted=0', (vid,)).fetchone()
        if not row:
            raise HTTPException(404, 'Вариант не найден')
        if type(values.get('revision')) is not int or values['revision'] != row['revision']:
            raise HTTPException(409, 'Вариант изменён в другом окне. Обновите список.')
        return row

    @router.put('/{vid}')
    def edit(request: Request, vid: int, values: dict):
        authenticate(request, True)
        files = []
        with connect() as c:
            c.execute('BEGIN IMMEDIATE')
            old = current(c, vid, values)
            explanations = old['show_explanations']
            if old['practice'] and 'show_explanations' in values:
                explanations = explanation_policy(values['show_explanations'])
            title, duration, ids = (
                values.get('title'),
                values.get('duration'),
                values.get('task_ids'),
            )
            if (
                not isinstance(title, str)
                or not 1 <= len(title.strip()) <= 200
                or type(duration) is not int
                or not 0 <= duration <= 1440
            ):
                raise HTTPException(
                    400, 'Название: 1–200 символов; время: 0–1440 минут (0 — без ограничения)'
                )
            if (
                not isinstance(ids, list)
                or not 1 <= len(ids) <= 27
                or any(type(t) is not int or not 1 <= t <= 2**63 - 1 for t in ids)
                or len(set(ids)) != len(ids)
            ):
                raise HTTPException(400, 'Укажите от 1 до 27 разных заданий')
            previous = {
                row['pool']: row['task_id']
                for row in c.execute(
                    'SELECT pool,task_id FROM fixed_variant_tasks WHERE variant_id=? ORDER BY pool',
                    (vid,),
                )
            }
            selected = {}
            for tid in ids:
                task = c.execute(
                    'SELECT id,pool,enabled,deleted FROM tasks WHERE id=?', (tid,)
                ).fetchone()
                if (
                    not task
                    or (not task['enabled'] or task['deleted'])
                    and tid not in previous.values()
                ):
                    raise HTTPException(400, 'Новое задание недоступно в банке')
                if task['pool'] in selected and not old['practice']:
                    raise HTTPException(400, 'Можно выбрать одно задание каждого номера')
                slot = task['pool']
                while slot in selected:
                    slot += 27
                selected[slot] = tid
            if old['practice']:
                selected = practice_slots(
                    [{'id': tid, 'pool': (slot - 1) % 27 + 1} for slot, tid in selected.items()]
                )
                if selected != previous:
                    validate_practice_links(c, selected)
            if not old['practice'] and sorted(selected) != list(range(1, 28)):
                raise HTTPException(400, 'Полный вариант должен содержать задания 1–27')
            triple = {pool: tid for pool, tid in selected.items() if pool in (19, 20, 21)}
            old_triple = {pool: tid for pool, tid in previous.items() if pool in (19, 20, 21)}
            if not old['practice'] and len(triple) > 1 and triple != old_triple:
                columns = [f'task{pool}=?' for pool in sorted(triple)]
                if not c.execute(
                    'SELECT 1 FROM linked_task_groups WHERE deleted=0 AND ' + ' AND '.join(columns),
                    [triple[pool] for pool in sorted(triple)],
                ).fetchone():
                    raise HTTPException(400, 'Задания 19–21 должны принадлежать одной связке')
            if (
                title.strip() == old['title']
                and duration == old['duration']
                and selected == previous
                and explanations == old['show_explanations']
            ):
                return {
                    'id': vid,
                    'variant_code': old['variant_code'],
                    'versioned': False,
                    'unchanged': True,
                }
            protected = c.execute(
                'SELECT 1 FROM variant_assignments WHERE variant_id=? UNION ALL SELECT 1 FROM exams WHERE fixed_variant_id=? UNION ALL SELECT 1 FROM exam_sessions WHERE variant_id=? LIMIT 1',
                (vid, vid, vid),
            ).fetchone()
            c.execute('UPDATE fixed_variants SET revision=revision+1 WHERE id=?', (vid,))
            if protected:
                code = issue_code(c)
                target = c.execute(
                    'INSERT INTO fixed_variants(title,duration,created,variant_code,practice,show_explanations) VALUES(?,?,?,?,?,?)',
                    (title.strip(), duration, time.time(), code, old['practice'], explanations),
                ).lastrowid
            else:
                target, code = vid, old['variant_code']
                c.execute(
                    'UPDATE fixed_variants SET title=?,duration=?,show_explanations=? WHERE id=?',
                    (title.strip(), duration, explanations, vid),
                )
                c.execute('DELETE FROM fixed_variant_tasks WHERE variant_id=?', (vid,))
            c.executemany(
                'INSERT INTO fixed_variant_tasks VALUES(?,?,?)',
                [(target, pool, tid) for pool, tid in sorted(selected.items())],
            )
            if not protected:
                for tid in set(previous.values()) - set(selected.values()):
                    files.extend(remove_unused_files(c, tid))
        result = {'id': target, 'variant_code': code, 'versioned': bool(protected)}
        if files:
            result['cleanup_failed'] = cleanup_files(files)
        return result

    @router.delete('/{vid}')
    def delete(request: Request, vid: int, values: dict):
        authenticate(request, True)
        files = []
        with connect() as c:
            c.execute('BEGIN IMMEDIATE')
            current(c, vid, values)
            if c.execute(
                "SELECT 1 FROM exam_sessions WHERE variant_id=? AND status IN ('draft','running') AND ends_at>?",
                (vid, time.time()),
            ).fetchone():
                raise HTTPException(
                    409, 'Вариант используется в незавершённой сессии. Сначала закройте её.'
                )
            c.execute('UPDATE fixed_variants SET deleted=1,revision=revision+1 WHERE id=?', (vid,))
            c.execute(
                'DELETE FROM variant_assignments WHERE variant_id=? AND exam_id IS NULL', (vid,)
            )
            for row in c.execute(
                'SELECT task_id FROM fixed_variant_tasks WHERE variant_id=?', (vid,)
            ):
                files.extend(remove_unused_files(c, row['task_id']))
        return {'ok': True, **({'cleanup_failed': cleanup_files(files)} if files else {})}

    return router
