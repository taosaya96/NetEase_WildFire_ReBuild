@echo off
setlocal
powershell.exe -NoProfile -NoLogo -ExecutionPolicy Bypass -File "%~dp0Import-Kit.ps1" %*
exit /b %errorlevel%
