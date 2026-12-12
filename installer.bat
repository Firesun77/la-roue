@echo off
cd /d "%~dp0"
echo ===== Installation de La Roue =====
echo.
echo Installation de Python...
winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
echo.
echo Installation de FFmpeg (pour les videos et la voix)...
winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
echo.
echo ====================================================
echo Termine ! Ferme cette fenetre puis lance lancer.bat
echo (si la roue ne demarre pas, redemarre le PC une fois)
echo ====================================================
pause
