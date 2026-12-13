@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Starting Quark confirm service (local 127.0.0.1:8787)...
python app.py
pause
