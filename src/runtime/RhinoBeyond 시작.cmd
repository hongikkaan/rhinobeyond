@echo off
chcp 65001 >nul
title RhinoBeyond 시작
powershell.exe -NoLogo -NoProfile -STA -File "%~dp0launch.ps1" -ModelPath "%~1"
set "rhinobeyondExit=%errorlevel%"
if not "%rhinobeyondExit%"=="0" pause
exit /b %rhinobeyondExit%
