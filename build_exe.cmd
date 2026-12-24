@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv-desktop\Scripts\python.exe" py -3.13 -m venv .venv-desktop || goto :error
.venv-desktop\Scripts\python.exe -m pip install -r desktop_requirements.txt "pyinstaller>=6.11,<7" || goto :error
.venv-desktop\Scripts\python.exe build.py || goto :error
pause
exit /b 0
:error
pause
exit /b 1
