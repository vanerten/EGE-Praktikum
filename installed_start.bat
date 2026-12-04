@echo off
chcp 65001 >nul
setlocal
set "PYTHONUTF8=1"
cd /d "%~dp0"
set "EGE_HOME=%LOCALAPPDATA%\EGE-Praktikum"
set "EGE_DATA=%EGE_HOME%\data"
set "EGE_CONFIG=%EGE_HOME%\server_config.json"
set "EGE_ADMIN_PASSWORD="
runtime\python.exe -B installed_launcher.py
set "SERVER_EXIT=%errorlevel%"
if not "%SERVER_EXIT%"=="0" pause
exit /b %SERVER_EXIT%
