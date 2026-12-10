"""Additive content-only ZIP exchange. No users, sessions or submitted work."""

import json
import secrets
import sqlite3
import time
import zipfile
from pathlib import Path
from task_metadata import metadata_values, save_metadata
from practice import solution_explanation

FORMAT = 'ege-praktikum-bank-v1'


def export_zip(data, target):
    data = Path(data)
    source = sqlite3.connect(data / 'exam.db')
    snapshot = sqlite3.connect(':memory:')
    try:
        source.backup(snapshot)
    finally:
        source.close()
    snapshot.row_factory = sqlite3.Row
    try:
        document = {'format': FORMAT}
        for table in (
            'tasks',
            'linked_task_groups',
            'fixed_variants',
            'fixed_variant_tasks',
            'task_replacements',
        ):
            document[table] = [dict(r) for r in snapshot.execute('SELECT * FROM ' + table)]
        document['files'] = [
            dict(r)
            for r in snapshot.execute(
                'SELECT id,name,size,task_id FROM files WHERE task_id IS NOT NULL AND exam_id IS NULL'
            )
        ]
        with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('bank.json', json.dumps(document, ensure_ascii=False))
            for file in document['files']:
                fid = file['id']
                if Path(fid).name != fid or '/' in fid or '\\' in fid:
                    raise ValueError('Некорректный идентификатор файла')
                archive.write(data / 'files' / fid, 'files/' + fid)
        return document
    finally:
        snapshot.close()


def read_zip(path, validate_task, validate_layout, validate_rules):
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        names = [i.filename for i in infos]
        if (
            len(infos) > 10001
            or len(set(names)) != len(names)
            or sum(i.file_size for i in infos) > 1024**3
        ):
            raise ValueError('Архив слишком большой или содержит дубликаты')
        if archive.getinfo('bank.json').file_size > 20 * 1024**2:
            raise ValueError('Описание банка слишком большое')
        d = json.loads(archive.read('bank.json'))
        if not isinstance(d, dict) or d.get('format') != FORMAT:
            raise ValueError('Нужен ZIP банка, созданный в панели учителя')
        for key in (
            'tasks',
            'linked_task_groups',
            'fixed_variants',
            'fixed_variant_tasks',
            'task_replacements',
            'files',
        ):
            if not isinstance(d.get(key), list) or len(d[key]) > 10000:
                raise ValueError('Некорректный раздел ' + key)

        def identities(rows):
            ids = [r.get('id') for r in rows if isinstance(r, dict)]
            if (
                len(ids) != len(rows)
                or any(type(i) is not int or i < 1 for i in ids)
                or len(set(ids)) != len(ids)
            ):
                raise ValueError('Некорректные номера объектов')
            return set(ids)

        task_ids = identities(d['tasks'])
        variant_ids = identities(d['fixed_variants'])
        identities(d['linked_task_groups'])
        tasks = {t['id']: t for t in d['tasks']}
        for t in d['tasks']:
            validate_task(t)
            validate_layout(t)
            t['grading_rules'] = validate_rules(t)
            metadata_values(t)
            t['solution_explanation'] = solution_explanation(t.get('solution_explanation', ''))
            if t.get('enabled', 1) not in (0, 1) or t.get('deleted', 0) not in (0, 1):
                raise ValueError('Некорректный статус задания')
        for g in d['linked_task_groups']:
            if g.get('enabled', 1) not in (0, 1) or g.get('deleted', 0) not in (0, 1):
                raise ValueError('Некорректный статус связки')
            if not isinstance(g.get('title'), str) or not 1 <= len(g['title']) <= 200:
                raise ValueError('Некорректная связка')
            for n in (19, 20, 21):
                if g.get('task' + str(n)) not in task_ids or tasks[g['task' + str(n)]]['pool'] != n:
                    raise ValueError('Неверные задания связки')
        for v in d['fixed_variants']:
            if (
                not isinstance(v.get('title'), str)
                or not 1 <= len(v['title']) <= 200
                or type(v.get('duration')) is not int
                or not 0 <= v['duration'] <= 1440
                or v.get('practice', 0) not in (0, 1)
                or v.get('show_explanations') not in (None, 0, 1)
                or v.get('deleted', 0) not in (0, 1)
                or type(v.get('revision', 1)) is not int
                or v.get('revision', 1) < 1
            ):
                raise ValueError('Некорректный вариант')
        members = {i: [] for i in variant_ids}
        for m in d['fixed_variant_tasks']:
            if (
                m.get('variant_id') not in variant_ids
                or m.get('task_id') not in task_ids
                or type(m.get('pool')) is not int
                or not 1 <= m['pool'] <= 729
                or (m['pool'] - 1) % 27 + 1 != tasks[m['task_id']]['pool']
            ):
                raise ValueError('Некорректный состав варианта')
            members[m['variant_id']].append(m['pool'])
        for v in d['fixed_variants']:
            pools = members[v['id']]
            if (
                not pools
                or len(set(pools)) != len(pools)
                or (not v.get('practice') and sorted(pools) != list(range(1, 28)))
            ):
                raise ValueError('Вариант неполный или содержит повторные номера')
        previous = set()
        for link in d['task_replacements']:
            if (
                link.get('previous_id') not in task_ids
                or link.get('next_id') not in task_ids
                or link['previous_id'] in previous
            ):
                raise ValueError('Некорректная цепочка редакций')
            previous.add(link['previous_id'])
        file_ids = set()
        allowed = {'bank.json'}
        for f in d['files']:
            fid = f.get('id')
            name = f.get('name')
            if (
                not isinstance(fid, str)
                or not fid
                or '/' in fid
                or '\\' in fid
                or ':' in fid
                or fid in ('.', '..')
                or fid in file_ids
                or f.get('task_id') not in task_ids
                or not isinstance(name, str)
                or not 1 <= len(name) <= 255
            ):
                raise ValueError('Некорректное вложение')
            info = archive.getinfo('files/' + fid)
            if info.file_size > 20 * 1024**2 or info.file_size != f.get('size'):
                raise ValueError('Некорректный размер вложения')
            file_ids.add(fid)
            allowed.add('files/' + fid)
        if set(names) != allowed:
            raise ValueError('В архиве обнаружены посторонние файлы')
        if archive.testzip():
            raise ValueError('Архив повреждён')
        return d


