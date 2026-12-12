@echo off
cd /d "%~dp0"
echo ===== Installation de La Roue =====
echo.
where winget >nul 2>nul
if errorlevel 1 (
    echo winget est introuvable sur ce PC.
    echo Installe "App Installer" depuis le Microsoft Store, puis relance installer.bat.
    echo Ou installe a la main : Python 3.12 sur python.org ^(coche "Add python.exe to PATH"^)
    echo et FFmpeg ^(winget install Gyan.FFmpeg^).
    pause
    exit /b
)
echo Installation de Python...
winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
echo.
echo Installation de FFmpeg (pour les videos et la voix)...
winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
echo.
echo ====================================================
echo  Termine ! Ferme cette fenetre puis lance lancer.bat
echo  (si ca ne marche pas, redemarre le PC une fois)
echo ====================================================
pause
