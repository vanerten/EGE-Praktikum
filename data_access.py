"""Пакетное чтение ответов и вложений без запроса на каждую работу."""

from collections import defaultdict
from collections.abc import Iterable
import sqlite3

QUERY_BATCH_SIZE = 400
# Match String.trim() in the student interface, including empty table separators.
ANSWER_WHITESPACE = (
    9,
    10,
    11,
    12,
    13,
    32,
    160,
    5760,
    *range(8192, 8203),
    8232,
    8233,
    8239,
    8287,
    12288,
    65279,
)
ANSWER_WHITESPACE_CHARS = ''.join(map(chr, ANSWER_WHITESPACE))
SQL_ANSWER_WHITESPACE = ','.join(map(str, ANSWER_WHITESPACE))
ANSWERED_COUNT = f"""
    (SELECT COUNT(*) FROM answers a
     WHERE a.exam_id=e.id AND (
        trim(a.text, char({SQL_ANSWER_WHITESPACE}))<>''
        OR (trim(a.program_output, char({SQL_ANSWER_WHITESPACE}))<>''
            AND EXISTS (SELECT 1 FROM tasks t WHERE t.id=a.task_id AND t.kind='code'))
     ))
"""


def has_answer(answer):
    return bool(
        answer['text'].strip(ANSWER_WHITESPACE_CHARS)
        or (answer['kind'] == 'code' and answer['program_output'].strip(ANSWER_WHITESPACE_CHARS))
    )


ANSWER_COLUMNS = """
    a.exam_id, a.pool, a.task_id, a.text, a.program_output, a.score,
    a.recheck_expected, a.recheck_rules,
    t.kind, t.expected, t.answer_rows, t.answer_cols, t.grading_rules
"""


def batches(identifiers: Iterable[int]) -> Iterable[list[int]]:
    """Не превышать лимит параметров SQLite на старых Linux-сборках."""
    unique_ids = list(dict.fromkeys(identifiers))
    for offset in range(0, len(unique_ids), QUERY_BATCH_SIZE):
        yield unique_ids[offset : offset + QUERY_BATCH_SIZE]


def answers_by_exam(
    connection: sqlite3.Connection,
    exam_ids: Iterable[int],
    *,
    include_task_title: bool = False,
) -> dict[int, list[sqlite3.Row]]:
    """Прочитать поля для оценки и отчётов без черновиков, ввода и комментариев."""
    result = defaultdict(list)
    title_column = ', t.title AS task_title' if include_task_title else ''
    for batch in batches(exam_ids):
        placeholders = ','.join('?' for _ in batch)
        query = f"""
            SELECT {ANSWER_COLUMNS}{title_column}
            FROM answers a JOIN tasks t ON t.id = a.task_id
            WHERE a.exam_id IN ({placeholders})
            ORDER BY a.exam_id, (a.pool-1)%27, a.pool
        """
        for answer in connection.execute(query, batch):
            result[answer['exam_id']].append(answer)
    return dict(result)


def files_by_task(
    connection: sqlite3.Connection,
    task_ids: Iterable[int],
) -> dict[int, list[sqlite3.Row]]:
    """Прочитать метаданные вложений одним запросом на пакет заданий."""
    result = defaultdict(list)
    for batch in batches(task_ids):
        placeholders = ','.join('?' for _ in batch)
        query = f"""
            SELECT id, name, size, task_id FROM files
            WHERE task_id IN ({placeholders}) ORDER BY task_id, id
        """
        for attachment in connection.execute(query, batch):
            result[attachment['task_id']].append(attachment)
    return dict(result)


def create_performance_indexes(connection: sqlite3.Connection) -> None:
    """Добавить индексы без перестройки таблиц и изменения данных."""
    indexes = (
        'CREATE INDEX IF NOT EXISTS idx_files_task ON files(task_id)',
        'CREATE INDEX IF NOT EXISTS idx_files_exam ON files(exam_id)',
        'CREATE INDEX IF NOT EXISTS idx_answers_task ON answers(task_id)',
        'CREATE INDEX IF NOT EXISTS idx_exams_mode_started ON exams(mode, started)',
        'CREATE INDEX IF NOT EXISTS idx_exams_started_id ON exams(started, id)',
        'CREATE INDEX IF NOT EXISTS idx_exams_user_started ON exams(user_id, started, id)',
        'CREATE INDEX IF NOT EXISTS idx_tasks_bank_order ON tasks(deleted, pool, id)',
        'CREATE INDEX IF NOT EXISTS idx_exams_session_started ON exams(session_id, started)',
        'CREATE INDEX IF NOT EXISTS idx_exams_variant_started ON exams(fixed_variant_id, started)',
        'CREATE INDEX IF NOT EXISTS idx_tasks_available_pool ON tasks(pool, enabled, deleted)',
        'CREATE INDEX IF NOT EXISTS idx_session_members_user ON exam_session_members(user_id)',
        'CREATE INDEX IF NOT EXISTS idx_assignments_user ON variant_assignments(user_id, exam_id)',
        'CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id)',
    )
    for statement in indexes:
        connection.execute(statement)
