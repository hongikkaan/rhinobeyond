@echo off
chcp 65001 >nul
rem Compatibility entry point for the original documented start button.
call "%~dp0..\..\runtime\Almond 시작.cmd" %*
exit /b %errorlevel%
