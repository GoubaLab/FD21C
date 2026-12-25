@echo off
rem FD21C web flasher / self-check (8712) - double-click launcher for serve-web.ps1
rem Bypasses PowerShell execution policy so no system change is needed.
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0serve-web.ps1" %*
echo.
pause
