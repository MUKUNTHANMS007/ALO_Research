@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_alo.ps1"
if errorlevel 1 (
  echo.
  echo ALO failed to start. Review the message above.
  pause
  exit /b 1
)
endlocal
