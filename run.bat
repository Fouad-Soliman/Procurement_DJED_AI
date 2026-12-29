@echo off
rem Installs what the interface needs into .venv, then opens it in the browser.
setlocal
cd /d "%~dp0"
set "VENV_PY=.venv\Scripts\python.exe"
set "CHECK=import sys; sys.exit(sys.version_info < (3, 11))"

rem Reuse the environment from an earlier run if it still works.
if not exist "%VENV_PY%" goto find_python
"%VENV_PY%" -c "%CHECK%" >nul 2>&1
if not errorlevel 1 goto install

:find_python
set "PY=py -3"
%PY% -c "%CHECK%" >nul 2>&1
if not errorlevel 1 goto create
set "PY=python"
%PY% -c "%CHECK%" >nul 2>&1
if not errorlevel 1 goto create
echo Python 3.11 or later was not found.
echo Install it from https://www.python.org/downloads/ and run this file again.
goto failed

:create
echo Setting up Python in the .venv folder...
%PY% -m venv --clear .venv
if errorlevel 1 goto setup_failed

:install
rem Skip the install when these requirements are already in place.
fc /b requirements.txt .venv\installed.txt >nul 2>&1
if not errorlevel 1 goto start
echo Installing requirements. The first run can take a few minutes...
"%VENV_PY%" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto install_failed
copy /y requirements.txt .venv\installed.txt >nul

:start
echo Starting the interface. Press Ctrl+C in this window to stop it.
"%VENV_PY%" -m streamlit run app.py --server.showEmailPrompt false
if errorlevel 1 goto failed
exit /b 0

:setup_failed
echo Could not create the .venv folder.
goto failed

:install_failed
echo Could not install the requirements. Check your internet connection and run this file again.

:failed
pause
exit /b 1
