@echo off
setlocal DisableDelayedExpansion
set "bin=%LOCALAPPDATA%\liquidbiopsy_agent\bin"
if defined LIQUID_AGENT_GLOBAL_BIN set "bin=%LIQUID_AGENT_GLOBAL_BIN%"
if not exist "%bin%\liquid-agent.cmd" (
    echo First run install_liquid_agent_windows.cmd in this folder.
    pause
    exit /b 1
)
"%bin%\liquid-agent.cmd" web %*
