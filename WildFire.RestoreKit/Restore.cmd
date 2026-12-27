@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0Restore.ps1" %*
set "status=%errorlevel%"
if "%~1"=="" pause
exit /b %status%