def import_zip(c, path, document, data, issue_code):
    """Caller owns the transaction; files are removed if any operation fails."""
    copied = []
    tasks = {}
    groups = {}
    variants = {}
    codes = []
    try:
        for t in document['tasks']:
            tasks[t['id']] = c.execute(
                'INSERT INTO tasks(pool,title,body,kind,expected,enabled,deleted,answer_rows,answer_cols,grading_rules) VALUES(?,?,?,?,?,?,?,?,?,?)',
                (
                    t['pool'],
                    t['title'],
                    t['body'],
                    t['kind'],
                    t.get('expected', ''),
                    t.get('enabled', 1),
                    t.get('deleted', 0),
                    t.get('answer_rows', 0),
                    t.get('answer_cols', 0),
                    t.get('grading_rules', '{}'),
                ),
            ).lastrowid
            save_metadata(c, tasks[t['id']], t)
            c.execute(
                'UPDATE tasks SET source_url=?,source_id=?,solution_explanation=? WHERE id=?',
                (
                    str(t.get('source_url', ''))[:2000],
                    str(t.get('source_id', ''))[:100],
                    t.get('solution_explanation', ''),
                    tasks[t['id']],
                ),
            )
        for g in document['linked_task_groups']:
            groups[g['id']] = c.execute(
                'INSERT INTO linked_task_groups(title,task19,task20,task21,enabled,deleted) VALUES(?,?,?,?,?,?)',
                (
                    g['title'],
                    *[tasks[g['task' + str(n)]] for n in (19, 20, 21)],
                    g.get('enabled', 1),
                    g.get('deleted', 0),
                ),
            ).lastrowid
        for v in document['fixed_variants']:
            old = v.get('variant_code')
            code = old
            if (
                not isinstance(code, str)
                or len(code) != 6
                or not code.isascii()
                or not code.isdigit()
                or c.execute('SELECT 1 FROM issued_variant_codes WHERE code=?', (code,)).fetchone()
            ):
                code = issue_code(c)
            else:
                c.execute('INSERT INTO issued_variant_codes VALUES(?)', (code,))
            variants[v['id']] = c.execute(
                'INSERT INTO fixed_variants(title,duration,created,variant_code,practice,deleted,revision,show_explanations) VALUES(?,?,?,?,?,?,?,?)',
                (
                    v['title'],
                    v['duration'],
                    time.time(),
                    code,
                    v.get('practice', 0),
                    v.get('deleted', 0),
                    v.get('revision', 1),
                    v.get('show_explanations'),
                ),
            ).lastrowid
            codes.append({'title': v['title'], 'old_code': old, 'code': code})
        for m in document['fixed_variant_tasks']:
            c.execute(
                'INSERT INTO fixed_variant_tasks VALUES(?,?,?)',
                (variants[m['variant_id']], m['pool'], tasks[m['task_id']]),
            )
        for link in document['task_replacements']:
            c.execute(
                'INSERT INTO task_replacements VALUES(?,?)',
                (tasks[link['previous_id']], tasks[link['next_id']]),
            )
        with zipfile.ZipFile(path) as archive:
            for f in document['files']:
                fid = secrets.token_hex(24)
                dest = Path(data) / 'files' / fid
                copied.append(dest)
                with archive.open('files/' + f['id']) as src, dest.open('xb') as out:
                    import shutil

                    shutil.copyfileobj(src, out)
                c.execute(
                    'INSERT INTO files(id,name,size,task_id) VALUES(?,?,?,?)',
                    (fid, f['name'], f['size'], tasks[f['task_id']]),
                )
        return {
            'tasks': len(tasks),
            'groups': len(groups),
            'variants': len(variants),
            'files': len(copied),
            'codes': codes,
        }, copied
    except Exception:
        for file in copied:
            file.unlink(missing_ok=True)
        raise
