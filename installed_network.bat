@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_network.ps1" -ConfigPath "%LOCALAPPDATA%\EGE-Praktikum\server_config.json"
if errorlevel 1 pause
