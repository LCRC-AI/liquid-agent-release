# Python and Node are prerequisites; all packages use this selected interpreter.
[CmdletBinding()]
param(
    [Parameter(Position=0)][ValidateSet('local')][string]$Mode,
    [Parameter(Position=1)][string]$ModelPath,
    [string]$UserDataDir,
    [switch]$WithLocalModels,
    [string]$ModelsDir,
    [string]$ModelsList,
    [string]$Model,
    [switch]$Yes,
    [switch]$DryRun,
    [string]$Python = 'python',
    [switch]$SkipDependencies
)
$ErrorActionPreference = 'Stop'
if (-not $UserDataDir) {
    if ([Console]::IsInputRedirected) { throw 'Specify -UserDataDir with an absolute directory outside the installation.' }
    $UserDataDir = Read-Host 'Choose an absolute user data directory for credentials, memory, tasks, skills and models'
    if (-not $UserDataDir) { throw 'A user data directory is required.' }
}
$Installer = Join-Path $PSScriptRoot 'install.py'
$InstallArgs = @($Installer, '--user-data-dir', $UserDataDir)
if ($Mode) { $InstallArgs += $Mode }
if ($ModelPath) { $InstallArgs += $ModelPath }
if ($WithLocalModels) { $InstallArgs += '--with-local-models' }
if ($ModelsDir) { $InstallArgs += @('--models-dir', $ModelsDir) }
if ($ModelsList) { $InstallArgs += @('--models-list', $ModelsList) }
if ($Model) { $InstallArgs += @('--model', $Model) }
if ($Yes) { $InstallArgs += '--yes' }
if ($DryRun) { $InstallArgs += '--dry-run' }
if ($SkipDependencies) { $InstallArgs += '--skip-dependencies' }
if ($env:LIQUID_AGENT_ENV) {
    $Conda = if ($env:CONDA_EXE) { $env:CONDA_EXE } else { (Get-Command conda -ErrorAction Stop).Source }
    & $Conda run --no-capture-output -n $env:LIQUID_AGENT_ENV python @InstallArgs
} else {
    if ($env:LIQUID_AGENT_PYTHON -and -not $PSBoundParameters.ContainsKey('Python')) { $Python = $env:LIQUID_AGENT_PYTHON }
    & $Python @InstallArgs
}
if ($LASTEXITCODE -ne 0) { throw 'LIQUID-Agent installation failed. See the error above.' }
