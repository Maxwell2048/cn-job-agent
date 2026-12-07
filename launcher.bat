@echo off
rem Open the CN job agent launcher window without a console flash.
rem Arguments are passed through to launcher.ps1, e.g. launcher.bat -Check
setlocal
cd /d "%~dp0"
start "" "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -STA -WindowStyle Hidden -File "%~dp0launcher.ps1" %*
