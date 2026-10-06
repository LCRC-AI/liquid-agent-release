param([string]$Prefix = (Join-Path $env:LOCALAPPDATA 'LIQUID-Agent'), [switch]$NoPath)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path (Split-Path -Parent $PSCommandPath) 'installer-common.ps1')
$Prefix = Safe-Prefix $Prefix
$Managed = Join-Path $Prefix 'share/liquid-agent'
$Shim = Join-Path $Prefix 'bin/liquid-agent.cmd'
$OwnerFile = Join-Path $Managed '.liquid-agent-owner.json'
Assert-NoReparse $Managed
Assert-NoReparse $Shim
Assert-NoReparse $OwnerFile
if (-not (Test-Path -LiteralPath $OwnerFile -PathType Leaf)) { throw 'No owned installation exists at this prefix.' }
$Owner = Get-Content -LiteralPath $OwnerFile -Raw | ConvertFrom-Json
# Exact root allowlist, per-version nonce/manifest ownership, complete file and
# directory hashes, and unchanged shim/launcher all pass before anything moves.
Assert-Managed $Managed $Owner $Prefix -RequireReady
Assert-Shim $Shim $Owner
$Retired = Join-Path $Prefix ('uninstalled/' + [DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss') + '-' + [Guid]::NewGuid().ToString('N'))
$null = Safe-Prefix $Retired
if (Test-Path -LiteralPath $Retired) { throw 'Recovery directory already exists; no files were moved.' }
[IO.Directory]::CreateDirectory($Retired) | Out-Null
try {
    [IO.Directory]::Move($Managed, (Join-Path $Retired 'liquid-agent'))
    [IO.File]::Move($Shim, (Join-Path $Retired 'liquid-agent.cmd'))
} catch {
    # If retiring the second exact target fails, restore the first target.
    if (-not (Test-Path -LiteralPath $Managed) -and (Test-Path -LiteralPath (Join-Path $Retired 'liquid-agent'))) {
        [IO.Directory]::Move((Join-Path $Retired 'liquid-agent'), $Managed)
    }
    throw
}
if (-not $NoPath -and $Owner.path_added) {
    $Bin = Join-Path $Prefix 'bin'
    $UserPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    $Entries = @($UserPath -split ';' | Where-Object { $_ -and $_.TrimEnd('\') -ine $Bin.TrimEnd('\') })
    [Environment]::SetEnvironmentVariable('Path', ($Entries -join ';'), 'User')
}
Write-Host "LIQUID-Agent program was retired to $Retired and can be recovered. Private data and credentials were preserved."
