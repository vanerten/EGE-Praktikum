import os
from pathlib import Path
import sqlite3
import subprocess
import sys


def test_installer_creates_teacher_without_password_file_and_keeps_profile(tmp_path):
    root = Path(__file__).resolve().parents[1]
    data = tmp_path / 'EGE-Praktikum' / 'data'
    credentials = os.environ | {
        'LOCALAPPDATA': str(tmp_path),
        'EGE_SETUP_LOGIN': 'учитель',
        'EGE_SETUP_PASSWORD': 'InstallerTest123!',
    }
    command = [sys.executable, 'installed_launcher.py', '--setup-profile']
    failed = subprocess.run(
        command, cwd=root, env=credentials | {'EGE_SETUP_PASSWORD': 'short'}, capture_output=True
    )
    assert failed.returncode != 0
    assert not (data / 'exam.db').exists()
    subprocess.run(command, cwd=root, env=credentials, check=True)
    subprocess.run(command, cwd=root, env=credentials | {'EGE_SETUP_LOGIN': 'other'}, check=True)
    connection = sqlite3.connect(data / 'exam.db')
    try:
        login, stored = connection.execute(
            "SELECT login,password FROM users WHERE role='teacher'"
        ).fetchone()
    finally:
        connection.close()
    assert login == 'учитель'
    assert stored and credentials['EGE_SETUP_PASSWORD'] not in stored
    assert not (data / 'teacher-password.txt').exists()
