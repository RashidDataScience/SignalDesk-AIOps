@echo off
setlocal
cd /d "%~dp0"
py -3 -c "import sys; sys.exit(sys.version_info[:2] < (3, 11))" >nul 2>&1
if not errorlevel 1 goto pylauncher
python -c "import sys; sys.exit(sys.version_info[:2] < (3, 11))" >nul 2>&1
if not errorlevel 1 goto pythonpath
echo Python 3.11 or newer is required. Enable the Python launcher or add Python to PATH.
pause
exit /b 1
:pylauncher
py -3 app.py %*
goto finished
:pythonpath
python app.py %*
:finished
if not errorlevel 1 exit /b 0
echo The application stopped. Read the message above.
pause
exit /b 1
