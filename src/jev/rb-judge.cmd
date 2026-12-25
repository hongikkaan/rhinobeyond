@echo off
setlocal
set "PY=%~dp0..\..\data\development\.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Jev environment missing. See src\jev\README.md 1>&2
  exit /b 2
)
"%PY%" -E -s -B -X utf8 "%~dp0rb_judge.py" %*
exit /b %errorlevel%
