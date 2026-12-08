@echo off
set "PY=%USERPROFILE%\.bekci\venv\Scripts\pythonw.exe"
if not exist "%PY%" (
  echo Bekci ortami bulunamadi: %PY%
  pause
  exit /b 1
)
start "" "%PY%" "%~dp0bekci.py"
