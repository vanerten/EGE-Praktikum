"""Проверка подключения с ученического компьютера (Windows или Linux)."""

import argparse
import socket
import urllib.error
import urllib.request
from network_settings import load_port


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', help='IPv4 или имя компьютера учителя')
    parser.add_argument('--port', type=int)
    args = parser.parse_args()
    host = (
        args.host or input('Введите IP компьютера учителя (на сервере можно localhost): ').strip()
    )
    port = args.port or load_port()
    if not host or any(char in host for char in '/\\?#@:') or not 1 <= port <= 65535:
        raise SystemExit('Укажите IPv4/имя компьютера без http:// и правильный порт.')
    try:
        with socket.create_connection((host, port), timeout=4):
            print(f'TCP-подключение к {host}:{port} установлено.')
        # Для локальной проверки не использовать внешние HTTP-прокси.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f'http://{host}:{port}/', timeout=4) as response:
            content = response.read(1024 * 1024).decode('utf-8', errors='replace')
            if response.status == 200 and 'ЕГЭ-Практикум' in content:
                print(f'Приложение доступно. Откройте http://{host}:{port}')
            else:
                raise SystemExit('На этом порту отвечает другой сервис. Проверьте адрес и порт.')
    except (OSError, urllib.error.URLError) as error:
        print('Подключиться не удалось:', error)
        print(
            'Проверьте: сервер запущен, IP и порт верны, компьютеры видят друг друга, правило брандмауэра разрешено.'
        )
        raise SystemExit(1)


if __name__ == '__main__':
    main()
