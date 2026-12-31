@echo off
setlocal
cd /d "%~dp0"
set "NO_PAUSE="
if /i "%~1"=="nopause" set "NO_PAUSE=1"
for /f "usebackq tokens=1,* delims==" %%a in ("config.txt") do (
  if /i "%%a"=="SERVER" set "SERVER=%%b"
  if /i "%%a"=="TOKEN" set "TOKEN=%%b"
  if /i "%%a"=="LOGFILE" set "LOGFILE=%%b"
)
if "%LOGFILE%"=="" set "LOGFILE=loss-log.csv"
if "%TOKEN%"=="" goto badtoken
if "%TOKEN%"=="PASTE_YOUR_AGENT_TOKEN_HERE" goto badtoken
echo Starting netplot agent against %SERVER% ...
python.exe -m netplot agent --server %SERVER% --token %TOKEN% --loss-log "%LOGFILE%"
echo.
echo Agent stopped.
if not defined NO_PAUSE pause
exit /b 0

:badtoken
echo [error] Set your agent TOKEN in config.txt first.
if not defined NO_PAUSE pause
exit /b 1