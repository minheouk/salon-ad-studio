@echo off
rem NailShot AI server - OpenAI API version (no GPU, no training needed)
rem Usage: start_server.bat            (real OpenAI generation, needs .env with OPENAI_API_KEY at the repo root)
rem        start_server.bat --fake     (screen check only, free)
rem The server listens on this PC only (127.0.0.1). Use SSH port forwarding to reach it from elsewhere.
rem Photos are read from data\nailshot\ at the repo root (or /opt/shared/data/nailshot on the team VM).
cd /d "%~dp0..\..\.."
set PYTHONPATH=
set PYTHONHOME=
set "PY=%CD%\.venv\Scripts\python.exe"

if not exist "%PY%" (
  echo First run: creating a Python environment in .venv at the repo root ...
  py -3 -m venv "%CD%\.venv" 2>nul || python -m venv "%CD%\.venv"
  if not exist "%PY%" (
    echo [ERROR] Python 3 was not found. Install it from https://www.python.org/downloads/ and try again.
    pause
    exit /b 1
  )
  "%PY%" -m pip install --upgrade pip
  "%PY%" -m pip install -r "%CD%\requirements.txt"
  if errorlevel 1 (
    echo [ERROR] Package install failed. Check the internet connection and run this file again.
    rmdir /s /q "%CD%\.venv"
    pause
    exit /b 1
  )
)

if not exist "%CD%\.env" if "%OPENAI_API_KEY%"=="" (
  echo %* | find /i "--fake" >nul || (
    echo [ERROR] No API key. Copy .env.example to .env at the repo root and put your OPENAI_API_KEY in it.
    echo         Or run:  start_server.bat --fake   to check the screen without the API.
    pause
    exit /b 1
  )
)

echo Starting NailShot AI server (OpenAI) ...
echo The server opens its page automatically. Close this window to stop it.
"%PY%" "%~dp0nail_server.py" --open %*
pause
