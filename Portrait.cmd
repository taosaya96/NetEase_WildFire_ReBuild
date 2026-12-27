@echo off
setlocal
python -X utf8 -B "%~dp0tools\portrait.py" %*
if errorlevel 1 exit /b 1
