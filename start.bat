@echo off
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe py -3 -m venv .venv
if not exist .venv\Scripts\python.exe goto error
.venv\Scripts\python.exe --version >nul 2>&1
if errorlevel 1 goto broken_venv
.venv\Scripts\python.exe -c "import fastapi,uvicorn,multipart" 2>nul
if errorlevel 1 .venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto error
echo Запуск ЕГЭ-Практикума. Адреса подключения будут показаны ниже.
.venv\Scripts\python.exe run_server.py
set "SERVER_EXIT=%errorlevel%"
echo Нажмите любую клавишу, чтобы закрыть окно.
pause >nul
exit /b %SERVER_EXIT%
:broken_venv
echo Интерпретатор в .venv не запускается. Установите Python с Windows Launcher и выполните:
echo     py -3 -m venv --clear .venv
echo Затем запустите start.bat повторно.
goto failed
:error
echo Ошибка установки. Инструкция для автономной установки: README.md.
:failed
echo Нажмите любую клавишу, чтобы закрыть окно.
pause >nul
exit /b 1
