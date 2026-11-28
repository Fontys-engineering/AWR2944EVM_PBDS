@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0radar_cli_windows.ps1" %*
set "RADAR_CLI_EXIT=%ERRORLEVEL%"
if not "%RADAR_CLI_EXIT%"=="0" if "%~1"=="" pause
exit /b %RADAR_CLI_EXIT%
