@echo off
setlocal
cd /d "%~dp0"

REM Use the dedicated desktop environment when it exists.
if exist ".venv-desktop\Scripts\python.exe" (
    set "PYTHON_EXE=.venv-desktop\Scripts\python.exe"
) else (
    set "PYTHON_EXE=py -3.13"
)

REM Retain a user-provided MPV_HOME. This default matches the earlier setup guide.
if not defined MPV_HOME set "MPV_HOME=C:\tools\libmpv"

echo Starting Video Trimmer ^& Compressor desktop preview...
echo MPV_HOME=%MPV_HOME%
%PYTHON_EXE% start_desktop.py
if errorlevel 1 (
    echo.
    echo The desktop application exited with an error.
    pause
)
endlocal
