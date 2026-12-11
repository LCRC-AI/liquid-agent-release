[CmdletBinding()]
param(
    [string]$Python = 'python',
    [string]$CommandsDir,
    [switch]$DryRun,
    [switch]$Yes,
    [switch]$PurgePrivate,
    [switch]$PurgeModels
)
$ErrorActionPreference = 'Stop'
if ($env:LIQUID_AGENT_PYTHON -and -not $PSBoundParameters.ContainsKey('Python')) { $Python = $env:LIQUID_AGENT_PYTHON }
$Uninstaller = Join-Path $PSScriptRoot 'uninstall.py'
$UninstallArgs = @($Uninstaller)
if ($CommandsDir) { $UninstallArgs += @('--commands-dir', $CommandsDir) }
if ($DryRun) { $UninstallArgs += '--dry-run' }
if ($Yes) { $UninstallArgs += '--yes' }
if ($PurgePrivate) { $UninstallArgs += '--purge-private' }
if ($PurgeModels) { $UninstallArgs += '--purge-models' }
& $Python @UninstallArgs
if ($LASTEXITCODE -ne 0) { throw 'LIQUID-Agent uninstall did not complete. See the error above.' }
