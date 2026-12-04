"""Общие настройки порта и проверка локального запуска сервера."""

import json
import os
from pathlib import Path
import socket

ROOT = Path(__file__).resolve().parent
CONFIG_FILE = ROOT / 'server_config.json'
DEFAULT_PORT = 8000


def load_port(config_path: Path | None = None, environ=None) -> int:
    """EGE_PORT переопределяет файл; при отсутствии обоих используется 8000."""
    environment = os.environ if environ is None else environ
    if config_path is None:
        config_path = Path(environment.get('EGE_CONFIG', CONFIG_FILE))
    raw = environment.get('EGE_PORT')
    if raw is None:
        if config_path.exists():
            try:
                config = json.loads(config_path.read_text(encoding='utf-8-sig'))
                raw = config['port']
            except (ValueError, KeyError, TypeError) as error:
                raise ValueError('Не удалось прочитать port из server_config.json.') from error
        else:
            raw = DEFAULT_PORT
    if isinstance(raw, bool) or not isinstance(raw, (str, int)):
        raise ValueError('Порт должен быть целым числом от 1 до 65535.')
    try:
        port = int(raw)
    except ValueError as error:
        raise ValueError('Порт должен быть целым числом от 1 до 65535.') from error
    if not 1 <= port <= 65535:
        raise ValueError('Порт должен быть целым числом от 1 до 65535.')
    return port


def listen_socket(port: int) -> socket.socket:
    """Занять порт до запуска Uvicorn, исключив гонку проверки и запуска."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == 'nt':
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(('0.0.0.0', port))
        return listener
    except OSError:
        listener.close()
        raise


def local_addresses() -> list[str]:
    """Показать возможные IPv4; наличие маршрута проверяется с ПК ученика."""
    try:
        addresses = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except OSError:
        return []
    return sorted(
        {item[4][0] for item in addresses if not item[4][0].startswith(('127.', '169.254.'))}
    )
