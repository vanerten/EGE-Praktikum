"""Первичные баллы и шкала перевода. Ручная оценка имеет приоритет."""

import json
import sqlite3
from fastapi import HTTPException

TASK_COUNT = 27
MAX_TASK_POINTS = 10
# Решения комиссии Рособрнадзора, 2026, таблица 6:
# https://rus-ege.sdamgia.ru/get_file?id=268747
EGE_SCALE = [
    0,
    7,
    14,
    20,
    27,
    34,
    40,
    43,
    46,
    48,
    51,
    54,
    56,
    59,
    62,
    64,
    67,
    70,
    72,
    75,
    78,
    80,
    83,
    85,
    88,
    90,
    93,
    95,
    98,
    100,
]


def default_scoring() -> dict:
    """Каждый вызов возвращает независимый набор настроек."""
    return {
        'tasks': [
            {
                'pool': pool,
                'points': 1 if pool <= 25 else 2,
                'mode': 'auto' if pool <= 25 else 'manual',
            }
            for pool in range(1, TASK_COUNT + 1)
        ],
        'scale': EGE_SCALE.copy(),
    }


def load_scoring(connection: sqlite3.Connection) -> dict:
    row = connection.execute('SELECT config FROM scoring_settings WHERE id=1').fetchone()
    return json.loads(row[0]) if row else default_scoring()


def validate_scoring(value: dict) -> dict:
    """Проверить всю конфигурацию до изменения базы."""
    if not isinstance(value, dict) or not isinstance(value.get('tasks'), list):
        raise HTTPException(400, 'Нужны настройки всех 27 заданий')
    tasks = value['tasks']
    if len(tasks) != TASK_COUNT:
        raise HTTPException(400, 'Нужны настройки всех 27 заданий')
    for pool, task in enumerate(tasks, 1):
        valid = (
            isinstance(task, dict)
            and type(task.get('pool')) is int
            and task['pool'] == pool
            and type(task.get('points')) is int
            and 0 <= task['points'] <= MAX_TASK_POINTS
            and task.get('mode') in ('auto', 'manual')
        )
        if not valid:
            raise HTTPException(400, 'Укажите задания 1–27, целые баллы 0–10 и способ проверки')
    maximum = sum(task['points'] for task in tasks)
    scale = value.get('scale')
    valid_scale = (
        isinstance(scale, list)
        and len(scale) == maximum + 1
        and all(type(points) is int and 0 <= points <= 100 for points in scale)
        and scale[0] == 0
        and all(left <= right for left, right in zip(scale, scale[1:]))
    )
    if not valid_scale:
        raise HTTPException(
            400,
            'Шкала: все первичные баллы от 0 до максимума, итоговые 0–100 по возрастанию; для 0 — 0',
        )
    return {
        'tasks': [
            {'pool': task['pool'], 'points': task['points'], 'mode': task['mode']} for task in tasks
        ],
        'scale': scale,
    }


def effective_rule(rule, recheck_rules):
    if (
        rule['mode'] == 'manual'
        and recheck_rules
        and json.loads(recheck_rules).get('auto_correction')
    ):
        return rule | {'mode': 'auto'}
    return rule


def needs_manual_review(score, rule, has_reference):
    if score is not None:
        return not 0 <= score <= rule['points']
    return rule['mode'] == 'manual' or not has_reference


def _answer_score(answer: dict, rule: dict, closed: bool):
    """Вернуть балл и источник; без эталона автоматической оценки нет."""
    score = answer.get('score')
    if needs_manual_review(score, rule, answer.get('check_result') != 'no_reference'):
        return None, 'pending'
    if score is not None:
        source = 'manual'
    elif closed:
        if answer['check_result'] == 'correct':
            score = rule['points']
        else:
            score = min(rule['points'], answer.get('partial_score') or 0)
        source = 'auto'
    else:
        source = 'pending'
    return score, source


def evaluate(answers: list[dict], config: dict, closed: bool = True) -> dict:
    """Дополнить ответы баллами; рассчитать итог только проверенной работы."""
    primary = 0
    pending = 0
    maximum = 0
    for answer in answers:
        rule = effective_rule(
            config['tasks'][(answer['pool'] - 1) % TASK_COUNT], answer.get('recheck_rules')
        )
        maximum += rule['points']
        answer['max_score'] = rule['points']
        answer['grading_mode'] = rule['mode']
        score, source = _answer_score(answer, rule, closed)
        answer['awarded_score'] = score
        answer['score_source'] = source
        if score is None:
            pending += 1
        else:
            primary += score
    test_score = None
    can_convert = (
        sorted(answer['pool'] for answer in answers) == list(range(1, TASK_COUNT + 1))
        and closed
        and not pending
        and float(primary).is_integer()
        and 0 <= primary < len(config['scale'])
    )
    if can_convert:
        test_score = config['scale'][int(primary)]
    return {
        'primary': primary,
        'maximum': maximum,
        'test': test_score,
        'pending': pending,
        'complete': closed and not pending,
    }
