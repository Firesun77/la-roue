@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
    echo.
    echo  Python n'est pas installe ou pas encore detecte.
    echo  1. Lance d'abord installer.bat
    echo  2. Si c'est deja fait, redemarre le PC puis relance lancer.bat
    echo.
    pause
    exit /b
)
py demarrer.py
if errorlevel 1 pause
