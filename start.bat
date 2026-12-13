@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY=C:\Users\zhangzhe\AppData\Local\Programs\Python\Python313\python.exe
echo 正在启动 夸克登录态发放 服务（本机 127.0.0.1:8787）...
"%PY%" app.py
pause
