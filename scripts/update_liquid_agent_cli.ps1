[CmdletBinding()]
param(
    [switch]$Check,
    [switch]$Rollback,
    [string]$Python = 'python'
)
$ErrorActionPreference = 'Stop'
$CommandsDir = if ($env:LIQUID_AGENT_GLOBAL_BIN) {
    $env:LIQUID_AGENT_GLOBAL_BIN
} else {
    Join-Path $env:LOCALAPPDATA 'liquidbiopsy_agent\bin'
}
$Receipt = Join-Path $CommandsDir '.liquid-agent-install.json'
if (Test-Path -LiteralPath $Receipt -PathType Leaf) {
    $Installation = Get-Content -LiteralPath $Receipt -Raw -Encoding UTF8 | ConvertFrom-Json
    $Python = [string]$Installation.python
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
        throw 'The Python environment recorded by this installation is unavailable.'
    }
    $env:LIQUID_AGENT_COMMAND_DIR = $CommandsDir
    $env:LIQUID_AGENT_UPDATE_BOOTSTRAP = '1'
} elseif ($env:LIQUID_AGENT_PYTHON -and -not $PSBoundParameters.ContainsKey('Python')) {
    $Python = $env:LIQUID_AGENT_PYTHON
}
$Updater = Join-Path $PSScriptRoot 'update.py'
$Arguments = @($Updater)
if ($Check) { $Arguments += '--check' }
if ($Rollback) { $Arguments += '--rollback' }
& $Python @Arguments
exit $LASTEXITCODE
