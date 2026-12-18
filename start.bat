@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv-windows\Scripts\python.exe" goto setup
".venv-windows\Scripts\python.exe" -c "import flask, segno, fpdf" >nul 2>&1
if errorlevel 1 goto setup
goto launch

:setup
call "%~dp0setup.bat"
if errorlevel 1 goto failed

:launch
".venv-windows\Scripts\python.exe" app.py %*
if errorlevel 1 goto failed
exit /b 0

:failed
if "%~1"=="" pause
exit /b 1
