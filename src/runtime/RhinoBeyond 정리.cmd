@echo off
chcp 65001 >nul
title RhinoBeyond 정리
"%~dp0..\engine\.venv\Scripts\python.exe" -B -X utf8 "%~dp0purge.py"
set "rhinobeyondExit=%errorlevel%"
pause
exit /b %rhinobeyondExit%
