@echo off
rem Compatibility entry point for the original documented start button.
call "%~dp0..\..\runtime\Almond DB Dashboard.cmd" %*
exit /b %errorlevel%
