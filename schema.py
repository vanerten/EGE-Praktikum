"""Создание схемы и совместимые миграции существующих баз SQLite."""

from collections.abc import Callable
from pathlib import Path
import os
import secrets
import sqlite3
from data_access import create_performance_indexes
import json
from preferences import load_preferences
from scoring import load_scoring


def initialize(
    connection: sqlite3.Connection,
    data_directory: Path,
    hash_password: Callable[[str], str],
    issue_student_code: Callable,
    issue_variant_code: Callable,
    migrate_exam_history: Callable,
) -> None:
    """Инициализировать базу; сохранить учётные записи, коды и выданные работы."""
    connection.execute('PRAGMA journal_mode=WAL')
    connection.executescript("""
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, login TEXT UNIQUE NOT NULL, name TEXT NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id INTEGER REFERENCES users(id), expires REAL);
    CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY,pool INTEGER NOT NULL,title TEXT NOT NULL,body TEXT NOT NULL,kind TEXT NOT NULL,expected TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS exams(id INTEGER PRIMARY KEY,user_id INTEGER REFERENCES users(id),started REAL NOT NULL,deadline REAL NOT NULL,finished REAL);
    CREATE TABLE IF NOT EXISTS deleted_exams(id INTEGER PRIMARY KEY,user_id INTEGER);
    CREATE TABLE IF NOT EXISTS pending_file_cleanup(id TEXT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS deleted_users(id INTEGER PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS issued_student_codes(code TEXT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS issued_variant_codes(code TEXT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS fixed_variants(id INTEGER PRIMARY KEY,title TEXT NOT NULL,duration INTEGER NOT NULL,created REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS fixed_variant_tasks(variant_id INTEGER REFERENCES fixed_variants(id),pool INTEGER,task_id INTEGER REFERENCES tasks(id),PRIMARY KEY(variant_id,pool));
    CREATE TABLE IF NOT EXISTS linked_task_groups(id INTEGER PRIMARY KEY,title TEXT NOT NULL,task19 INTEGER REFERENCES tasks(id),task20 INTEGER REFERENCES tasks(id),task21 INTEGER REFERENCES tasks(id),enabled INTEGER NOT NULL DEFAULT 1,UNIQUE(task19,task20,task21));
    CREATE TABLE IF NOT EXISTS variant_assignments(id INTEGER PRIMARY KEY,variant_id INTEGER REFERENCES fixed_variants(id),user_id INTEGER REFERENCES users(id),assigned REAL NOT NULL,exam_id INTEGER UNIQUE REFERENCES exams(id),UNIQUE(variant_id,user_id));
    CREATE TABLE IF NOT EXISTS answers(exam_id INTEGER REFERENCES exams(id),pool INTEGER,task_id INTEGER REFERENCES tasks(id),text TEXT NOT NULL DEFAULT '',score REAL,PRIMARY KEY(exam_id,pool));
    CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY,name TEXT,size INTEGER,task_id INTEGER REFERENCES tasks(id),exam_id INTEGER REFERENCES exams(id),pool INTEGER);
    CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY CHECK(id=1),duration INTEGER,registration INTEGER,exam_open INTEGER);
    INSERT OR IGNORE INTO settings VALUES(1,235,1,1);
    CREATE TABLE IF NOT EXISTS exam_notes(exam_id INTEGER PRIMARY KEY REFERENCES exams(id) ON DELETE CASCADE,text TEXT NOT NULL DEFAULT '',drawing TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS task_replacements(previous_id INTEGER PRIMARY KEY,next_id INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS scoring_settings(id INTEGER PRIMARY KEY CHECK(id=1),config TEXT NOT NULL);
    """)
    connection.executescript("""
    CREATE TABLE IF NOT EXISTS application_preferences(id INTEGER PRIMARY KEY CHECK(id=1),config TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS teacher_audit(id INTEGER PRIMARY KEY,created REAL NOT NULL,teacher_id INTEGER NOT NULL,teacher_name TEXT NOT NULL,category TEXT NOT NULL,action TEXT NOT NULL,target TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS idx_teacher_audit_created ON teacher_audit(created,id);
    CREATE INDEX IF NOT EXISTS idx_teacher_audit_category ON teacher_audit(category,id);
    CREATE TABLE IF NOT EXISTS feedback_practice_requests(request_id TEXT PRIMARY KEY,teacher_id INTEGER NOT NULL,exam_id INTEGER NOT NULL,digest TEXT NOT NULL,variant_id INTEGER NOT NULL);
    CREATE INDEX IF NOT EXISTS idx_feedback_practice_requests_exam ON feedback_practice_requests(exam_id);
    CREATE TABLE IF NOT EXISTS automatic_backup_state(id INTEGER PRIMARY KEY CHECK(id=1),state TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS conduct_profiles(id INTEGER PRIMARY KEY,title TEXT NOT NULL,payload TEXT NOT NULL);
    """)
    if 'user_id' not in [r[1] for r in connection.execute('PRAGMA table_info(deleted_exams)')]:
        connection.execute('ALTER TABLE deleted_exams ADD COLUMN user_id INTEGER')
    connection.execute(
        'CREATE INDEX IF NOT EXISTS idx_deleted_exams_user ON deleted_exams(user_id)'
    )
    if 'enabled' not in [r[1] for r in connection.execute('PRAGMA table_info(tasks)')]:
        connection.execute('ALTER TABLE tasks ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1')
    if 'deleted' not in [r[1] for r in connection.execute('PRAGMA table_info(tasks)')]:
        connection.execute('ALTER TABLE tasks ADD COLUMN deleted INTEGER NOT NULL DEFAULT 0')
    if 'revision' not in [r[1] for r in connection.execute('PRAGMA table_info(tasks)')]:
        connection.execute('ALTER TABLE tasks ADD COLUMN revision INTEGER NOT NULL DEFAULT 1')
    for column in ('source_url', 'source_id'):
        if column not in [r[1] for r in connection.execute('PRAGMA table_info(tasks)')]:
            connection.execute(f"ALTER TABLE tasks ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
    connection.execute('CREATE INDEX IF NOT EXISTS idx_tasks_source ON tasks(source_url,deleted)')
    if 'deleted' not in [r[1] for r in connection.execute('PRAGMA table_info(linked_task_groups)')]:
        connection.execute(
            'ALTER TABLE linked_task_groups ADD COLUMN deleted INTEGER NOT NULL DEFAULT 0'
        )
    if 'program_output' not in [r[1] for r in connection.execute('PRAGMA table_info(answers)')]:
        connection.execute("ALTER TABLE answers ADD COLUMN program_output TEXT NOT NULL DEFAULT ''")
    for column in ('scratch_code', 'stdin'):
        if column not in [r[1] for r in connection.execute('PRAGMA table_info(answers)')]:
            connection.execute(f"ALTER TABLE answers ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
    for column, definition in (
        ('resume_count', 'INTEGER NOT NULL DEFAULT 0'),
        ('last_resumed', 'REAL'),
    ):
        if column not in [r[1] for r in connection.execute('PRAGMA table_info(exams)')]:
            connection.execute(f'ALTER TABLE exams ADD COLUMN {column} {definition}')
    migrate_exam_history(connection)
    for table, column, definition in (
        ('tasks', 'solution_explanation', "TEXT NOT NULL DEFAULT ''"),
        ('fixed_variants', 'show_explanations', 'INTEGER'),
        ('variant_assignments', 'show_explanations', 'INTEGER'),
        ('exams', 'scoring_snapshot', "TEXT NOT NULL DEFAULT ''"),
        ('exams', 'exam_options', "TEXT NOT NULL DEFAULT ''"),
        ('exams', 'results_released', 'INTEGER NOT NULL DEFAULT 0'),
        ('exams', 'paused_remaining', 'REAL'),
        ('exams', 'archive_label', "TEXT NOT NULL DEFAULT ''"),
        ('users', 'archive_label', "TEXT NOT NULL DEFAULT ''"),
        ('users', 'theme', "TEXT NOT NULL DEFAULT 'dark' CHECK(theme IN ('dark','light'))"),
    ):
        if column not in [r[1] for r in connection.execute(f'PRAGMA table_info({table})')]:
            connection.execute(f'ALTER TABLE {table} ADD COLUMN {column} {definition}')
    for column, definition in (
        ('fixed_variant_id', 'INTEGER REFERENCES fixed_variants(id)'),
        ('variant_title', "TEXT NOT NULL DEFAULT ''"),
    ):
        if column not in [r[1] for r in connection.execute('PRAGMA table_info(exams)')]:
            connection.execute(f'ALTER TABLE exams ADD COLUMN {column} {definition}')
    if 'first_name' not in [r[1] for r in connection.execute('PRAGMA table_info(users)')]:
        connection.execute("ALTER TABLE users ADD COLUMN first_name TEXT NOT NULL DEFAULT ''")
        connection.execute("ALTER TABLE users ADD COLUMN last_name TEXT NOT NULL DEFAULT ''")
        for u in connection.execute("SELECT id,name FROM users WHERE role='student'").fetchall():
            parts = u['name'].split(maxsplit=1)
            first, last = (parts[1], parts[0]) if len(parts) == 2 else (u['name'], '')
            connection.execute(
                'UPDATE users SET first_name=?,last_name=? WHERE id=?', (first, last, u['id'])
            )
    if 'created_at' not in [r[1] for r in connection.execute('PRAGMA table_info(users)')]:
        # Earlier versions did not record registration time. Do not invent it.
        connection.execute('ALTER TABLE users ADD COLUMN created_at REAL')
    for column in ('class_name', 'subgroup'):
        if column not in [r[1] for r in connection.execute('PRAGMA table_info(users)')]:
            connection.execute(f"ALTER TABLE users ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
    connection.execute(
        'CREATE INDEX IF NOT EXISTS idx_users_placement ON users(role,class_name,subgroup)'
    )
    if 'recheck_expected' not in [r[1] for r in connection.execute('PRAGMA table_info(answers)')]:
        connection.execute('ALTER TABLE answers ADD COLUMN recheck_expected TEXT')
    for col in ('answer_rows', 'answer_cols'):
        if col not in [r[1] for r in connection.execute('PRAGMA table_info(tasks)')]:
            connection.execute(f'ALTER TABLE tasks ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0')
    for column, definition in (
        ('deleted', 'INTEGER NOT NULL DEFAULT 0'),
        ('revision', 'INTEGER NOT NULL DEFAULT 1'),
    ):
        if column not in [r[1] for r in connection.execute('PRAGMA table_info(fixed_variants)')]:
            connection.execute(f'ALTER TABLE fixed_variants ADD COLUMN {column} {definition}')
    for column, definition in (
        ('topics', "TEXT NOT NULL DEFAULT '[]'"),
        ('difficulty', "TEXT NOT NULL DEFAULT ''"),
        ('estimated_minutes', 'INTEGER'),
    ):
        if column not in [r[1] for r in connection.execute('PRAGMA table_info(tasks)')]:
            connection.execute(f'ALTER TABLE tasks ADD COLUMN {column} {definition}')
    if 'practice' not in [r[1] for r in connection.execute('PRAGMA table_info(fixed_variants)')]:
        connection.execute(
            'ALTER TABLE fixed_variants ADD COLUMN practice INTEGER NOT NULL DEFAULT 0'
        )
    connection.executescript("""
    CREATE TABLE IF NOT EXISTS exam_sessions(id INTEGER PRIMARY KEY,title TEXT NOT NULL,group_name TEXT NOT NULL,variant_id INTEGER REFERENCES fixed_variants(id),duration INTEGER NOT NULL,starts_at REAL NOT NULL,ends_at REAL NOT NULL,status TEXT NOT NULL DEFAULT 'draft',created REAL NOT NULL,backup_name TEXT);
    CREATE TABLE IF NOT EXISTS exam_session_members(session_id INTEGER REFERENCES exam_sessions(id),user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,exam_id INTEGER REFERENCES exams(id) ON DELETE SET NULL,PRIMARY KEY(session_id,user_id));
    """)
    for col in ('last_saved', 'last_seen', 'session_id'):
        if col not in [r[1] for r in connection.execute('PRAGMA table_info(exams)')]:
            connection.execute(
                f'ALTER TABLE exams ADD COLUMN {col} '
                + ('INTEGER' if col == 'session_id' else 'REAL')
            )
    if 'grading_rules' not in [r[1] for r in connection.execute('PRAGMA table_info(tasks)')]:
        connection.execute("ALTER TABLE tasks ADD COLUMN grading_rules TEXT NOT NULL DEFAULT '{}'")
    if 'recheck_rules' not in [r[1] for r in connection.execute('PRAGMA table_info(answers)')]:
        connection.execute('ALTER TABLE answers ADD COLUMN recheck_rules TEXT')
    for col in ('answer_revision', 'flagged'):
        if col not in [r[1] for r in connection.execute('PRAGMA table_info(answers)')]:
            connection.execute(f'ALTER TABLE answers ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0')
    for column, definition in (
        ('teacher_comment', "TEXT NOT NULL DEFAULT ''"),
        ('comment_revision', 'INTEGER NOT NULL DEFAULT 0'),
    ):
        if column not in [r[1] for r in connection.execute('PRAGMA table_info(answers)')]:
            connection.execute(f'ALTER TABLE answers ADD COLUMN {column} {definition}')
    if 'last_request_id' not in [r[1] for r in connection.execute('PRAGMA table_info(answers)')]:
        connection.execute('ALTER TABLE answers ADD COLUMN last_request_id TEXT')
    if 'mode' not in [r[1] for r in connection.execute('PRAGMA table_info(exams)')]:
        connection.execute("ALTER TABLE exams ADD COLUMN mode TEXT NOT NULL DEFAULT 'exam'")
    if 'training_checked' not in [r[1] for r in connection.execute('PRAGMA table_info(answers)')]:
        connection.execute(
            'ALTER TABLE answers ADD COLUMN training_checked INTEGER NOT NULL DEFAULT 0'
        )
    create_performance_indexes(connection)
    if 'access_code' not in [r[1] for r in connection.execute('PRAGMA table_info(users)')]:
        connection.execute('ALTER TABLE users ADD COLUMN access_code TEXT')
    connection.execute(
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_users_access_code ON users(access_code) WHERE access_code IS NOT NULL'
    )
    if not connection.in_transaction:
        connection.execute('BEGIN IMMEDIATE')
    connection.execute(
        'INSERT OR IGNORE INTO issued_student_codes SELECT access_code FROM users WHERE access_code IS NOT NULL'
    )
    for u in connection.execute(
        "SELECT id FROM users WHERE role='student' AND access_code IS NULL"
    ).fetchall():
        connection.execute(
            'UPDATE users SET access_code=? WHERE id=?', (issue_student_code(connection), u['id'])
        )
    if 'variant_code' not in [
        r[1] for r in connection.execute('PRAGMA table_info(fixed_variants)')
    ]:
        connection.execute('ALTER TABLE fixed_variants ADD COLUMN variant_code TEXT')
    connection.execute(
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_fixed_variant_code ON fixed_variants(variant_code) WHERE variant_code IS NOT NULL'
    )
    connection.execute(
        'INSERT OR IGNORE INTO issued_variant_codes SELECT variant_code FROM fixed_variants WHERE variant_code IS NOT NULL'
    )
    for v in connection.execute(
        'SELECT id FROM fixed_variants WHERE variant_code IS NULL'
    ).fetchall():
        connection.execute(
            'UPDATE fixed_variants SET variant_code=? WHERE id=?',
            (issue_variant_code(connection), v['id']),
        )
    connection.execute("UPDATE users SET password='' WHERE role='student' AND password<>''")
    if not connection.execute("SELECT 1 FROM users WHERE role='teacher'").fetchone():
        setup_login = os.environ.get('EGE_SETUP_LOGIN')
        initial_password = (
            os.environ.get('EGE_SETUP_PASSWORD')
            if setup_login
            else os.environ.get('EGE_ADMIN_PASSWORD') or secrets.token_urlsafe(12)
        )
        connection.execute(
            'INSERT INTO users(login,name,password,role) VALUES(?,?,?,?)',
            (setup_login or 'teacher', 'Учитель', hash_password(initial_password), 'teacher'),
        )
        if not setup_login:
            (data_directory / 'teacher-password.txt').write_text(
                'Логин: teacher\nПароль: ' + initial_password,
                encoding='utf-8',
            )

    if not connection.execute('SELECT 1 FROM tasks').fetchone():
        for pool in range(1, 28):
            title = f'Демонстрационное задание {pool}'
            body = (
                f'Это учебная заглушка пула №{pool}, а не полноценный вариант ЕГЭ.\n'
                f'Вычислите {pool} + {pool}. Ответ запишите целым числом.'
            )
            connection.execute(
                'INSERT INTO tasks(pool,title,body,kind,expected) VALUES(?,?,?,?,?)',
                (pool, title, body, 'number', str(pool * 2)),
            )

    demo_task_ids = []
    for pool in (19, 20, 21):
        task = connection.execute(
            'SELECT id FROM tasks WHERE pool=? AND title=? AND body LIKE ? '
            'AND deleted=0 ORDER BY id LIMIT 1',
            (pool, f'Демонстрационное задание {pool}', f'%Вычислите {pool} + {pool}.%'),
        ).fetchone()
        if task:
            demo_task_ids.append(task[0])
    if len(demo_task_ids) == 3:
        connection.execute(
            'INSERT OR IGNORE INTO linked_task_groups(title,task19,task20,task21) VALUES(?,?,?,?)',
            ('Демонстрационная связка 19–21 (замените реальными заданиями)', *demo_task_ids),
        )
    # Freeze legacy attempts at their current rules once, not at every settings change.
    connection.execute(
        "UPDATE exams SET scoring_snapshot=? WHERE scoring_snapshot=''",
        (json.dumps(load_scoring(connection)),),
    )
    connection.execute(
        "UPDATE exams SET exam_options=? WHERE exam_options=''",
        (json.dumps(load_preferences(connection)['conduct']),),
    )
