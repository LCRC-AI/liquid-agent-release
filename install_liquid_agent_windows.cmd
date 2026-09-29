@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install_liquid_agent_cli.ps1" %*
exit /b %ERRORLEVEL%
