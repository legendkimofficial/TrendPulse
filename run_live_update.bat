@echo off
rem Trend Pulse live update, run every 15 minutes by the Windows Task Scheduler task "TrendPulseLive".
rem   The task runs it hidden through run_live_update_hidden.vbs (wscript), stopped after 10 minutes.
rem   register: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\register_live_task.ps1
rem   check:    schtasks /Query /TN "TrendPulseLive" /V /FO LIST
rem   run now:  schtasks /Run /TN "TrendPulseLive"
rem   stop:     schtasks /Delete /TN "TrendPulseLive" /F
rem Output is appended to data\gdelt_live\logs\live_update_<UTC date>.log. Overlapping runs are
rem refused by the lock file in gkg_live_update.py (exit code 3).
setlocal
cd /d "%~dp0"
if not exist "data\gdelt_live\logs" mkdir "data\gdelt_live\logs"
for /f %%i in ('powershell -NoProfile -Command "(Get-Date).ToUniversalTime().ToString('yyyyMMdd')"') do set UTCDAY=%%i
set LOG=data\gdelt_live\logs\live_update_%UTCDAY%.log
set PYTHONIOENCODING=utf-8
echo ===== start %DATE% %TIME% >> "%LOG%"
".venv\Scripts\python.exe" -u scripts\gkg_live_update.py >> "%LOG%" 2>&1
set RC=%ERRORLEVEL%
echo ===== end %DATE% %TIME% exit %RC% >> "%LOG%"
endlocal & exit /b %RC%
