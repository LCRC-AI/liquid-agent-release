# Public installer ownership checks. No credentials or scientific data are read.
$Utf8 = New-Object System.Text.UTF8Encoding($false)
function Safe-Prefix([string]$Value) {
    if (-not [IO.Path]::IsPathRooted($Value)) { throw 'Installation/data paths must be absolute.' }
    $Full = [IO.Path]::GetFullPath($Value).TrimEnd([char[]]@('\', '/'))
    if ($Full -match '[%"<>|\r\n]' -or $Full -eq [IO.Path]::GetPathRoot($Full).TrimEnd([char[]]@('\', '/')) -or $Full -eq $env:USERPROFILE.TrimEnd([char[]]@('\', '/'))) { throw 'Choose a dedicated installation prefix.' }
    Assert-NoReparse $Full
    return $Full
}
function Assert-NoReparse([string]$Path) {
    $Walk = [IO.Path]::GetFullPath($Path)
    while ($Walk) {
        if (Test-Path -LiteralPath $Walk) {
            if ((Get-Item -LiteralPath $Walk -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Application paths must not contain junctions or symbolic links.' }
        }
        $Parent = Split-Path -Parent $Walk
        if (-not $Parent -or $Parent -eq $Walk) { break }
        $Walk = $Parent
    }
}
function Assert-TreeNoReparse([string]$Directory) {
    Assert-NoReparse $Directory
    foreach ($Item in Get-ChildItem -LiteralPath $Directory -Force) {
        if ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Application runtime contains a junction or symbolic link.' }
        if ($Item.PSIsContainer) { Assert-TreeNoReparse $Item.FullName }
    }
}
function Write-Atomic([string]$Path, [string]$Value) {
    Assert-NoReparse $Path
    $Temporary = $Path + '.new-' + [Guid]::NewGuid().ToString('N')
    [IO.File]::WriteAllText($Temporary, $Value, $Utf8)
    # NullString preserves the .NET null backup argument; ordinary $null is
    # coerced to empty text by PowerShell's string argument binder.
    if (Test-Path -LiteralPath $Path) { [IO.File]::Replace($Temporary, $Path, [NullString]::Value) }
    else { [IO.File]::Move($Temporary, $Path) }
}
function Read-Manifest([string]$Path) {
    Assert-NoReparse $Path
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw 'Application payload manifest is missing.' }
    $Manifest = Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json
    if ($Manifest.schema_version -ne 1 -or $Manifest.package_id -ne 'ai.lcrc.liquid-agent.native' -or $Manifest.platform -notin @('windows-x64', 'windows-arm64') -or $Manifest.version -notmatch '^[A-Za-z0-9][A-Za-z0-9._+-]*$' -or $Manifest.build_id -notmatch '^v[A-Za-z0-9][A-Za-z0-9._+-]*-[0-9a-f]{16}$' -or -not $Manifest.build_id.StartsWith(('v' + $Manifest.version + '-'), [StringComparison]::Ordinal)) { throw 'Application manifest identity or platform is invalid.' }
    return $Manifest
}
function Verify-Payload([string]$Runtime, $Manifest) {
    Assert-TreeNoReparse $Runtime
    $Root = [IO.Path]::GetFullPath($Runtime).TrimEnd([char[]]@('\', '/')) + [IO.Path]::DirectorySeparatorChar
    $Actual = @(Get-ChildItem -LiteralPath $Runtime -Recurse -File -Force)
    if ($Actual.Count -ne @($Manifest.files).Count) { throw 'Payload contains missing or unexpected files/user data; all files were preserved.' }
    $Seen = @{}
    foreach ($Entry in $Manifest.files) {
        $File = [IO.Path]::GetFullPath((Join-Path $Runtime ([string]$Entry.path)))
        if (-not $File.StartsWith($Root, [StringComparison]::OrdinalIgnoreCase)) { throw 'Payload manifest contains a path outside the runtime.' }
        if ($Seen.ContainsKey($File)) { throw 'Payload manifest contains duplicate paths.' }
        $Seen[$File] = $true
        if (-not (Test-Path -LiteralPath $File -PathType Leaf)) { throw "Payload file missing: $($Entry.path)" }
        if ($Entry.sha256 -notmatch '^[0-9a-f]{64}$' -or (Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Entry.sha256) { throw "Payload checksum did not match: $($Entry.path)" }
    }
    # Empty/unrecorded directories may also be private user data. They are not
    # silently adopted merely because their file count happens to be zero.
    $ActualDirectories = @(Get-ChildItem -LiteralPath $Runtime -Recurse -Directory -Force)
    if ($ActualDirectories.Count -ne @($Manifest.directories).Count) { throw 'Runtime contains unexpected directories/user data; all directories were preserved.' }
    $SeenDirectories = @{}
    foreach ($Relative in $Manifest.directories) {
        $Directory = [IO.Path]::GetFullPath((Join-Path $Runtime ([string]$Relative)))
        if (-not $Directory.StartsWith($Root, [StringComparison]::OrdinalIgnoreCase) -or $SeenDirectories.ContainsKey($Directory) -or -not (Test-Path -LiteralPath $Directory -PathType Container)) { throw 'Payload directory manifest is invalid.' }
        $SeenDirectories[$Directory] = $true
    }
    $Info = Get-Content -LiteralPath (Join-Path $Runtime 'build-info.json') -Raw | ConvertFrom-Json
    if ($Info.version -ne $Manifest.version -or $Info.platform -ne $Manifest.platform) { throw 'Runtime build metadata does not match its manifest.' }
}
function Assert-Owner($Owner, [string]$Prefix) {
    if ($Owner.owner -ne 'ai.lcrc.liquid-agent.native' -or $Owner.schema_version -ne 1 -or $Owner.prefix -ine $Prefix -or $Owner.nonce -notmatch '^[a-f0-9]{32}$' -or $Owner.platform -notin @('windows-x64', 'windows-arm64')) { throw 'Installation ownership is invalid.' }
}
function Assert-Shim([string]$Shim, $Owner) {
    Assert-NoReparse $Shim
    if (-not (Test-Path -LiteralPath $Shim -PathType Leaf)) { throw 'The owned command shim is missing; no application files were changed.' }
    $Text = Get-Content -LiteralPath $Shim -Raw
    $IdentityLine = 'REM LIQUID-AGENT-SHIM ' + $Owner.nonce
    if ($Owner.shim_sha256 -notmatch '^[0-9a-f]{64}$' -or (Get-FileHash -LiteralPath $Shim -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Owner.shim_sha256 -or $IdentityLine -notin ($Text -split "`r?`n")) { throw 'The existing command is unrelated or modified; it was preserved.' }
}
function Assert-OwnedVersion([string]$VersionRoot, [string]$Expected, $Owner) {
    Assert-NoReparse $VersionRoot
    if ($Expected -notmatch '^v[A-Za-z0-9][A-Za-z0-9._+-]*-[0-9a-f]{16}$' -or -not (Test-Path -LiteralPath $VersionRoot -PathType Container)) { throw 'Version pointer or directory is invalid.' }
    foreach ($Item in Get-ChildItem -LiteralPath $VersionRoot -Force) {
        if ($Item.Name -notin @('runtime', 'payload-manifest.json', '.liquid-agent-version-owner.json')) { throw 'Version contains unexpected files/user data; all files were preserved.' }
        Assert-NoReparse $Item.FullName
    }
    $ReceiptFile = Join-Path $VersionRoot '.liquid-agent-version-owner.json'
    $Receipt = Get-Content -LiteralPath $ReceiptFile -Raw | ConvertFrom-Json
    $ManifestFile = Join-Path $VersionRoot 'payload-manifest.json'
    $Manifest = Read-Manifest $ManifestFile
    if ($Receipt.package_id -ne 'ai.lcrc.liquid-agent.native' -or $Receipt.installation_nonce -ne $Owner.nonce -or $Receipt.build_id -ne $Expected -or $Receipt.platform -ne $Owner.platform -or $Manifest.build_id -ne $Expected -or $Manifest.platform -ne $Owner.platform -or (Get-FileHash -LiteralPath $ManifestFile -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Receipt.manifest_sha256) { throw 'Version ownership, platform or manifest identity did not match.' }
    Verify-Payload (Join-Path $VersionRoot 'runtime') $Manifest
    return $Manifest
}
function Assert-Managed([string]$Managed, $Owner, [string]$Prefix, [switch]$RequireReady) {
    Assert-Owner $Owner $Prefix
    Assert-NoReparse $Managed
    $Allowed = @('.liquid-agent-owner.json', 'current-version.txt', 'previous-version.txt', 'launch.ps1', 'data-directory.txt', 'versions')
    foreach ($Item in Get-ChildItem -LiteralPath $Managed -Force) {
        if ($Item.Name -notin $Allowed) { throw 'Managed directory contains unexpected files/user data; everything was preserved.' }
        Assert-NoReparse $Item.FullName
        if (($Item.Name -eq 'versions') -ne $Item.PSIsContainer) { throw 'Managed application entry has an unexpected type.' }
    }
    $Versions = Join-Path $Managed 'versions'
    if (Test-Path -LiteralPath $Versions) {
        foreach ($Version in Get-ChildItem -LiteralPath $Versions -Force) {
            if (-not $Version.PSIsContainer) { throw 'Version storage contains an unexpected file/user data.' }
            Assert-OwnedVersion $Version.FullName $Version.Name $Owner | Out-Null
        }
    }
    foreach ($Name in @('current-version.txt', 'previous-version.txt')) {
        $Pointer = Join-Path $Managed $Name
        if (Test-Path -LiteralPath $Pointer) {
            $Id = (Get-Content -LiteralPath $Pointer -Raw).Trim()
            Assert-OwnedVersion (Join-Path $Versions $Id) $Id $Owner | Out-Null
        } elseif ($RequireReady -and $Name -eq 'current-version.txt') { throw 'The current application version is missing; no files were changed.' }
    }
    $Launcher = Join-Path $Managed 'launch.ps1'
    if (Test-Path -LiteralPath $Launcher) {
        if ($Owner.launcher_sha256 -notmatch '^[0-9a-f]{64}$' -or (Get-FileHash -LiteralPath $Launcher -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Owner.launcher_sha256) { throw 'The installed launcher was modified; it was preserved.' }
    } elseif ($RequireReady) { throw 'The installed launcher is missing; no files were changed.' }
    if ($RequireReady) { Assert-Shim (Join-Path $Prefix 'bin/liquid-agent.cmd') $Owner }
}
