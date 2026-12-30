@echo off
setlocal
set "VBS=%~dp0run-agent-hidden.vbs"
echo Registering NetplotAgent startup task...
schtasks /Create /TN "NetplotAgent" /SC ONSTART /RL HIGHEST /RU SYSTEM /TR "\"%VBS%\"" /F
if errorlevel 1 (
  echo Failed to create task. Try running this as Administrator.
  pause
  exit /b 1
)
echo.
echo Installed. The agent will auto-start at next boot.
echo To start it now, run: schtasks /Run /TN "NetplotAgent"
echo To remove later:        schtasks /Delete /TN "NetplotAgent" /F
pause
