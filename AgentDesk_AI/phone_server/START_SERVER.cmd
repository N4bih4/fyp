@echo off
setlocal
title NeuroDesk server (band na karein)
set "S=%~dp0_local_server"
set "PY=%S%\.venv\Scripts\python.exe"
set "PIP_CACHE_DIR=%S%\pip-cache"
set "PYTHONUTF8=1"
if exist "%S%\installed.ok" goto run
echo Pehli dafa setup: packages download ho rahe hain, intezar karein...
if exist "%PY%" goto packages
set "BASE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist "%BASE%" (
  "%BASE%" -m venv "%S%\.venv"
) else (
  py -3.12 -m venv "%S%\.venv"
)
if errorlevel 1 goto failed
:packages
"%PY%" -m pip install --disable-pip-version-check --no-index --find-links "%S%\wheels" -r "%~dp0neurodesk-backend\requirements.txt"
if not errorlevel 1 goto ready
"%PY%" -m pip install --disable-pip-version-check --retries 10 --timeout 60 -r "%~dp0neurodesk-backend\requirements.txt"
if errorlevel 1 goto failed
:ready
echo ok> "%S%\installed.ok"
:run
"%PY%" "%S%\start_server.py"
:failed
echo.
echo Server ruk gaya. Is window ka screenshot bhejein.
pause
