@echo off
chcp 65001 >nul
rem Compatibility entry point for the original documented start button.
call "%~dp0..\..\runtime\RhinoBeyond 정리.cmd" %*
exit /b %errorlevel%
