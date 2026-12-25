@echo off
rem FD21C Web Control (8713) - double-click launcher for serve-control.ps1
rem Bypasses PowerShell execution policy so no system change is needed.
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0serve-control.ps1" %*
echo.
pause
