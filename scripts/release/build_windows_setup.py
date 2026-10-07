#!/usr/bin/env python3
"""Build a single Windows GUI installer around an unchanged accepted kit ZIP.

This is a launcher-only revision: it never recompiles/relabels the accepted
scientific runtime, changes the original three downloads or publishes anything.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import time
import zipfile

FOOTER = b'LCRCSETUPZIP0001'
REPO = Path(__file__).resolve().parents[2]
SOURCE = Path(__file__).with_name('windows_setup.cs')
LOGO = REPO / 'assets/images/liquid-agent-drop-logo-v3.png'
MANIFEST = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity version="1.0.0.0" name="Lcrc.LiquidAgent.Setup"/>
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
    """Compile one fresh launcher. Unit fixtures may pass synthetic ZIPs here."""
    import re
    if os.name != 'nt':
        raise ValueError('Compile setup on native Windows.')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]*', version) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]*', kit):
        raise ValueError('Unsafe setup version or kit identity.')
    archive, build_dir = archive.absolute(), build_dir.absolute()
    ordinary(archive); ordinary(build_dir)
    if build_dir.exists() or not archive.is_file():
        raise ValueError('Use a fresh build directory and existing ordinary ZIP.')
    if build_dir in (Path(build_dir.anchor), Path.home(), REPO) or build_dir.is_relative_to(REPO):
        raise ValueError('Keep setup intermediates outside the project.')
    csc = (csc or Path(os.environ['SystemRoot']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe').absolute()
    ordinary(csc)
    if not csc.is_file():
        raise ValueError('The Windows .NET Framework C# compiler is unavailable.')
    checksum, size = digest(archive), archive.stat().st_size
    build_dir.mkdir(parents=True)
    generated = build_dir / 'windows_setup.generated.cs'
    text = SOURCE.read_text(encoding='utf-8')
    from PIL import Image
    ordinary(LOGO)
    logo_sha = digest(LOGO)
    icon = build_dir / 'LIQUID-Agent.ico'
    with Image.open(LOGO) as logo:
        if logo.size[0] != logo.size[1]:
            raise ValueError('The approved application logo must be square.')
        logo.convert('RGBA').save(icon, format='ICO', sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
    icon_sha = digest(icon)
    with zipfile.ZipFile(archive) as stream:
        native_name = kit + '/runtime/native/liquid-agent.exe'
        if native_name in stream.namelist():
            with stream.open(native_name) as native:
                native_sha = hashlib.file_digest(native, 'sha256').hexdigest()
        else:
            native_sha = '0' * 64  # synthetic unit kits have no scientific executable
    for marker, value in {'__VERSION__': version, '__KIT__': kit, '__SHA__': checksum, '__BYTES__': str(size), '__NATIVE_SHA__': native_sha, '__ICON_SHA__': icon_sha}.items():
        text = text.replace(marker, value)
    generated.write_text(text, encoding='utf-8-sig')
    manifest = build_dir / 'setup.manifest'
    manifest.write_text(MANIFEST, encoding='utf-8')
    stub = build_dir / 'setup-stub.exe'
    library = csc.parent
    command = [str(csc), '/nologo', '/target:winexe', '/platform:x64', '/optimize+', '/codepage:65001',
               '/out:' + str(stub), '/win32manifest:' + str(manifest),
               '/win32icon:' + str(icon), '/resource:' + str(icon) + ',Lcrc.LiquidSetup.Logo.ico',
               '/reference:' + str(library / 'System.Windows.Forms.dll'),
               '/reference:' + str(library / 'System.Drawing.dll'),
               '/reference:' + str(library / 'System.IO.Compression.dll'),
               '/reference:' + str(library / 'System.Web.Extensions.dll'),
               '/reference:' + str(library / 'System.IO.Compression.FileSystem.dll'), str(generated)]
    compiler_temp = build_dir / 'compiler-temp'
    compiler_temp.mkdir()
    env = dict(os.environ, TEMP=str(compiler_temp), TMP=str(compiler_temp), TMPDIR=str(compiler_temp))
    process = subprocess.run(command, env=env, capture_output=True)
    (build_dir / 'compiler.stdout.bin').write_bytes(process.stdout)
    (build_dir / 'compiler.stderr.bin').write_bytes(process.stderr)
    if process.returncode:
        raise RuntimeError('C# compilation failed: ' + process.stdout.decode('utf-8', errors='replace') + process.stderr.decode('utf-8', errors='replace'))
    executable = build_dir / f'LIQUID-Agent-{version}.exe'
    with executable.open('xb') as target, stub.open('rb') as loader, archive.open('rb') as payload:
        shutil.copyfileobj(loader, target)
        shutil.copyfileobj(payload, target)
        target.write(FOOTER)
        target.write(struct.pack('<q', size))
    if digest(archive) != checksum:
        raise ValueError('Accepted ZIP changed during packaging.')
    executable_sha = digest(executable)
    original_stat = executable.stat()
    verify_attempts = []
    for attempt in range(4):
        ordinary(executable)
        current_stat = executable.stat()
        if ((current_stat.st_dev, current_stat.st_ino, current_stat.st_size, current_stat.st_mtime_ns)
                != (original_stat.st_dev, original_stat.st_ino, original_stat.st_size, original_stat.st_mtime_ns)
                or digest(executable) != executable_sha):
            raise ValueError('Fresh setup changed before its integrity check.')
        try:
            verify = subprocess.run([str(executable), '--verify'], env=env, capture_output=True)
        except OSError as error:
            verify_attempts.append({'attempt': attempt + 1, 'winerror': error.winerror,
                                    'error': str(error), 'sha256': executable_sha})
            (build_dir / 'verify-attempts.json').write_text(json.dumps(verify_attempts, indent=2), encoding='utf-8')
            if error.winerror not in {5, 32, 33} or attempt == 3:
                raise
            # Freshly written PE files can briefly be held by another Windows
            # process. Retry only this unchanged owned file; never alter policy.
            time.sleep(.5 * (2 ** attempt))
        else:
            verify_attempts.append({'attempt': attempt + 1, 'exit_code': verify.returncode,
                                    'sha256': executable_sha})
            (build_dir / 'verify-attempts.json').write_text(json.dumps(verify_attempts, indent=2), encoding='utf-8')
            break
    (build_dir / 'verify.stdout.bin').write_bytes(verify.stdout)
    (build_dir / 'verify.stderr.bin').write_bytes(verify.stderr)
    if verify.returncode:
        raise RuntimeError('Fresh setup failed its embedded ZIP integrity check: ' + verify.stderr.decode('utf-8', errors='replace'))
    result = {'schema_version': 1, 'exe': str(executable), 'bytes': executable.stat().st_size,
              'sha256': digest(executable), 'archive': str(archive), 'archive_sha256': checksum,
              'archive_bytes': size, 'stub_sha256': digest(stub), 'stub_bytes': stub.stat().st_size,
              'source': str(SOURCE), 'source_sha256': digest(SOURCE),
              'logo_source': str(LOGO), 'logo_source_sha256': logo_sha,
              'icon_sha256': icon_sha, 'icon_bytes': icon.stat().st_size,
              'compiler': str(csc), 'compiler_sha256': digest(csc), 'compiler_exit_code': process.returncode,
              'embedded_verify_exit_code': verify.returncode, 'verify_attempts': verify_attempts,
              'version': version, 'kit': kit}
    (build_dir / 'setup-build.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return result


def accepted_input(public: Path, receipt_path: Path, accepted_records: Path) -> dict:
    """Bind the wrapper to preserved original acceptance; no invented fresh build."""
    from build_windows_distribution import inventory, safe_relative
    ordinary(public); ordinary(receipt_path); ordinary(accepted_records)
    receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
    manifest_path = accepted_records / 'manifest.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if (receipt.get('product') != 'ai.lcrc.liquid-agent.windows-distribution'
            or receipt.get('destination') != str(public.absolute())
            or receipt.get('files') != inventory(public)
            or receipt.get('accepted_manifest_sha256') != digest(manifest_path)
            or manifest.get('release_status') != 'accepted' or manifest.get('platform') != 'windows-x64'):
        raise ValueError('Original accepted distribution binding changed.')
    if set(manifest['release_acceptance']) != {'native', 'installed_cli_kit', 'installation_lifecycle'}:
        raise ValueError('Mandatory original native/install/lifecycle acceptance records are missing.')
    for name, record in manifest['release_acceptance'].items():
        safe_relative(record['report'])
        report_path = accepted_records / record['report']
        if not report_path.resolve().is_relative_to(accepted_records.resolve()):
            raise ValueError('Acceptance report escapes its preserved records directory.')
        ordinary(report_path)
        report = json.loads(report_path.read_text(encoding='utf-8'))
        if record.get('status') != 'passed' or digest(report_path) != record['sha256'] or report.get('status') != 'passed':
            raise ValueError(f'Preserved original acceptance record changed: {name}')
    archives = [row for row in receipt['files'] if row['name'].endswith('.zip')]
    if len(archives) != 1:
        raise ValueError('Expected exactly one accepted original ZIP.')
    archive = public / archives[0]['name']
    with zipfile.ZipFile(archive) as stream:
        roots = {entry.filename.split('/')[0] for entry in stream.infolist()}
        if len(roots) != 1:
            raise ValueError('Accepted ZIP root is ambiguous.')
        kit = roots.pop()
        build = json.loads(stream.read(kit + '/runtime/build-info.json'))
        payload = json.loads(stream.read(kit + '/payload-manifest.json'))
        native_path = kit + '/runtime/native/liquid-agent.exe'
        with stream.open(native_path) as native:
            native_sha = hashlib.file_digest(native, 'sha256').hexdigest()
        if (payload['build_id'] != receipt['release_id'] or native_sha != manifest['artifact_binding']['native_sha256']
                or build['version'] != receipt['version'] or build['platform'] != receipt['platform']):
            raise ValueError('Accepted embedded native/runtime identities changed.')
    return {'archive': archive, 'kit': kit, 'version': receipt['version'], 'release_id': receipt['release_id'],
            'native_sha256': native_sha, 'compiled_source_tree_sha256': build['source_tree_sha256'],
            'compiled_inputs_sha256': build['compilation_inputs_sha256'],
            'original_distribution_receipt_sha256': digest(receipt_path),
            'original_accepted_manifest_sha256': digest(manifest_path)}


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
