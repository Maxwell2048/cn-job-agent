@echo off
rem CN job agent installer: checks Python and Docker, creates .venv, writes .env,
rem starts the database, downloads the embedding model, then opens the launcher.
rem Safe to run again. Arguments are passed to install.ps1, e.g. install.bat -SkipEmbedder
setlocal
cd /d "%~dp0"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
exit /b %errorlevel%
