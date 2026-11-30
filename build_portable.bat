@echo off
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe goto error
.venv\Scripts\python.exe build_portable.py
if errorlevel 1 goto error
echo Нажмите любую клавишу, чтобы закрыть окно.
pause >nul
exit /b 0
:error
echo Ошибка сборки. Сначала установите зависимости проекта через start.bat.
echo Нажмите любую клавишу, чтобы закрыть окно.
pause >nul
exit /b 1
