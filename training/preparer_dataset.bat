@echo off
chcp 65001 >nul
cd /d "%~dp0.."
set /p SRC=Glisse ici le dossier qui contient tes audios puis appuie sur Entrée :
set /p NAME=Nom de la voix (sans espace, ex: MaVoix) :
.venv\Scripts\python.exe training\prepare_dataset.py %SRC% %NAME%
pause
