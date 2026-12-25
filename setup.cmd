@echo off
rem FD21C Windows setup - double-click launcher for setup.ps1
rem Bypasses PowerShell execution policy so no system change is needed.
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
echo.
pause
