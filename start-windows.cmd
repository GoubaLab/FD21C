@echo off
setlocal
cd /d "%~dp0"
python -c "import sys;sys.exit(sys.version_info < (3,10))" >nul 2>&1
if not errorlevel 1 (
  python -B start.py
  goto end
)
py -3 -c "import sys;sys.exit(sys.version_info < (3,10))" >nul 2>&1
if not errorlevel 1 (
  py -3 -B start.py
  goto end
)
echo Please install Python 3.11 x64 with Add Python to PATH, then try again.
:end
pause
