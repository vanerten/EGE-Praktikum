"""Start the installed edition and open the correct local server in a browser."""

import argparse
import asyncio
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hmac
import os
from pathlib import Path
import secrets
import tempfile
import time
import urllib.request
import webbrowser

from fastapi import Request, Response
import uvicorn

from network_settings import load_port, listen_socket
from run_server import logging_config

MUTEX = 'EGE-Praktikum-Installed'
READY_PATH = '/_ege_installed_ready'


@contextmanager
def installed_mutex():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    ctypes.set_last_error(0)
    handle = create(None, False, MUTEX)
    already_open = ctypes.get_last_error() == 183
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield not already_open
    finally:
        close(handle)


def proof(identity, challenge):
    return hmac.digest(identity.encode('ascii'), challenge.encode('ascii'), 'sha256').hex()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def wait_for_instance(port, identity_path):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    url = f'http://127.0.0.1:{port}{READY_PATH}'
    for _ in range(24):
        try:
            identity = identity_path.read_text(encoding='ascii')
            challenge = secrets.token_hex(16)
            request = urllib.request.Request(url, headers={'X-EGE-Challenge': challenge})
            with opener.open(request, timeout=0.25) as response:
                if response.status == 204 and hmac.compare_digest(
                    response.headers.get('X-EGE-Proof', '').encode('ascii'),
                    proof(identity, challenge).encode('ascii'),
                ):
                    return True
        except (OSError, ValueError):
            pass
        time.sleep(0.25)
    return False


def open_local_page(port):
    try:
        if webbrowser.open(f'http://127.0.0.1:{port}/'):
            return
    except (OSError, webbrowser.Error):
        pass
    print(f'Откройте в браузере: http://127.0.0.1:{port}/', flush=True)


def run_server(listener, port, identity, open_browser):
    from app import app

    @app.middleware('http')
    async def ready(request: Request, call_next):
        if request.method != 'GET' or request.url.path != READY_PATH:
            return await call_next(request)
        challenge = request.headers.get('x-ege-challenge', '')
        if (
            request.client
            and request.client.host == '127.0.0.1'
            and len(challenge) == 32
            and all(c in '0123456789abcdef' for c in challenge)
        ):
            return Response(status_code=204, headers={'X-EGE-Proof': proof(identity, challenge)})
        return Response(status_code=404)

    class InstalledServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets)
            if self.started and open_browser:
                await asyncio.to_thread(open_local_page, port)

    config = uvicorn.Config(
        app, host='0.0.0.0', port=port, log_config=logging_config(), proxy_headers=False
    )
    InstalledServer(config).run(sockets=[listener])


def setup_profile(data):
    login = os.environ.get('EGE_SETUP_LOGIN', '').strip()
    password = os.environ.get('EGE_SETUP_PASSWORD', '')
    if not 1 <= len(login) <= 100 or any(ch.isspace() for ch in login):
        raise SystemExit('Логин: 1–100 символов без пробелов.')
    if not 8 <= len(password) <= 200 or not password.strip():
        raise SystemExit('Пароль: 8–200 символов.')
    if (data / 'exam.db').exists():
        return
    data.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='profile-', dir=data.parent) as stage:
        os.environ['EGE_DATA'] = stage
        os.environ['EGE_SETUP_LOGIN'] = login
        import app  # noqa: F401 — инициализирует новую базу во временной папке

        (Path(stage) / 'exam.db').rename(data / 'exam.db')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-browser', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--setup-profile', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.setup_profile:
        setup_profile(Path(os.environ['LOCALAPPDATA']) / 'EGE-Praktikum' / 'data')
        return
    data = Path(os.environ['EGE_DATA'])
    if not (data / 'exam.db').is_file():
        raise SystemExit('Сначала создайте профиль учителя в установщике ЕГЭ-Практикума.')
    identity_path = data.parent / 'installation-token.txt'
    try:
        port = load_port()
        with installed_mutex() as first:
            if not first:
                if not wait_for_instance(port, identity_path):
                    raise SystemExit('ЕГЭ-Практикум уже запущен. Проверьте порт и окно сервера.')
                if not args.no_browser:
                    open_local_page(port)
                return
            with listen_socket(port) as listener:
                data.parent.mkdir(parents=True, exist_ok=True)
                identity = secrets.token_hex(32)
                identity_path.write_text(identity, encoding='ascii')
                print(f'На этом компьютере: http://127.0.0.1:{port}/', flush=True)
                print('Войдите под логином и паролем, выбранными при установке.', flush=True)
                run_server(listener, port, identity, not args.no_browser)
    except ValueError as error:
        raise SystemExit(f'Проверьте сетевые настройки: {error}') from error
    except OSError as error:
        raise SystemExit(
            f'Не удалось запустить приложение: {error}\n'
            'Если порт занят, закройте другое приложение или запустите «Настроить сеть».'
        ) from error


if __name__ == '__main__':
    main()
