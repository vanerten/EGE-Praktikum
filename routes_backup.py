"""Маршруты копирования отделены от расчётов и экзаменационных действий."""

from collections.abc import Callable
from pathlib import Path
import tempfile

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from backups import create_backup, validate_backup, list_backups

MAX_ARCHIVE_BYTES = 1024**3
UPLOAD_CHUNK_BYTES = 1024**2


def build_backup_router(data_directory: Path, authenticate: Callable) -> APIRouter:
    """Привязать маршруты к конкретной базе, не импортируя глобальный app."""
    router = APIRouter(prefix='/api/admin', tags=['Резервные копии'])

    @router.post('/backups')
    def backup_now(request: Request):
        authenticate(request, True)
        archive = create_backup(data_directory)
        return {'filename': archive.name}

    @router.get('/backups')
    def backup_list(request: Request):
        authenticate(request, True)
        return {
            'pending': (data_directory / 'restore-pending.zip').exists(),
            'files': list_backups(data_directory),
        }

    @router.get('/backups/{name}')
    def download_backup(name: str, request: Request):
        authenticate(request, True)
        if Path(name).name != name or not name.startswith('backup-') or not name.endswith('.zip'):
            raise HTTPException(400, 'Некорректное имя')
        archive = data_directory / 'backups' / name
        if not archive.is_file():
            raise HTTPException(404, 'Копия не найдена')
        return FileResponse(archive, filename=name, media_type='application/zip')

    @router.post('/restore')
    async def schedule_restore(
        request: Request, file: UploadFile = File(...), preview: bool = False
    ):
        authenticate(request, True)
        pending = data_directory / 'restore-pending.zip'
        if not preview and pending.exists():
            raise HTTPException(409, 'Восстановление уже запланировано. Перезапустите сервер')

        with tempfile.TemporaryDirectory(dir=data_directory) as temporary:
            folder = Path(temporary)
            archive = folder / 'upload.zip'
            size = 0
            with archive.open('wb') as output:
                while chunk := await file.read(UPLOAD_CHUNK_BYTES):
                    size += len(chunk)
                    if size > MAX_ARCHIVE_BYTES:
                        raise HTTPException(400, 'Архив больше 1 ГБ')
                    output.write(chunk)
            try:
                counts = await run_in_threadpool(
                    validate_backup, archive, folder / 'validated', with_counts=preview
                )
            except Exception:
                raise HTTPException(
                    400, 'Архив повреждён или не является резервной копией приложения'
                )
            if preview:
                return {'ok': True, **counts}
            if pending.exists():
                raise HTTPException(409, 'Восстановление уже запланировано. Перезапустите сервер')
            archive.rename(pending)

        return {'ok': True, 'restart_required': True}

    return router
