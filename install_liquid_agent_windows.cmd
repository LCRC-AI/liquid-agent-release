@echo off
setlocal DisableDelayedExpansion
if not "%~1"=="" goto manual
if defined LIQUID_AGENT_PYTHON goto manual
if defined LIQUID_AGENT_ENV goto manual
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install_guided.ps1"
set "result=%errorlevel%"
if not "%result%"=="0" pause
exit /b %result%
:manual
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install_liquid_agent_cli.ps1" %*
exit /b %errorlevel%
