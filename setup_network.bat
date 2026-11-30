@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_network.ps1"
if errorlevel 1 (
 echo Не удалось настроить сеть. Проверьте сообщение выше.
 pause >nul
)
