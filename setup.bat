@echo off
setlocal
cd /d "%~dp0"

rem Select a 64-bit Python 3.14 interpreter for the bundled Windows wheels.
set "OGOL_PYTHON_TEST=import sys, sysconfig; sys.exit(sys.version_info[:2] != (3, 14) or sysconfig.get_platform() != 'win-amd64')"
set "OGOL_PYTHON=%LocalAppData%\Programs\Python\Python314\python.exe"
if exist "%OGOL_PYTHON%" (
    "%OGOL_PYTHON%" -c "%OGOL_PYTHON_TEST%" >nul 2>&1
    if not errorlevel 1 goto local_python
)
where py >nul 2>&1
if not errorlevel 1 (
    py -3.14 -c "%OGOL_PYTHON_TEST%" >nul 2>&1
    if not errorlevel 1 goto launcher_python
)
where python >nul 2>&1
if not errorlevel 1 (
    python -c "%OGOL_PYTHON_TEST%" >nul 2>&1
    if not errorlevel 1 goto path_python
)

echo Install 64-bit Python 3.14 from windows\python-3.14.4-amd64.exe, then run start.bat again.
exit /b 1

:local_python
"%OGOL_PYTHON%" -m venv .venv-windows
if errorlevel 1 exit /b 1
goto install

:launcher_python
py -3.14 -m venv .venv-windows
if errorlevel 1 exit /b 1
goto install

:path_python
python -m venv .venv-windows
if errorlevel 1 exit /b 1

:install
".venv-windows\Scripts\python.exe" -m pip --disable-pip-version-check install --no-index --find-links "windows\wheels" -r requirements.txt
if errorlevel 1 exit /b 1
".venv-windows\Scripts\python.exe" -m pip --disable-pip-version-check check
exit /b %errorlevel%
