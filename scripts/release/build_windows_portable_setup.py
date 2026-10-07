#!/usr/bin/env python3
"""Build a graphical installer and direct native console launcher around the accepted ZIP.

The scientific executable, runtime and original three-file distribution remain
unchanged. Data and Temp are reserved children of the installed LIQUID-Agent
container, outside its versioned payload. Compilation and verification happen
in a fresh external D directory.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import time
import zipfile

from build_windows_setup import accepted_input

FOOTER = b'LCRCSETUPZIP0001'
REPO = Path(__file__).resolve().parents[2]
SOURCE = Path(__file__).with_name('windows_portable_setup.cs')
LAUNCHER_SOURCE = Path(__file__).with_name('windows_portable_launcher.cs')
LOGO = REPO / 'assets/images/liquid-agent-drop-logo-v3.png'
WORDMARK = REPO / 'assets/images/liquid-agent-wordmark.png'
MANIFEST = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity version="1.0.0.0" name="Lcrc.LiquidAgent.Portable"/>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges>
    <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
  </requestedPrivileges></security></trustInfo>
  <application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings>
    <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true</dpiAware>
    <longPathAware xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">true</longPathAware>
  </windowsSettings></application>
</assembly>
'''


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def ordinary(path: Path) -> None:
    for candidate in (path.absolute(), *path.absolute().parents):
        if candidate.is_symlink() or candidate.is_junction():
            raise ValueError(f'Reparse paths are not allowed: {candidate}')


def compile_setup(archive: Path, build_dir: Path, version: str, kit: str,
                  csc: Path | None = None) -> dict:
    if os.name != 'nt':
        raise ValueError('Compile the portable installer on native Windows.')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]*', version) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]*', kit):
        raise ValueError('Unsafe release version or kit identity.')
    archive, build_dir = archive.absolute(), build_dir.absolute()
    ordinary(archive); ordinary(build_dir)
    if build_dir.drive.upper() != 'D:' or build_dir.exists() or not archive.is_file():
        raise ValueError('Use a fresh external D build directory and an ordinary ZIP.')
    if build_dir in (Path(build_dir.anchor), Path.home(), REPO) or build_dir.is_relative_to(REPO):
        raise ValueError('Keep installer intermediates outside the project.')
    csc = (csc or Path(os.environ['SystemRoot']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe').absolute()
    ordinary(csc)
    if not csc.is_file():
        raise ValueError('The Windows .NET Framework C# compiler is unavailable.')
    checksum, size = digest(archive), archive.stat().st_size
    with zipfile.ZipFile(archive) as stream:
        raw_manifest = stream.read(kit + '/payload-manifest.json')
        payload = json.loads(raw_manifest)
        with stream.open(kit + '/runtime/native/liquid-agent.exe') as native:
            native_sha = hashlib.file_digest(native, 'sha256').hexdigest()
    if (payload.get('schema_version') != 1 or payload.get('package_id') != 'ai.lcrc.liquid-agent.native'
            or payload.get('version') != version or payload.get('platform') != 'windows-x64'
            or not re.fullmatch(r'v' + re.escape(version) + r'-[0-9a-f]{16}', payload.get('build_id', ''))):
        raise ValueError('The native manifest does not match the accepted kit.')
    config = {'schema_version': 1, 'version': version, 'build_id': payload['build_id'],
              'platform': 'windows-x64', 'native_sha256': native_sha,
              'manifest_sha256': hashlib.sha256(raw_manifest).hexdigest()}
    source_sha, launcher_source_sha = digest(SOURCE), digest(LAUNCHER_SOURCE)
    build_dir.mkdir(parents=True)
    configuration = build_dir / 'launcher-configuration.json'
    configuration.write_text(json.dumps(config, separators=(',', ':')) + '\n', encoding='utf-8')
    manifest = build_dir / 'portable.manifest'
    manifest.write_text(MANIFEST, encoding='utf-8')
    from PIL import Image
    ordinary(LOGO)
    logo_sha = digest(LOGO)
    ordinary(WORDMARK)
    wordmark_sha = digest(WORDMARK)
    icon = build_dir / 'LIQUID-Agent.ico'
    with Image.open(LOGO) as logo:
        if logo.size[0] != logo.size[1]:
            raise ValueError('The approved application logo must be square.')
        logo.convert('RGBA').save(icon, format='ICO', sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
    icon_sha = digest(icon)
    compiler_temp = build_dir / 'compiler-temp'
    compiler_temp.mkdir()
    env = dict(os.environ, TEMP=str(compiler_temp), TMP=str(compiler_temp), TMPDIR=str(compiler_temp))
    library = csc.parent

    def compile_pe(name: str, source: Path, output: Path, references: list[str], resources: list[tuple[Path, str]],
                   target: str = 'exe') -> dict:
        command = [str(csc), '/nologo', '/target:' + target, '/platform:x64', '/optimize+', '/codepage:65001',
                   '/out:' + str(output), '/win32manifest:' + str(manifest), '/win32icon:' + str(icon)]
        command += ['/reference:' + str(library / item) for item in references]
        command += ['/resource:' + str(path) + ',' + resource for path, resource in resources]
        command.append(str(source))
        completed = subprocess.run(command, env=env, stdin=subprocess.DEVNULL, capture_output=True)
        (build_dir / f'{name}-compiler.stdout.bin').write_bytes(completed.stdout)
        (build_dir / f'{name}-compiler.stderr.bin').write_bytes(completed.stderr)
        if completed.returncode:
            raise RuntimeError(name + ' compilation failed: ' + completed.stdout.decode('utf-8', errors='replace') + completed.stderr.decode('utf-8', errors='replace'))
        return {'command': command, 'exit_code': completed.returncode, 'sha256': digest(output), 'bytes': output.stat().st_size}

    launcher = build_dir / 'liquid-agent.exe'
    launcher_build = compile_pe('launcher', LAUNCHER_SOURCE, launcher, ['System.Web.Extensions.dll'],
                                [(configuration, 'Lcrc.Portable.Configuration')])
    generated = build_dir / 'windows_portable_setup.generated.cs'
    text = SOURCE.read_text(encoding='utf-8')
    for marker, value in {'__VERSION__': version, '__KIT__': kit, '__SHA__': checksum, '__BYTES__': str(size),
                          '__NATIVE_SHA__': native_sha, '__ICON_SHA__': icon_sha,
                          '__LAUNCHER_SHA__': launcher_build['sha256'], '__LOGO_SHA__': logo_sha,
                          '__WORDMARK_SHA__': wordmark_sha}.items():
        text = text.replace(marker, value)
    generated.write_text(text, encoding='utf-8-sig')
    stub = build_dir / 'portable-stub.exe'
    setup_build = compile_pe('setup', generated, stub,
                             ['System.IO.Compression.dll', 'System.IO.Compression.FileSystem.dll', 'System.Web.Extensions.dll',
                              'System.Windows.Forms.dll', 'System.Drawing.dll'],
                             [(icon, 'Lcrc.LiquidSetup.Logo.ico'), (launcher, 'Lcrc.Portable.Launcher.exe'),
                              (LOGO, 'Lcrc.LiquidSetup.BrandLogo.png'), (WORDMARK, 'Lcrc.LiquidSetup.Wordmark.png')], target='winexe')
    executable = build_dir / f'LIQUID-Agent-{version}.exe'
    with executable.open('xb') as target, stub.open('rb') as loader, archive.open('rb') as native_zip:
        shutil.copyfileobj(loader, target)
        shutil.copyfileobj(native_zip, target)
        target.write(FOOTER)
        target.write(struct.pack('<q', size))
    if (digest(archive) != checksum or digest(SOURCE) != source_sha or digest(LAUNCHER_SOURCE) != launcher_source_sha
            or digest(LOGO) != logo_sha or digest(WORDMARK) != wordmark_sha):
        raise ValueError('An input changed during packaging; the candidate was retained for inspection.')
    executable_sha = digest(executable)
    original_stat = executable.stat()
    attempts = []
    for attempt in range(4):
        ordinary(executable)
        current = executable.stat()
        if ((current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns)
                != (original_stat.st_dev, original_stat.st_ino, original_stat.st_size, original_stat.st_mtime_ns)
                or digest(executable) != executable_sha):
            raise ValueError('Fresh installer changed before verification.')
        try:
            verify = subprocess.run([str(executable), '--verify'], env=env, stdin=subprocess.DEVNULL, capture_output=True)
        except OSError as error:
            attempts.append({'attempt': attempt + 1, 'winerror': error.winerror, 'error': str(error), 'sha256': executable_sha})
            (build_dir / 'verify-attempts.json').write_text(json.dumps(attempts, indent=2), encoding='utf-8')
            if error.winerror not in {5, 32, 33} or attempt == 3:
                raise
            time.sleep(.5 * (2 ** attempt))
        else:
            attempts.append({'attempt': attempt + 1, 'exit_code': verify.returncode, 'sha256': executable_sha})
            (build_dir / 'verify-attempts.json').write_text(json.dumps(attempts, indent=2), encoding='utf-8')
            break
    (build_dir / 'verify.stdout.bin').write_bytes(verify.stdout)
    (build_dir / 'verify.stderr.bin').write_bytes(verify.stderr)
    if verify.returncode:
        raise RuntimeError('Embedded payload verification failed: ' + verify.stderr.decode('utf-8', errors='replace'))
    result = {'schema_version': 1, 'wrapper_kind': 'portable_gui', 'storage_layout': 'nested', 'exe': str(executable),
              'bytes': executable.stat().st_size, 'sha256': executable_sha,
              'archive': str(archive), 'archive_sha256': checksum, 'archive_bytes': size,
              'stub_sha256': digest(stub), 'stub_bytes': stub.stat().st_size,
              'source': str(SOURCE), 'source_sha256': source_sha,
              'generated_source_sha256': digest(generated), 'launcher_source': str(LAUNCHER_SOURCE),
              'launcher_source_sha256': launcher_source_sha, 'launcher_sha256': launcher_build['sha256'],
              'launcher_configuration': config, 'launcher_configuration_sha256': digest(configuration),
              'logo_source': str(LOGO), 'logo_source_sha256': logo_sha,
              'wordmark_source': str(WORDMARK), 'wordmark_source_sha256': wordmark_sha,
              'icon_sha256': icon_sha, 'icon_bytes': icon.stat().st_size,
              'compiler': str(csc), 'compiler_sha256': digest(csc),
              'launcher_compilation': launcher_build, 'setup_compilation': setup_build,
              'compiler_exit_code': setup_build['exit_code'], 'embedded_verify_exit_code': verify.returncode,
              'verify_attempts': attempts, 'version': version, 'kit': kit}
    (build_dir / 'setup-build.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--public-dir', type=Path, required=True)
    parser.add_argument('--distribution-receipt', type=Path, required=True)
    parser.add_argument('--accepted-records', type=Path, required=True)
    parser.add_argument('--build-dir', type=Path, required=True)
    args = parser.parse_args()
    binding = accepted_input(args.public_dir.absolute(), args.distribution_receipt.absolute(), args.accepted_records.absolute())
    result = compile_setup(binding['archive'], args.build_dir, binding['version'], binding['kit'])
    binding['archive'] = str(binding['archive'])
    result['original_accepted_runtime'] = binding
    record = args.build_dir / 'setup-accepted-input-binding.json'
    record.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
