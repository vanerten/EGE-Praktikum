from functools import lru_cache
from types import MappingProxyType
import json
import math
from decimal import Decimal, DecimalException
from fastapi import HTTPException


@lru_cache(maxsize=128)
def parsed_rules(raw: str):
    """Кэшировать только неизменяемые критерии, а не ответы учеников."""
    value = json.loads(raw)
    return MappingProxyType(
        {
            'alternatives': tuple(value.get('alternatives', ())),
            'unordered': value.get('unordered', False),
            'tolerance': value.get('tolerance', 0),
            'cell_points': tuple(value.get('cell_points', ())),
        }
    )


def validate_rules(v, *, check_table=True):
    raw = v.get('grading_rules', {})
    try:
        rules = json.loads(raw) if isinstance(raw, str) else dict(raw)
        if 'alternative_answers' in v:
            rules['alternatives'] = [
                s.strip()
                for s in str(v['alternative_answers'])
                .replace('\r\n', '\n')
                .replace('\r', '\n')
                .split('\n---\n')
                if s.strip()
            ]
            rules['unordered'] = v.get('unordered') in (True, 'on', 'true')
            rules['tolerance'] = float(v.get('tolerance') or 0)
            rules['cell_points'] = [
                int(n.strip()) for n in str(v.get('cell_points', '')).split(',') if n.strip()
            ]
        alternatives = rules.get('alternatives', [])
        unordered = rules.get('unordered', False)
        tolerance = rules.get('tolerance', 0)
        weights = rules.get('cell_points', [])
        if (
            not isinstance(alternatives, list)
            or len(alternatives) > 50
            or any(not isinstance(s, str) or len(s) > 200000 for s in alternatives)
        ):
            raise ValueError()
        if (
            type(unordered) is not bool
            or type(tolerance) not in (int, float)
            or not math.isfinite(tolerance)
            or not 0 <= tolerance <= 1000000
        ):
            raise ValueError()
        if not isinstance(weights, list) or any(
            type(n) is not int or not 0 <= n <= 10 for n in weights
        ):
            raise ValueError()
        rows, cols = int(v.get('answer_rows', 0)), int(v.get('answer_cols', 0))
        if check_table and rows and cols:
            for index, reference in enumerate([str(v.get('expected', '')), *alternatives]):
                size = len(reference.split())
                if size and size != rows * cols:
                    name = f'Допустимый ответ №{index}' if index else 'Эталон'
                    raise HTTPException(400, f'{name}: заполнено {size} ячеек из {rows * cols}.')
        if weights and (
            not rows or len(weights) != rows * cols or unordered or v.get('kind') == 'code'
        ):
            raise ValueError()
        if sum(map(len, alternatives)) > 200000:
            raise ValueError()
        if unordered and any(
            len(text.split()) > 200 for text in [str(v.get('expected', ''))] + alternatives
        ):
            raise ValueError()
        return json.dumps(
            {
                'alternatives': alternatives,
                'unordered': unordered,
                'tolerance': tolerance,
                'cell_points': weights,
            },
            ensure_ascii=False,
        )
    except (ValueError, TypeError, OverflowError):
        raise HTTPException(
            400,
            'Проверьте правила ответа: эталоны, неотрицательную погрешность и целые баллы ячеек (по одному на ячейку; без перестановки)',
        )


def answer_references(expected, raw):
    rules = parsed_rules(raw) if isinstance(raw, str) else raw
    return [value for value in (expected, *rules.get('alternatives', ())) if value.strip()]


def compare_answer(answer):
    raw = answer.get('recheck_rules')
    if raw is None:
        raw = answer.get('grading_rules', '{}')
    rules = parsed_rules(raw) if isinstance(raw, str) else raw
    alternatives = answer_references(answer['expected'], rules)
    actual = answer['program_output'] if answer['kind'] == 'code' else answer['text']
    if not alternatives:
        return 'no_reference', None
    if not actual.strip():
        return 'empty', 0
    tolerance = Decimal(str(rules.get('tolerance', 0)))

    def equal(a, b):
        if a == b:
            return True
        if not tolerance:
            return False
        try:
            x, y = Decimal(a.replace(',', '.')), Decimal(b.replace(',', '.'))
            return x.is_finite() and y.is_finite() and abs(x - y) <= tolerance
        except DecimalException:
            return False

    table = bool(answer.get('answer_rows'))
    values = (
        [cell.strip() for row in actual.split('\n') for cell in row.split('\t')]
        if table
        else actual.split()
    )
    count = answer.get('answer_rows', 0) * answer.get('answer_cols', 0)
    if table and len(values) != count:
        return 'incorrect', 0
    best = 0
    for reference in alternatives:
        expected = reference.split()
        if rules.get('unordered'):
            # Bipartite matching avoids greedy errors when numeric tolerance overlaps.
            if len(values) != len(expected) or len(values) > 200:
                continue
            matched = {}

            def assign(i, seen):
                for j, e in enumerate(expected):
                    if j not in seen and values[i] and equal(values[i], e):
                        seen.add(j)
                        if j not in matched or assign(matched[j], seen):
                            matched[j] = i
                            return True
                return False

            if all(assign(i, set()) for i in range(len(values))):
                return 'correct', None
            continue
        checks = [bool(a) and equal(a, b) for a, b in zip(values, expected)]
        if len(values) == len(expected) and all(checks):
            return 'correct', None
        weights = rules.get('cell_points', [])
        if table and len(weights) == count and len(expected) == count:
            best = max(best, sum(w for w, ok in zip(weights, checks) if ok))
    return 'incorrect', best
