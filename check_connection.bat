@echo off
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"
if exist runtime\python.exe (
 runtime\python.exe network_check.py
) else (
 .venv\Scripts\python.exe network_check.py
)
echo Нажмите любую клавишу, чтобы закрыть окно.
pause >nul
