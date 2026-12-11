$ErrorActionPreference = 'Stop'
$Runtime = Join-Path $env:LOCALAPPDATA 'liquidbiopsy_agent\runtime'
$PythonDir = Join-Path $Runtime 'python-3.12.16'
$Python = Join-Path $PythonDir 'python.exe'
$Architecture = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
switch ($Architecture) {
    'AMD64' {
        $Platform = 'x86_64'
        $Digest = '82436afd216d3c0b6475bca0a89303805e1f06078403daee00704f702759c7d8'
    }
    'ARM64' {
        $Platform = 'aarch64'
        $Digest = '690c48bf5bfc615b209c717661190e7d0500b401bece5e79b640e76e0b7e542e'
    }
    default { throw 'For this platform, follow the manual Python and Node.js installation guide.' }
}

Write-Host 'LIQUID-Agent guided setup'
Write-Host "Keep this extracted source folder: $(Split-Path $PSScriptRoot)"
Write-Host 'Setup downloads Python, Node.js, OpenAI Codex and dependencies for this account.'
Write-Host "Tools: $Runtime"
Write-Host 'Setup adds the LIQUID-Agent commands to your user PATH by default.'
Write-Host 'Continue with the download and installation? [y/N] ' -NoNewline
if ([Console]::ReadLine() -notin 'y', 'yes') {
    Write-Host 'Setup cancelled.'
    exit 0
}

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    Write-Host 'Preparing Python 3.12...'
    $Stage = Join-Path $Runtime ([Guid]::NewGuid().ToString())
    [IO.Directory]::CreateDirectory($Stage) | Out-Null
    try {
        $Archive = Join-Path $Stage 'python.tar.gz'
        $Url = "https://github.com/astral-sh/python-build-standalone/releases/download/20261208/cpython-3.12.16%2B20261208-$Platform-pc-windows-msvc-install_only_stripped.tar.gz"
        & curl.exe --fail --location --proto '=https' --retry 2 --output $Archive $Url
        if ($LASTEXITCODE -ne 0) { throw 'Python download failed. Check your connection and try again.' }
        if ((Get-FileHash -LiteralPath $Archive -Algorithm SHA256).Hash -ne $Digest) {
            throw 'Python download verification failed. Check your connection and try again.'
        }
        & tar.exe -xzf $Archive -C $Stage
        if ($LASTEXITCODE -ne 0) { throw 'Could not extract Python.' }
        [IO.Directory]::Move((Join-Path $Stage 'python'), $PythonDir)
    } finally {
        Remove-Item -LiteralPath $Stage -Recurse -Force
    }
}
& $Python -I (Join-Path $PSScriptRoot 'install_guided.py') $Runtime
exit $LASTEXITCODE
