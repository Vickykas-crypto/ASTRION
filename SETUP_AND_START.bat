@echo off
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0SETUP_AND_START.ps1"
if errorlevel 1 (
  echo.
  echo ASTRION could not start. Read the error above.
  pause
)
