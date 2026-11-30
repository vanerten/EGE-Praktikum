"""Двухшаговый импорт: временный предпросмотр, затем атомарная запись в банк."""

import json
from pathlib import Path
import re
import secrets
import shutil
from threading import Lock
import time

from fastapi import APIRouter, HTTPException, Request
from task_metadata import save_metadata
from fastapi.responses import FileResponse

from answer_rules import validate_rules
from source_import import (
    ImportProblem,
    PublicFetcher,
    canonical_task_url,
    draft_from_task,
    extract_task,
)

PREVIEW_TTL = 3600


def build_source_import_router(data, connect, authenticate, task_values, answer_layout, image_type):
    router = APIRouter(prefix='/api/admin/source-import', tags=['Импорт с сайта'])
    staging = Path(data) / 'import-previews'
    operation = Lock()

    def preview_record(token, uid):
        if not re.fullmatch('[a-f0-9]{48}', token):
            raise HTTPException(404, 'Предпросмотр не найден')
        folder = staging / token
        try:
            record = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            raise HTTPException(404, 'Предпросмотр не найден. Получите задание заново.') from None
        if record['teacher_id'] != uid:
            raise HTTPException(403, 'Предпросмотр принадлежит другому учителю')
        if time.time() - record['created'] > PREVIEW_TTL:
            raise HTTPException(410, 'Срок предпросмотра истёк. Получите задание заново.')
        return folder, record

    def duplicates(c, url):
        return [
            dict(row)
            for row in c.execute(
                'SELECT id,title FROM tasks WHERE source_url=? AND deleted=0 ORDER BY id', (url,)
            )
        ]

    @router.post('/preview')
    def preview(request: Request, values: dict):
        teacher = authenticate(request, True)
        if not isinstance(values.get('url'), str) or len(values['url']) > 2000:
            raise HTTPException(400, 'Укажите ссылку или ID задания')
        try:
            url = canonical_task_url(values['url'])
        except (ImportProblem, ValueError) as error:
            raise HTTPException(400, str(error)) from None
        if not operation.acquire(blocking=False):
            raise HTTPException(409, 'Другой импорт ещё выполняется. Подождите его завершения.')
        folder = None
        fetcher = None
        try:
            staging.mkdir(exist_ok=True)
            for candidate in staging.iterdir():
                if (
                    candidate.is_dir()
                    and re.fullmatch('[a-f0-9]{48}', candidate.name)
                    and time.time() - candidate.stat().st_mtime > PREVIEW_TTL
                ):
                    shutil.rmtree(candidate)
            if sum(item.is_dir() for item in staging.iterdir()) >= 8:
                raise HTTPException(
                    409,
                    'Слишком много открытых предпросмотров. Закройте предыдущие или повторите через час.',
                )
            token = secrets.token_hex(24)
            folder = staging / token
            folder.mkdir()
            fetcher = PublicFetcher()
            fetcher.download(url, folder / 'page.html', limit=4 * 1024 * 1024)
            task = extract_task(
                (folder / 'page.html').read_text(encoding='utf-8'),
                url.rstrip('/').split('task-')[-1],
            )
            draft = draft_from_task(task, url)
            for index, asset in enumerate(draft['assets']):
                path = folder / str(index)
                asset['size'] = fetcher.download(asset['url'], path)
                asset['name'] = (
                    re.sub(
                        r'[\x00-\x1f\x7f]', '', str(asset['name']).replace('\\', '/').split('/')[-1]
                    )[:180]
                    or 'file'
                )
                asset['image_type'] = image_type(path)
                if asset['image'] and not asset['image_type']:
                    raise ImportProblem(
                        'Формат изображения не поддерживается. Нужны PNG, JPEG, GIF или WebP; задание не добавлено.'
                    )
                asset['index'] = index
                asset['preview_url'] = f'/api/admin/source-import/{token}/files/{index}'
            with connect() as c:
                draft['duplicates'] = duplicates(c, url)
            if draft['duplicates']:
                draft['warnings'].append(
                    'Задание с этим источником уже есть в банке. Повторное сохранение заблокировано.'
                )
            record = draft | {'created': time.time(), 'teacher_id': teacher['id']}
            (folder / 'manifest.json').write_text(
                json.dumps(record, ensure_ascii=False), encoding='utf-8'
            )
            (folder / 'page.html').unlink()
            return draft | {'token': token}
        except (ImportProblem, UnicodeError, OSError) as error:
            if folder:
                shutil.rmtree(folder, ignore_errors=True)
            raise HTTPException(400, f'Импорт не выполнен: {error}') from None
        except Exception:
            if folder:
                shutil.rmtree(folder, ignore_errors=True)
            raise
        finally:
            if fetcher:
                fetcher.close()
            operation.release()

    @router.get('/{token}/files/{index}')
    def preview_file(request: Request, token: str, index: int, inline: bool = False):
        teacher = authenticate(request, True)
        folder, record = preview_record(token, teacher['id'])
        if not 0 <= index < len(record['assets']):
            raise HTTPException(404, 'Вложение не найдено')
        asset = record['assets'][index]
        path = folder / str(index)
        if not path.is_file():
            raise HTTPException(404, 'Вложение отсутствует. Получите задание заново.')
        if inline and not asset['image_type']:
            raise HTTPException(400, 'Встроенный просмотр доступен только для изображений')
        return FileResponse(
            path,
            filename=asset['name'],
            media_type=asset['image_type'] if inline else 'application/octet-stream',
            content_disposition_type='inline' if inline else 'attachment',
        )

    @router.delete('/{token}')
    def cancel(request: Request, token: str):
        teacher = authenticate(request, True)
        with operation:
            folder, _ = preview_record(token, teacher['id'])
            shutil.rmtree(folder)
        return {'ok': True}

    @router.post('/{token}/commit')
    def commit(request: Request, token: str, values: dict):
        teacher = authenticate(request, True)
        with operation:
            folder, record = preview_record(token, teacher['id'])
            # The client can edit the task, never the source URL or staged file paths.
            task = task_values(values)
            layout = answer_layout(values)
            rules = validate_rules(values)
            copied = []
            try:
                with connect() as c:
                    c.execute('BEGIN IMMEDIATE')
                    existing = duplicates(c, record['source_url'])
                    if existing:
                        raise HTTPException(
                            409,
                            'Этот источник уже сохранён: задания '
                            + ', '.join(str(t['id']) for t in existing),
                        )
                    tid = c.execute(
                        'INSERT INTO tasks(pool,title,body,kind,expected,answer_rows,answer_cols,grading_rules,source_url,source_id) VALUES(?,?,?,?,?,?,?,?,?,?)',
                        (*task, *layout, rules, record['source_url'], record['source_id']),
                    ).lastrowid
                    save_metadata(c, tid, values)
                    for index, asset in enumerate(record['assets']):
                        if (folder / str(index)).stat().st_size != asset['size']:
                            raise OSError('Изменился размер временного вложения')
                        fid = secrets.token_hex(24)
                        path = Path(data) / 'files' / fid
                        copied.append(path)
                        shutil.copyfile(folder / str(index), path)
                        c.execute(
                            'INSERT INTO files(id,name,size,task_id) VALUES(?,?,?,?)',
                            (fid, asset['name'], asset['size'], tid),
                        )
            except OSError:
                for path in copied:
                    path.unlink(missing_ok=True)
                raise HTTPException(
                    409,
                    'Не удалось сохранить вложения. Задание не добавлено; проверьте свободное место и повторите получение.',
                ) from None
            except Exception:
                for path in copied:
                    path.unlink(missing_ok=True)
                raise
            shutil.rmtree(folder, ignore_errors=True)
            return {'id': tid, 'files': len(record['assets'])}

    return router
