# User-scoped installer for the compiled Web + CLI kit. No administrator needed.
param(
    [string]$Prefix = (Join-Path $env:LOCALAPPDATA 'LIQUID-Agent'),
    [string]$DataDirectory,
    [switch]$Rollback,
    [switch]$NoPath
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path (Split-Path -Parent $PSCommandPath) 'installer-common.ps1')
$Prefix = Safe-Prefix $Prefix
$Kit = Split-Path -Parent $PSCommandPath
if ($Prefix -ieq $Kit -or $Prefix.StartsWith(($Kit + '\'), [StringComparison]::OrdinalIgnoreCase)) { throw 'Choose an installation prefix outside the downloaded kit.' }
$Managed = Join-Path $Prefix 'share\liquid-agent'
$Bin = Join-Path $Prefix 'bin'
$null = Safe-Prefix $Managed
$null = Safe-Prefix $Bin
$OwnerFile = Join-Path $Managed '.liquid-agent-owner.json'
$Shim = Join-Path $Bin 'liquid-agent.cmd'
$Owner = $null
if (Test-Path -LiteralPath $Managed) {
    if (-not (Test-Path -LiteralPath $OwnerFile -PathType Leaf)) { throw 'An existing managed directory is not owned by this installer.' }
    $Owner = Get-Content -LiteralPath $OwnerFile -Raw | ConvertFrom-Json
    Assert-Managed $Managed $Owner $Prefix
}
if (Test-Path -LiteralPath $Shim) {
    if ($null -eq $Owner) { throw 'An unrelated liquid-agent command exists. It was preserved.' }
    Assert-Shim $Shim $Owner
}
$Current = Join-Path $Managed 'current-version.txt'
$Previous = Join-Path $Managed 'previous-version.txt'
$null = Safe-Prefix $Current
$null = Safe-Prefix $Previous
if ($Rollback) {
    if ($null -eq $Owner -or -not (Test-Path -LiteralPath $Previous -PathType Leaf)) { throw 'No owned previous version is available.' }
    Assert-Managed $Managed $Owner $Prefix -RequireReady
    $Restore = (Get-Content -LiteralPath $Previous -Raw).Trim()
    Assert-OwnedVersion (Join-Path $Managed ('versions/' + $Restore)) $Restore $Owner | Out-Null
    $Old = (Get-Content -LiteralPath $Current -Raw).Trim()
    Write-Atomic $Current ($Restore + "`n")
    Write-Atomic $Previous ($Old + "`n")
    Write-Host 'LIQUID-Agent rolled back. Private data was preserved.'
    exit 0
}
$Manifest = Read-Manifest (Join-Path $Kit 'payload-manifest.json')
if ($null -ne $Owner -and $Manifest.platform -ne $Owner.platform) { throw 'The new payload platform does not match this installation.' }
Verify-Payload (Join-Path $Kit 'runtime') $Manifest
if ($null -eq $Owner) {
    [IO.Directory]::CreateDirectory($Managed) | Out-Null
    $Owner = [ordered]@{owner='ai.lcrc.liquid-agent.native'; nonce=[Guid]::NewGuid().ToString('N'); prefix=$Prefix; platform=$Manifest.platform; schema_version=1; shim_sha256=''; launcher_sha256=''; path_added=$false}
    Write-Atomic $OwnerFile (($Owner | ConvertTo-Json) + "`n")
}
[IO.Directory]::CreateDirectory($Bin) | Out-Null
$Versions = Join-Path $Managed 'versions'
$null = Safe-Prefix $Versions
[IO.Directory]::CreateDirectory($Versions) | Out-Null
$Stage = Join-Path $Managed ('staging-' + [Guid]::NewGuid().ToString('N'))
$Final = Join-Path $Versions ([string]$Manifest.build_id)
$null = Safe-Prefix $Final
[IO.Directory]::CreateDirectory($Stage) | Out-Null
try {
    Copy-Item -LiteralPath (Join-Path $Kit 'runtime') -Destination (Join-Path $Stage 'runtime') -Recurse
    Copy-Item -LiteralPath (Join-Path $Kit 'payload-manifest.json') -Destination (Join-Path $Stage 'payload-manifest.json')
    $Receipt = @{package_id='ai.lcrc.liquid-agent.native'; installation_nonce=$Owner.nonce; build_id=$Manifest.build_id; platform=$Manifest.platform; manifest_sha256=(Get-FileHash -LiteralPath (Join-Path $Stage 'payload-manifest.json') -Algorithm SHA256).Hash.ToLowerInvariant()}
    Write-Atomic (Join-Path $Stage '.liquid-agent-version-owner.json') (($Receipt | ConvertTo-Json) + "`n")
    Verify-Payload (Join-Path $Stage 'runtime') $Manifest
    $env:LIQUID_AGENT_RESOURCE_ROOT = Join-Path $Stage 'runtime'
    $env:LIQUID_AGENT_PACKAGED = '1'
    & (Join-Path $Stage 'runtime\native\liquid-agent.exe') --self-check
    if ($LASTEXITCODE -ne 0) { throw 'The staged executable failed its installation self-check. Existing application was preserved.' }
    if (Test-Path -LiteralPath $Final) {
        Assert-OwnedVersion $Final $Manifest.build_id $Owner | Out-Null
        Remove-Item -LiteralPath $Stage -Recurse -Force
    } else { [IO.Directory]::Move($Stage, $Final) }
    Copy-Item -LiteralPath (Join-Path $Kit 'launch.ps1') -Destination (Join-Path $Managed 'launch.ps1') -Force
    $Owner.launcher_sha256 = (Get-FileHash -LiteralPath (Join-Path $Managed 'launch.ps1') -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($DataDirectory) {
        $DataDirectory = Safe-Prefix $DataDirectory
        if ($DataDirectory -ieq $Managed -or $DataDirectory.StartsWith(($Managed + '\'), [StringComparison]::OrdinalIgnoreCase)) { throw 'Private data must be outside the managed application directory.' }
        Write-Atomic (Join-Path $Managed 'data-directory.txt') ($DataDirectory + "`n")
    }
    $NewShim = "@echo off`r`nchcp 65001 >nul`r`nREM LIQUID-AGENT-SHIM $($Owner.nonce)`r`npowershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$Managed\launch.ps1`" %*`r`n"
    Write-Atomic $Shim $NewShim
    $Owner.shim_sha256 = (Get-FileHash -LiteralPath $Shim -Algorithm SHA256).Hash.ToLowerInvariant()
    if (Test-Path -LiteralPath $Current) { Write-Atomic $Previous ((Get-Content -LiteralPath $Current -Raw).Trim() + "`n") }
    Write-Atomic $Current ([string]$Manifest.build_id + "`n")
    if (-not $NoPath) {
        $UserPath = [Environment]::GetEnvironmentVariable('Path', 'User')
        $Entries = @($UserPath -split ';' | Where-Object { $_ })
        if (-not ($Entries | Where-Object { $_.TrimEnd('\') -ieq $Bin.TrimEnd('\') })) {
            [Environment]::SetEnvironmentVariable('Path', (($Entries + $Bin) -join ';'), 'User')
            $Owner.path_added = $true
        }
    }
    Write-Atomic $OwnerFile (($Owner | ConvertTo-Json) + "`n")
} finally {
    # Only the unique, newly-created staging directory is disposable.
    if (Test-Path -LiteralPath $Stage) { Remove-Item -LiteralPath $Stage -Recurse -Force }
}
Write-Host "Installed full Web + CLI in $Prefix. Open a new terminal and run liquid-agent."
Write-Host 'Private data was preserved. Run liquid-agent cli for the terminal workbench.'
