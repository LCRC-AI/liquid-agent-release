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
# Guard and retry the new owned stage without changing ACLs or security settings.
if ('Lcrc.ReleaseStageLeaseV1' -as [type]) { throw 'Stage identity type already exists; refusing an unverified identity implementation.' }
Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
namespace Lcrc {
    public sealed class ReleaseStageLeaseV1 : IDisposable {
        [StructLayout(LayoutKind.Sequential)] private struct Info {
            public uint Attributes, CreationLow, CreationHigh, AccessLow, AccessHigh,
                        WriteLow, WriteHigh, VolumeSerial, SizeHigh, SizeLow,
                        Links, IndexHigh, IndexLow;
        }
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        private static extern SafeFileHandle CreateFileW(string path, uint access, uint share,
            IntPtr security, uint disposition, uint flags, IntPtr template);
        [DllImport("kernel32.dll", SetLastError=true)]
        private static extern bool GetFileInformationByHandle(SafeFileHandle file, out Info info);
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        private static extern uint GetFileAttributesW(string path);
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        private static extern bool CreateDirectoryW(string path, IntPtr security);
        private readonly SafeFileHandle held;
        private readonly string original;
        private static SafeFileHandle Open(string path) {
            SafeFileHandle handle = CreateFileW(path, 0x80, 7, IntPtr.Zero, 3, 0x02200000, IntPtr.Zero);
            if (handle.IsInvalid) { int code=Marshal.GetLastWin32Error(); handle.Dispose(); throw new Win32Exception(code); }
            return handle;
        }
        private static string Identity(SafeFileHandle handle) {
            Info value;
            if (!GetFileInformationByHandle(handle, out value)) throw new Win32Exception(Marshal.GetLastWin32Error());
            if ((value.Attributes & 16) == 0 || (value.Attributes & (1024 | 1)) != 0
                || value.VolumeSerial == 0 || (value.IndexHigh == 0 && value.IndexLow == 0))
                throw new IOException("Stage is not an ordinary writable directory with a nonzero identity.");
            return value.VolumeSerial.ToString("x8") + ":" + value.IndexHigh.ToString("x8") +
                value.IndexLow.ToString("x8") + ":" + value.Attributes.ToString("x8") + ":" +
                value.CreationHigh.ToString("x8") + value.CreationLow.ToString("x8");
        }
        public ReleaseStageLeaseV1(string path) {
            held = Open(path);
            try { original = Identity(held); } catch { held.Dispose(); throw; }
        }
        public void AssertSame(string path) {
            if (Identity(held) != original) throw new IOException("Held stage identity changed.");
            using (SafeFileHandle fresh = Open(path)) {
                if (Identity(fresh) != original) throw new IOException("Named stage identity changed.");
            }
        }
        private static void OrdinaryParents(string path) {
            string walk = Path.GetDirectoryName(Path.GetFullPath(path));
            while (!String.IsNullOrEmpty(walk)) {
                uint attributes = GetFileAttributesW(walk);
                if (attributes == UInt32.MaxValue) throw new Win32Exception(Marshal.GetLastWin32Error(), "Cannot establish ordinary parent.");
                if ((attributes & 16) == 0 || (attributes & 1024) != 0) throw new IOException("Parent is not an ordinary directory.");
                string parent = Path.GetDirectoryName(walk);
                if (parent == walk) break;
                walk = parent;
            }
        }
        public static bool StrictAbsent(string path) {
            OrdinaryParents(path);
            uint attributes = GetFileAttributesW(path);
            if (attributes != UInt32.MaxValue) return false;
            int code = Marshal.GetLastWin32Error();
            if (code == 2 || code == 3) return true;
            throw new Win32Exception(code, "Cannot establish exact path absence.");
        }
        public static void CreateFresh(string path) {
            if (!StrictAbsent(path)) throw new IOException("Staging name already exists; no directory was adopted.");
            if (!CreateDirectoryW(path, IntPtr.Zero)) throw new Win32Exception(Marshal.GetLastWin32Error(), "Exclusive staging creation failed; no existing directory was adopted.");
        }
        public void Dispose() { held.Dispose(); }
    }
}
'@

function Assert-LcrcStageReady {
    if ((Split-Path -Parent $Stage) -ine $Managed -or (Split-Path -Leaf $Stage) -notmatch '^staging-[a-f0-9]{32}$' -or $Final -ine (Join-Path $Versions ([string]$Manifest.build_id))) { throw 'Stage/final scope differs from this installation.' }
    Assert-NoReparse $Stage
    Assert-NoReparse $Final
    Assert-TreeNoReparse $Stage
    $StageLease.AssertSame($Stage)
    Assert-Owner $Owner $Prefix
    Assert-NoReparse $OwnerFile
    if ((Get-FileHash -LiteralPath $OwnerFile -Algorithm SHA256).Hash.ToLowerInvariant() -ne $StageOwnerSha) { throw 'Managed owner changed during staging.' }
    if ((Get-FileHash -LiteralPath (Join-Path $Stage 'payload-manifest.json') -Algorithm SHA256).Hash.ToLowerInvariant() -ne $StageManifestSha) { throw 'Original staged manifest changed.' }
    Assert-OwnedVersion $Stage $Manifest.build_id $Owner | Out-Null
    $StageLease.AssertSame($Stage)
}

