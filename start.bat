@echo off
rem Start the CN job agent without the launcher window: Docker, database, schema upgrade,
rem web server in the background, then the browser. Use launcher.bat to stop it.
rem If it is already running, this only opens the browser.
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\cn-agent.exe" (
    echo Not installed yet. Run install.bat first.
    pause
    exit /b 1
)
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0launcher.ps1" -AutoStart -Open
if errorlevel 1 (
    echo.
    echo Start failed. See state\launcher.log, or run launcher.bat and use the self check.
    pause
    exit /b 1
)
exit /b 0
