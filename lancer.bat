@echo off
cd /d "%~dp0"
py -m pip install -U -q --no-cache-dir yt-dlp pillow edge-tts 2>nul
py maj.py
start "" pyw roue.py
