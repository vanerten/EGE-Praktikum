from pathlib import Path
import json
from data_access import files_by_task
from scoring import load_scoring


def check_ready(c, data, tasks, scope='task', practice=False):
    issues = []

    def issue(level, message, task=None):
        issues.append(
            {
                'level': level,
                'message': message,
                'task_id': task['id'] if task else None,
                'pool': task['pool'] if task else None,
            }
        )

    pools = [t['pool'] for t in tasks]
    if scope in ('variant', 'bank'):
        if not tasks:
            issue('error', 'Не выбрано ни одного задания')
        if scope == 'variant' and not practice and len(set(pools)) != len(pools):
            issue('error', 'Повторяются номера заданий')
        if not practice:
            for n in range(1, 28):
                if n not in pools:
                    issue('error', f'Нет задания №{n}')
        selected = {t['pool']: t['id'] for t in tasks if t['pool'] in (19, 20, 21)}
        if scope == 'bank':
            valid = c.execute(
                'SELECT 1 FROM linked_task_groups g JOIN tasks a ON a.id=g.task19 JOIN tasks b ON b.id=g.task20 JOIN tasks d ON d.id=g.task21 WHERE g.enabled=1 AND g.deleted=0 AND a.enabled=1 AND b.enabled=1 AND d.enabled=1 AND a.deleted=0 AND b.deleted=0 AND d.deleted=0'
            ).fetchone()
            if not valid:
                issue('error', 'Нет доступной связки 19–21 для случайного варианта')
        elif practice:
            from practice import practice_slots, validate_practice_links
            from fastapi import HTTPException

            try:
                validate_practice_links(c, practice_slots(tasks))
            except HTTPException as error:
                issue('error', error.detail)
        elif len(selected) > 1:
            clauses = ['task' + str(n) + '=?' for n in sorted(selected)]
            if not c.execute(
                'SELECT 1 FROM linked_task_groups WHERE deleted=0 AND ' + ' AND '.join(clauses),
                tuple(selected[n] for n in sorted(selected)),
            ).fetchone():
                issue('error', 'Задания 19–21 не принадлежат одной зарегистрированной связке')
    attachments = files_by_task(c, (task['id'] for task in tasks))
    scoring = load_scoring(c)
    for t in tasks:
        if not t['title'].strip() or not t['body'].strip():
            issue('error', 'Не заполнено название или условие', t)
        rules = json.loads(t.get('grading_rules', '{}'))
        if not t['expected'].strip() and not any(s.strip() for s in rules.get('alternatives', [])):
            issue('warning', 'Нет эталона: потребуется ручная проверка', t)
        rows, cols = t['answer_rows'], t['answer_cols']
        if (rows or cols) and not (1 <= rows <= 50 and 1 <= cols <= 20 and t['kind'] != 'code'):
            issue('error', 'Некорректные размеры таблицы ответа', t)
        if rows and cols:
            for index, reference in enumerate([t['expected'], *rules.get('alternatives', [])]):
                size = len(reference.split())
                if size and size != rows * cols:
                    name = f'допустимом ответе №{index}' if index else 'эталоне'
                    issue(
                        'warning',
                        f'В {name} {size} значений, а в таблице {rows * cols} ячеек',
                        t,
                    )
        if scope == 'variant' and (not t['enabled'] or t['deleted']):
            issue('warning', 'Задание убрано из банка; в сохранённом варианте оно остаётся', t)
        weights = rules.get('cell_points', [])
        if weights:
            maximum = scoring['tasks'][t['pool'] - 1]['points']
            if sum(weights) != maximum:
                issue(
                    'warning',
                    f'Сумма баллов ячеек {sum(weights)} отличается от максимума задания {maximum}; начисление ограничивается максимумом',
                    t,
                )
        for f in attachments.get(t['id'], []):
            path = Path(data) / 'files' / f['id']
            if not path.is_file():
                issue('error', 'Отсутствует файл: ' + f['name'], t)
            elif path.stat().st_size != f['size']:
                issue('warning', 'Размер файла изменился: ' + f['name'], t)
    errors = sum(i['level'] == 'error' for i in issues)
    return {
        'ready': not errors,
        'errors': errors,
        'warnings': len(issues) - errors,
        'task_count': len(tasks),
        'issues': issues,
    }
