@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Installation de VoxShift
echo ============================================
echo   VoxShift - installation
echo ============================================

py -3.12 --version >nul 2>&1
if errorlevel 1 (
    echo Python 3.12 introuvable : installation automatique avec winget...
    winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
    rem le PATH de cette fenetre date d'avant l'installation de Python
    set "PATH=%LOCALAPPDATA%\Programs\Python\Launcher;%PATH%"
    py -3.12 --version >nul 2>&1
    if errorlevel 1 (
        echo.
        echo [!] Python 3.12 n'a pas pu etre installe automatiquement.
        echo     Installe-le depuis python.org puis relance ce fichier.
        pause
        exit /b 1
    )
)

if not exist .venv (
    echo Creation de l'environnement Python...
    py -3.12 -m venv .venv || goto :err
)

set PY=.venv\Scripts\python.exe
%PY% -m pip install --upgrade pip || goto :err
if defined VOXSHIFT_SETUP set PIP_PROGRESS_BAR=raw

echo.
echo [1/4] PyTorch CUDA 12.8 (compatible RTX 50xx, environ 3 Go)...
%PY% -m pip install torch==2.7.1 torchaudio==2.7.1 --index-url https://download.pytorch.org/whl/cu128 || goto :err

echo.
echo [2/4] Autres dependances...
%PY% -m pip install -r requirements.txt || goto :err

echo.
echo [3/4] Modeles de base...
%PY% download_assets.py || goto :err

echo.
echo [4/4] Raccourcis Bureau et menu Demarrer...
if not defined VOXSHIFT_NO_SHORTCUTS powershell -NoProfile -ExecutionPolicy Bypass -File "tools\setup\make_shortcuts.ps1"

echo.
echo Verification du micro virtuel VB-Cable...
powershell -NoProfile -ExecutionPolicy Bypass -File "tools\setup\install_vbcable.ps1"

%PY% -c "import torch; print('GPU :', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'AUCUN (le CPU sera trop lent)')"

echo.
echo ============================================
echo   Termine ! Lance VoxShift depuis l'icone du Bureau.
echo   Si VB-Cable vient d'etre installe, redemarre le PC avant.
echo ============================================
pause
exit /b 0

:err
echo.
echo [!] Erreur pendant l'installation. Copie le message au-dessus dans une issue sur GitHub.
pause
exit /b 1
