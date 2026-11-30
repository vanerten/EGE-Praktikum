@echo off
chcp 65001 >nul
set "PYTHONUTF8=1"
setlocal
cd /d "%~dp0"
set "EGE_DATA=%~dp0data"
if not exist "runtime\python.exe" (
 echo Не найден встроенный Python. Полностью извлеките ZIP в отдельную папку.
 pause >nul
 exit /b 1
)
echo Запуск портативного ЕГЭ-Практикума.
echo Адреса подключения будут показаны ниже.
echo Реквизиты учителя: data\teacher-password.txt
runtime\python.exe -B run_server.py
set "SERVER_EXIT=%errorlevel%"
echo Нажмите любую клавишу, чтобы закрыть окно.
pause >nul
exit /b %SERVER_EXIT%
