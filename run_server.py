"""Запуск сервера с русскими сообщениями в терминале."""

import copy
import logging
import sys

import uvicorn
from uvicorn.config import LOGGING_CONFIG
from network_settings import load_port, listen_socket, local_addresses


class RussianFormatter(logging.Formatter):
    messages = {
        'Started server process [%d]': 'Запущен процесс сервера [%d]',
        'Finished server process [%d]': 'Процесс сервера завершён [%d]',
        'Waiting for application startup.': 'Подготовка приложения к запуску.',
        'Application startup complete.': 'Приложение готово к работе.',
        'Application startup failed. Exiting.': 'Ошибка запуска приложения. Завершение работы.',
        'Shutting down': 'Остановка сервера.',
        'Waiting for application shutdown.': 'Ожидание завершения приложения.',
        'Application shutdown complete.': 'Приложение остановлено.',
        'Application shutdown failed. Exiting.': 'Ошибка при остановке приложения.',
        'Waiting for connections to close. (CTRL+C to force quit)': 'Ожидание закрытия соединений. Для принудительного выхода нажмите Ctrl+C.',
        'Waiting for background tasks to complete. (CTRL+C to force quit)': 'Ожидание завершения фоновых задач. Для принудительного выхода нажмите Ctrl+C.',
        'Exception in ASGI application\n': 'Ошибка при обработке запроса приложением.\n',
    }
    levels = {
        'INFO': 'ИНФО',
        'WARNING': 'ПРЕДУПРЕЖДЕНИЕ',
        'ERROR': 'ОШИБКА',
        'CRITICAL': 'КРИТИЧЕСКАЯ ОШИБКА',
        'DEBUG': 'ОТЛАДКА',
    }

    def format(self, record):
        local = copy.copy(record)
        local.levelname = self.levels.get(record.levelname, record.levelname)
        if (
            record.name == 'uvicorn.access'
            and isinstance(record.args, tuple)
            and len(record.args) == 5
        ):
            address, method, path, version, status = record.args
            local.msg = f'Запрос от {address}: {method} {path} — код {status}'
            local.args = ()
        elif isinstance(record.msg, str) and record.msg in self.messages:
            local.msg = self.messages[record.msg]
        elif isinstance(record.msg, str) and record.msg.startswith('Uvicorn running on '):
            local.msg = record.msg.replace('Uvicorn running on ', 'Сервер работает: ').replace(
                '(Press CTRL+C to quit)', '(для остановки нажмите Ctrl+C)'
            )
        return super().format(local)


def logging_config():
    config = copy.deepcopy(LOGGING_CONFIG)
    for name in ('default', 'access'):
        config['formatters'][name] = {'()': RussianFormatter, 'fmt': '%(levelname)s: %(message)s'}
    return config


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    try:
        port = load_port()
    except (ValueError, OSError) as error:
        raise SystemExit('Ошибка настроек сети: ' + str(error))
    try:
        listener = listen_socket(port)
    except OSError as error:
        print(f'Не удалось открыть TCP-порт {port}: {error}')
        print('Порт может быть занят другим сервером или зарезервирован Windows.')
        print(
            'Закройте другую копию либо выберите другой порт через setup_network.bat или server_config.json.'
        )
        raise SystemExit(1)
    print(f'На этом компьютере: http://localhost:{port}', flush=True)
    addresses = local_addresses()
    for address in addresses:
        print(f'Возможный адрес для учеников: http://{address}:{port}', flush=True)
    if not addresses:
        print(
            f'IP сети не определён. Уточните IPv4 через ipconfig; адрес: http://IP:{port}',
            flush=True,
        )
    print(
        'Если страница доступна здесь, но не у учеников: выполните setup_network.bat на сервере.',
        flush=True,
    )
    print(
        'Проверка с компьютера ученика: check_connection.bat (или откройте адрес в браузере).',
        flush=True,
    )
    with listener:
        config = uvicorn.Config('app:app', host='0.0.0.0', port=port, log_config=logging_config())
        uvicorn.Server(config).run(sockets=[listener])


if __name__ == '__main__':
    main()
