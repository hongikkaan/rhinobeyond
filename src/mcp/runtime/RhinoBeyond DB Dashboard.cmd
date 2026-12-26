@echo off
rem Compatibility entry point for the original documented start button.
call "%~dp0..\..\runtime\RhinoBeyond DB Dashboard.cmd" %*
exit /b %errorlevel%
