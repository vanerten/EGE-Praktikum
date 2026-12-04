import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import httpx
import pytest

from network_settings import listen_socket, load_port
from test_scoring import setup

ROOT = Path(__file__).resolve().parents[1]


def test_classroom_connection_is_teacher_only(tmp_path, monkeypatch):
    app, teacher, student, _ = setup(tmp_path, monkeypatch)
    monkeypatch.setattr(app, 'local_addresses', lambda: ['192.168.10.5', '10.0.0.7'])
    assert student.get('/api/admin/connection').status_code == 403
    assert teacher.get('/api/admin/connection').raise_for_status().json() == {
        'port': 80,
        'addresses': ['192.168.10.5', '10.0.0.7'],
    }


def test_port_configuration(tmp_path):
    config = tmp_path / 'server_config.json'
    assert load_port(config, {}) == 8000
    config.write_text(json.dumps({'port': 8080}), encoding='utf-8-sig')
    assert load_port(config, {}) == 8080
    assert load_port(environ={'EGE_CONFIG': str(config)}) == 8080
    assert load_port(config, {'EGE_PORT': '8001'}) == 8001
    for value in (0, 65536, True, 80.5, 'bad'):
        config.write_text(json.dumps({'port': value}), encoding='utf-8')
        with pytest.raises(ValueError):
            load_port(config, {})


def test_occupied_port_is_explained(tmp_path):
    with listen_socket(0) as listener:
        port = listener.getsockname()[1]
        env = os.environ | {'EGE_PORT': str(port), 'EGE_DATA': str(tmp_path), 'PYTHONUTF8': '1'}
        result = subprocess.run(
            [sys.executable, str(ROOT / 'run_server.py')],
            env=env,
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=15,
        )
        assert result.returncode == 1
        assert 'Не удалось открыть TCP-порт' in result.stdout
        assert 'setup_network.bat' in result.stdout
        assert not (tmp_path / 'exam.db').exists()


def test_launcher_and_connection_diagnostics(tmp_path):
    with socket.socket() as temporary:
        temporary.bind(('127.0.0.1', 0))
        port = temporary.getsockname()[1]
    env = os.environ | {
        'EGE_PORT': str(port),
        'EGE_DATA': str(tmp_path / 'data'),
        'EGE_ADMIN_PASSWORD': 'TestOnly123!',
        'PYTHONUTF8': '1',
    }
    log = tmp_path / 'server.log'
    with log.open('wb') as output:
        server = subprocess.Popen(
            [sys.executable, str(ROOT / 'run_server.py')],
            cwd=ROOT,
            env=env,
            stdout=output,
            stderr=output,
        )
        try:
            for _ in range(50):
                try:
                    response = httpx.get(f'http://127.0.0.1:{port}/', timeout=1, trust_env=False)
                    assert response.status_code == 200
                    break
                except httpx.TransportError:
                    time.sleep(0.1)
            else:
                raise AssertionError(log.read_text(encoding='utf-8'))
            checked = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / 'network_check.py'),
                    '--host',
                    '127.0.0.1',
                    '--port',
                    str(port),
                ],
                env=env,
                capture_output=True,
                text=True,
                encoding='utf-8',
                timeout=15,
            )
            assert checked.returncode == 0, checked.stdout + checked.stderr
            assert 'Приложение доступно' in checked.stdout
        finally:
            server.terminate()
            server.wait(timeout=10)
    assert f'http://localhost:{port}' in log.read_text(encoding='utf-8')