function Move-LcrcVerifiedStage {
    for ($MoveAttempt = 1; $MoveAttempt -le 5; $MoveAttempt++) {
        Assert-LcrcStageReady
        if (-not [Lcrc.ReleaseStageLeaseV1]::StrictAbsent($Final)) { throw 'Final appeared during staging; existing data was preserved.' }
        try {
            [IO.Directory]::Move($Stage, $Final)
        } catch {
            $MoveFailure = $_.Exception
            while ($null -ne $MoveFailure.InnerException) { $MoveFailure = $MoveFailure.InnerException }
            $MoveCode = $MoveFailure.HResult -band 0xffff
            if (($MoveFailure -isnot [IO.IOException] -and $MoveFailure -isnot [UnauthorizedAccessException]) -or $MoveCode -notin @(5,32,33) -or $MoveAttempt -eq 5) { throw }
            # A failed call is not adopted as success; both names are checked.
            $StageLease.AssertSame($Stage)
            Assert-NoReparse $Stage
            Assert-NoReparse $Final
            if (-not [Lcrc.ReleaseStageLeaseV1]::StrictAbsent($Final)) { throw 'Final appeared after failed move; existing data was preserved.' }
            Start-Sleep -Milliseconds 500
            continue
        }
        Assert-NoReparse $Final
        Assert-TreeNoReparse $Final
        $StageLease.AssertSame($Final)
        if (-not [Lcrc.ReleaseStageLeaseV1]::StrictAbsent($Stage)) { throw 'Original stage still exists after move; no version was adopted.' }
        if ((Get-FileHash -LiteralPath (Join-Path $Final 'payload-manifest.json') -Algorithm SHA256).Hash.ToLowerInvariant() -ne $StageManifestSha) { throw 'Moved original manifest changed.' }
        Assert-OwnedVersion $Final $Manifest.build_id $Owner | Out-Null
        $StageLease.AssertSame($Final)
        return
    }
    throw 'Owned stage move exhausted its bounded attempts.'
}

$Stage = Join-Path $Managed ('staging-' + [Guid]::NewGuid().ToString('N'))
$Final = Join-Path $Versions ([string]$Manifest.build_id)
$null = Safe-Prefix $Final
Assert-Managed $Managed $Owner $Prefix
Assert-NoReparse $OwnerFile
$StageObservedOwner = Get-Content -LiteralPath $OwnerFile -Raw | ConvertFrom-Json
Assert-Owner $StageObservedOwner $Prefix
if ($StageObservedOwner.nonce -ne $Owner.nonce -or $StageObservedOwner.platform -ne $Owner.platform) { throw 'Actual managed owner changed before fresh staging.' }
if (-not [Lcrc.ReleaseStageLeaseV1]::StrictAbsent($Stage)) { throw 'New staging name unexpectedly exists; all existing data was preserved.' }
[Lcrc.ReleaseStageLeaseV1]::CreateFresh($Stage)
$StageLease = $null
$StagePrimaryError = $null
try {
    $StageLease = [Lcrc.ReleaseStageLeaseV1]::new($Stage)
    $StageOwnerSha = (Get-FileHash -LiteralPath $OwnerFile -Algorithm SHA256).Hash.ToLowerInvariant()
    $StageManifestSha = (Get-FileHash -LiteralPath (Join-Path $Kit 'payload-manifest.json') -Algorithm SHA256).Hash.ToLowerInvariant()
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
        Assert-LcrcStageReady
        $StageLease.Dispose()
        $StageLease = $null
        Remove-Item -LiteralPath $Stage -Recurse -Force
        if (-not [Lcrc.ReleaseStageLeaseV1]::StrictAbsent($Stage)) { throw 'Same-version staging cleanup was incomplete.' }
    } else { Move-LcrcVerifiedStage }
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
} catch {
    $StagePrimaryError = $_
    throw
} finally {
    try {
        if (-not [Lcrc.ReleaseStageLeaseV1]::StrictAbsent($Stage)) {
            if ($null -eq $StageLease) { throw 'Stage identity was not established; cleanup preserved the scene.' }
            Assert-LcrcStageReady
            $StageLease.Dispose()
            $StageLease = $null
            Remove-Item -LiteralPath $Stage -Recurse -Force
            if (-not [Lcrc.ReleaseStageLeaseV1]::StrictAbsent($Stage)) { throw 'Owned failed staging cleanup was incomplete.' }
        }
    } catch {
        if ($null -eq $StagePrimaryError) { throw }
        Write-Warning ('Owned staging cleanup stopped; primary installer failure was preserved: ' + $_.Exception.Message)
    } finally { if ($null -ne $StageLease) { $StageLease.Dispose() } }
}
Write-Host "Installed full Web + CLI in $Prefix. Open a new terminal and run liquid-agent."
Write-Host 'Private data was preserved. Run liquid-agent cli for the terminal workbench.'
