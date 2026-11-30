@echo off
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"
.venv\Scripts\python.exe export_bank.py
if errorlevel 1 echo Ошибка экспорта. Проверьте сообщение выше.
echo Нажмите любую клавишу, чтобы закрыть окно.
pause >nul
