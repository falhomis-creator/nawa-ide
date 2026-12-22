@echo off
rem Claude Hub launcher: starts the server hidden inside WSL if it is not running, then opens the dashboard.
setlocal
set "HUB_URL=http://localhost:4321"
set "WSL_DISTRO=Ubuntu"

curl.exe -fs -o NUL --max-time 2 %HUB_URL%/api/health
if not errorlevel 1 goto open

echo Starting Claude Hub inside WSL (%WSL_DISTRO%) ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -WindowStyle Hidden -FilePath wsl.exe -ArgumentList '-d','%WSL_DISTRO%','--','bash','-lc','~/claude-hub/start.sh'"

for /l %%i in (1,1,90) do (
  curl.exe -fs -o NUL --max-time 1 %HUB_URL%/api/health && goto open
  timeout /t 1 /nobreak >nul
)
echo.
echo Claude Hub did not answer on %HUB_URL% within 90 seconds.
echo Check the log inside WSL:  ~/claude-hub/data/hub.log
pause
exit /b 1

:open
start "" "%HUB_URL%"
exit /b 0
