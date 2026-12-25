@echo off
chcp 65001 >nul
title Almond 시작
powershell.exe -NoLogo -NoProfile -STA -File "%~dp0launch.ps1" -ModelPath "%~1"
set "almondExit=%errorlevel%"
if not "%almondExit%"=="0" pause
exit /b %almondExit%
