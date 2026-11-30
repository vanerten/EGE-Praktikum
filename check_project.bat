@echo off
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"
.venv\Scripts\python.exe scripts\check_project.py --browser --benchmark
if errorlevel 1 echo Проверки не пройдены. Проверьте сообщения выше.
echo Нажмите любую клавишу, чтобы закрыть окно.
pause >nul
