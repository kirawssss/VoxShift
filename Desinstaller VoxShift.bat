@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Ceci supprime les raccourcis et l'environnement Python de VoxShift.
echo Tes voix (models), tes sons (sounds) et tes reglages sont conserves.
choice /M "Continuer"
if errorlevel 2 exit /b 0
powershell -NoProfile -Command "Remove-Item -ErrorAction SilentlyContinue (Join-Path ([Environment]::GetFolderPath('Desktop')) 'VoxShift.lnk'), (Join-Path ([Environment]::GetFolderPath('Programs')) 'VoxShift.lnk')"
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\VoxShift" /f >nul 2>&1
if exist .venv rmdir /s /q .venv
echo Fait. Tu peux supprimer le dossier VoxShift si tu veux tout effacer.
pause
