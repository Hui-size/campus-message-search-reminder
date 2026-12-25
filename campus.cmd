@echo off
setlocal
if "%~1"=="" (
  powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0campus.ps1" start -OpenBrowser
) else (
  powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0campus.ps1" %*
)
if errorlevel 1 (
  echo Deployment failed. See docs\deployment-mysql.md
  pause
  exit /b 1
)
