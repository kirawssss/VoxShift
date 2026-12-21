@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Lancement avec console (utile pour voir les erreurs)
if not exist .venv\Scripts\python.exe (
    echo Lance d'abord "Installer VoxShift.bat"
    pause
    exit /b 1
)
.venv\Scripts\python.exe app\main.py
if errorlevel 1 pause
