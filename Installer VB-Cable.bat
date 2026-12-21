@echo off
cd /d "%~dp0"
title Installation de VB-Cable
powershell -NoProfile -ExecutionPolicy Bypass -File "tools\setup\install_vbcable.ps1"
pause
