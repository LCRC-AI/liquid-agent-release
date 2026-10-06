# Public launcher only; the scientific application is the compiled executable.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$Managed = Split-Path -Parent $PSCommandPath
$OwnerFile = Join-Path $Managed '.liquid-agent-owner.json'
if (-not (Test-Path -LiteralPath $OwnerFile -PathType Leaf)) { throw 'LIQUID-Agent installation identity is missing.' }
$Owner = Get-Content -LiteralPath $OwnerFile -Raw | ConvertFrom-Json
if ($Owner.owner -ne 'ai.lcrc.liquid-agent.native' -or $Owner.nonce -notmatch '^[a-f0-9]{32}$') { throw 'LIQUID-Agent installation identity is invalid.' }
$Version = (Get-Content -LiteralPath (Join-Path $Managed 'current-version.txt') -Raw).Trim()
if ($Version -notmatch '^[A-Za-z0-9][A-Za-z0-9._+-]*$') { throw 'LIQUID-Agent current version is invalid.' }
$Runtime = Join-Path $Managed ('versions\' + $Version + '\runtime')
$Executable = Join-Path $Runtime 'native\liquid-agent.exe'
if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) { throw 'The compiled LIQUID-Agent executable is missing.' }
$env:LIQUID_AGENT_RESOURCE_ROOT = $Runtime
$env:LIQUID_AGENT_PACKAGED_ROOT = $Runtime
$env:LIQUID_AGENT_PACKAGED = '1'
$env:MPLBACKEND = 'Agg'
$Codex = Join-Path $Runtime 'tools\codex-vendor\bin\codex.exe'
if (Test-Path -LiteralPath $Codex -PathType Leaf) { $env:LIQUID_AGENT_CODEX_BIN = $Codex }
$DataRecord = Join-Path $Managed 'data-directory.txt'
if (Test-Path -LiteralPath $DataRecord -PathType Leaf) {
    $env:LIQUID_AGENT_USER_DATA_DIR = (Get-Content -LiteralPath $DataRecord -Raw).Trim()
}
& $Executable @args
exit $LASTEXITCODE
