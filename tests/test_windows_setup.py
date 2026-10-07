"""Execute the real Windows setup stub with synthetic, never-release ZIP kits.

Run these fixtures on Windows with ``--basetemp`` on D:.  They exercise the
compiled .NET executable and its real PowerShell child, without launching the
GUI, executing the application, serving HTTP, or changing the user PATH. Port
fixtures may reserve a loopback TCP socket without listening or serving data.
The accepted native kit has separate full runtime and installation acceptance.
"""

from __future__ import annotations

import hashlib
import base64
import ctypes
import importlib
import json
import os
from pathlib import Path
import socket
import stat
import struct
import subprocess
import sys
import zipfile

import pytest


ROOT = Path(__file__).resolve().parents[1]
CSC = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
KIT = "fixture-windows-setup-kit"
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Actual .NET Framework Windows setup subprocess fixtures")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def d_only(path: Path) -> None:
    if path.drive.casefold() != "d:":
        pytest.fail("Windows setup fixtures require --basetemp on D:; no task build or temporary directory may use C:")


def environment(scratch: Path) -> dict[str, str]:
    d_only(scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    values = os.environ.copy()
    values.update(TEMP=str(scratch), TMP=str(scratch), TMPDIR=str(scratch), PSModuleAnalysisCachePath="NUL")
    return values


@pytest.fixture(scope="module")
def builder():
    if not CSC.is_file():
        pytest.skip("Windows .NET Framework 4 compiler is unavailable; no substitute compiler fixture")
    sys.path.insert(0, str(ROOT / "scripts/release"))
    try:
        return importlib.import_module("build_windows_setup")
    finally:
        sys.path.pop(0)


def make_archive(path: Path, script: str, extra: tuple[tuple[str | zipfile.ZipInfo, str | bytes], ...] = ()) -> Path:
    script = "param([string]$Prefix,[string]$DataDirectory,[switch]$NoPath,[switch]$Rollback)\n$ErrorActionPreference='Stop'\n" + script
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(KIT + "/install.ps1", script)
        archive.writestr(KIT + "/uninstall.ps1", script)
        archive.writestr(KIT + "/runtime/fixture.txt", "Synthetic fixture; no LIQUID native application.\n")
        archive.writestr(KIT + "/runtime/empty/", "")
        for name, contents in extra:
            archive.writestr(name, contents)
    return path


def compile_fixture(builder, root: Path, script: str, extra: tuple[tuple[str | zipfile.ZipInfo, str | bytes], ...] = ()) -> tuple[Path, Path, dict]:
    d_only(root)
    root.mkdir(parents=True)
    archive = make_archive(root / "fixture.zip", script, extra)
    with pytest.MonkeyPatch.context() as patch:
        for name, value in environment(root / "compiler-temp").items():
            patch.setenv(name, value)
        metadata = builder.compile_setup(archive, root / "compiled", "0.1.0", KIT, csc=CSC)
    return Path(metadata["exe"]), archive, metadata


SUCCESS = """
$proof = @{Prefix=$Prefix; Data=$DataDirectory; NoPath=[bool]$NoPath; Rollback=[bool]$Rollback; Temp=$env:TEMP; Tmp=$env:TMP; TmpDir=$env:TMPDIR; Cache=$env:PSModuleAnalysisCachePath}
[IO.File]::WriteAllText((Join-Path $Prefix 'fixture-arguments.json'), ($proof | ConvertTo-Json -Compress))
Write-Output 'Synthetic fixture installation completed.'
exit 0
"""


@pytest.fixture(scope="module")
def setup_fixture(builder, tmp_path_factory):
    root = tmp_path_factory.mktemp("windows-setup-compiled")
    d_only(root)
    return compile_fixture(builder, root / "success", SUCCESS)


def run(executable: Path, arguments: list[str], scratch: Path) -> subprocess.CompletedProcess:
    return subprocess.run([str(executable), *arguments], env=environment(scratch), capture_output=True, timeout=60)


def test_compiled_gui_subsystem_and_exact_immutable_zip_overlay(setup_fixture, tmp_path):
    executable, archive, metadata = setup_fixture
    result = run(executable, ["--verify"], tmp_path / "temp")
    assert result.returncode == 0, result.stderr
    image = executable.read_bytes()
    pe = struct.unpack_from("<I", image, 0x3C)[0]
    assert image[pe:pe + 4] == b"PE\0\0"
    assert struct.unpack_from("<H", image, pe + 24 + 68)[0] == 2  # IMAGE_SUBSYSTEM_WINDOWS_GUI
    optional = pe + 24
    table = optional + (112 if struct.unpack_from("<H", image, optional)[0] == 0x20B else 96)
    resource_rva = struct.unpack_from("<I", image, table + 16)[0]
    sections = pe + 24 + struct.unpack_from("<H", image, pe + 20)[0]
    resource_offset = None
    for index in range(struct.unpack_from("<H", image, pe + 6)[0]):
        section = sections + index * 40
        virtual_size, address, raw_size, raw_pointer = struct.unpack_from("<IIII", image, section + 8)
        if address <= resource_rva < address + max(virtual_size, raw_size):
            resource_offset = raw_pointer + resource_rva - address
            break
    assert resource_offset is not None
    named, identifiers = struct.unpack_from("<HH", image, resource_offset + 12)
    resource_types = {struct.unpack_from("<I", image, resource_offset + 16 + index * 8)[0]
                      for index in range(named, named + identifiers)}
    assert {3, 14}.issubset(resource_types)  # Real Windows RT_ICON + RT_GROUP_ICON branding.
    assert image[-24:-8] == b"LCRCSETUPZIP0001"
    assert struct.unpack_from("<q", image, len(image) - 8)[0] == archive.stat().st_size
    assert image[-24 - archive.stat().st_size:-24] == archive.read_bytes()
    assert metadata["archive_sha256"] == digest(archive)


@pytest.mark.parametrize("change", ["payload", "footer", "length", "truncated"])
def test_payload_or_footer_corruption_is_rejected_without_mutating_original(setup_fixture, tmp_path, change):
    executable, archive, _ = setup_fixture
    original_sha = digest(executable)
    image = bytearray(executable.read_bytes())
    if change == "payload":
        image[len(image) - 24 - archive.stat().st_size + 4] ^= 1
    elif change == "footer":
        image[-24] ^= 1
    elif change == "length":
        image[-8:] = struct.pack("<q", archive.stat().st_size + 1)
    else:
        del image[-1:]
    damaged = tmp_path / (change + ".exe")
    damaged.write_bytes(image)
    assert run(damaged, ["--verify"], tmp_path / "temp").returncode == 1
    assert digest(executable) == original_sha


@pytest.mark.parametrize("parent", [
    "relative", "D:relative", r"D:\fixture%name", r"D:\CON", r"D:\AUX.txt", r"D:\COM1\place",
    "D:/ordinary/../escape", "D:/ordinary/./place", "D:/trailing./place", "D:/trailing /place", r"\\server\share\place",
])
def test_invalid_parent_is_rejected_without_creating_directories(setup_fixture, tmp_path, parent):
    executable, _, _ = setup_fixture
    sentinel = tmp_path / "sentinel.txt"
    sentinel.write_bytes(b"External user data remains untouched.\n")
    before = digest(sentinel)
    assert run(executable, ["--validate-parent", parent], tmp_path / "temp").returncode == 1
    assert digest(sentinel) == before
    assert not (tmp_path / "LIQUID-Agent").exists()


def test_validation_does_not_create_a_valid_parent(setup_fixture, tmp_path):
    executable, _, _ = setup_fixture
    parent = tmp_path / "parent not yet created"
    assert run(executable, ["--validate-parent", str(parent)], tmp_path / "temp").returncode == 0
    assert not parent.exists()


@pytest.mark.parametrize("child", ["", "LIQUID-Agent", "LIQUID-Agent-Temp", "LIQUID-Agent-Data"])
def test_same_named_file_is_rejected_and_preserved(setup_fixture, tmp_path, child):
    executable, _, _ = setup_fixture
    parent = tmp_path / "location"
    if child:
        parent.mkdir()
        conflict = parent / child
    else:
        conflict = parent
    conflict.write_bytes(b"Existing user's file.\n")
    before = digest(conflict)
    assert run(executable, ["--validate-parent", str(parent)], tmp_path / "temp").returncode == 1
    assert digest(conflict) == before


@pytest.mark.parametrize("child", ["", "LIQUID-Agent", "LIQUID-Agent-Temp", "LIQUID-Agent-Data"])
def test_real_junction_parent_or_child_is_rejected_and_target_is_untouched(setup_fixture, tmp_path, child):
    executable, _, _ = setup_fixture
    sys.path.insert(0, str(ROOT / "scripts/release"))
    try:
        from fixture_paths import directory_link, remove_directory_link
    finally:
        sys.path.pop(0)
    target = tmp_path / "external-target"
    target.mkdir()
    sentinel = target / "external-data.txt"
    sentinel.write_bytes(b"External junction target must be untouched.\n")
    before = digest(sentinel)
    parent = tmp_path / "selected-parent"
    if child:
        parent.mkdir()
        link = parent / child
    else:
        link = parent
    with pytest.MonkeyPatch.context() as patch:
        for name, value in environment(tmp_path / "temp").items():
            patch.setenv(name, value)
        directory_link(link, target)
    try:
        assert link.is_junction()
        assert run(executable, ["--validate-parent", str(parent)], tmp_path / "temp").returncode == 1
        assert digest(sentinel) == before
        assert {item.name for item in target.iterdir()} == {sentinel.name}
    finally:
        remove_directory_link(link)
    assert digest(sentinel) == before


def test_real_synthetic_install_creates_three_directories_uses_selected_temp_and_preserves_data(setup_fixture, tmp_path):
    executable, _, _ = setup_fixture
    parent = tmp_path / "chosen folder with spaces"
    data = parent / "LIQUID-Agent-Data"
    data.mkdir(parents=True)
    sentinel = data / "existing-data.txt"
    sentinel.write_bytes(b"Preexisting independent user data.\n")
    before = digest(sentinel)
    result = run(executable, ["--install", str(parent), "--no-path"], tmp_path / "temp")
    assert result.returncode == 0, result.stderr
    prefix, temp = parent / "LIQUID-Agent", parent / "LIQUID-Agent-Temp"
    assert prefix.is_dir() and temp.is_dir() and data.is_dir()
    arguments = json.loads((prefix / "fixture-arguments.json").read_text(encoding="utf-8-sig"))
    assert arguments == {"Prefix": str(prefix), "Data": str(data), "NoPath": True, "Rollback": False,
                         "Temp": str(temp), "Tmp": str(temp), "TmpDir": str(temp), "Cache": "NUL"}
    assert digest(sentinel) == before
    assert not [item for item in temp.glob("setup-*") if item.is_dir()]
    logs = list(temp.glob("setup-log-*.txt"))
    assert len(logs) == 1
    log = logs[0].read_text(encoding="utf-8-sig")
    assert "Inner installer exit code: 0" in log and "Setup result: passed" in log


def test_failed_inner_installer_retains_data_and_removes_only_known_extraction(builder, tmp_path):
    executable, _, _ = compile_fixture(builder, tmp_path / "fixture", "Write-Error 'Synthetic fixture failure.' -ErrorAction Continue\nexit 7\n")
    parent = tmp_path / "selected-parent"
    data = parent / "LIQUID-Agent-Data"
    data.mkdir(parents=True)
    sentinel = data / "existing-data.txt"
    sentinel.write_bytes(b"Existing independent data.\n")
    before = digest(sentinel)
    assert run(executable, ["--install", str(parent), "--no-path"], tmp_path / "temp").returncode == 1
    temp = parent / "LIQUID-Agent-Temp"
    assert not [item for item in temp.glob("setup-*") if item.is_dir()]
    assert digest(sentinel) == before
    log = next(temp.glob("setup-log-*.txt")).read_text(encoding="utf-8-sig")
    assert "Inner installer exit code: 7" in log and "Setup result: failed" in log


@pytest.mark.parametrize("lookalike", [False, True])
def test_premature_zero_exit_cannot_claim_completed_installation(builder, tmp_path, lookalike):
    # Environment.Exit bypasses the original script's return and all PowerShell
    # finally blocks. A successful process status or human-looking log line is
    # insufficient evidence that the original installer actually completed.
    script = "[IO.File]::WriteAllText((Join-Path $Prefix 'fixture-before-exit.txt'), 'Synthetic premature exit.')\n"
    if lookalike:
        script += "Write-Output 'Synthetic fixture installation completed.'\nWrite-Output 'Setup result: passed'\n"
    script += "[Environment]::Exit(0)\n"
    executable, _, _ = compile_fixture(builder, tmp_path / "fixture", script)
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    result = run(executable, ["--install", str(parent), "--no-path"], tmp_path / "temp")
    assert result.returncode == 1, result.stdout + result.stderr
    assert (parent / "LIQUID-Agent/fixture-before-exit.txt").is_file()
    assert digest(sentinel) == before
    temp = parent / "LIQUID-Agent-Temp"
    assert not [item for item in temp.glob("setup-*") if item.is_dir()]
    log = next(temp.glob("setup-log-*.txt")).read_text(encoding="utf-8-sig")
    assert "Inner installer exit code: 0" in log
    assert log.rstrip().endswith("Setup result: failed")
    assert not (parent / "LIQUID-Agent-Data/models").exists()


def test_nested_native_child_gets_valid_eof_while_callers_input_pipe_remains_open(builder, tmp_path):
    # Keep the caller's input writer open throughout installation. The bounded
    # synthetic native child must receive its own valid EOF, rather than hang
    # reading an inherited interactive input stream or an invalid GUI handle.
    source = tmp_path / "fake-stdin-native.cs"
    source.write_text(r'''
using System;
using System.IO;
using System.Text;
using System.Threading;
class StdinFixture {
    static int Main() {
        Console.SetOut(new StreamWriter(Console.OpenStandardOutput(),new UTF8Encoding(false)){AutoFlush=true});
        string input=null;Exception failure=null;
        Thread reader=new Thread(()=>{try{input=Console.In.ReadToEnd();}catch(Exception error){failure=error;}});
        reader.IsBackground=true;reader.Start();
        if(!reader.Join(3000)){Console.WriteLine("NATIVE_STDIN_BLOCKED");return 27;}
        if(failure!=null){Console.WriteLine("NATIVE_STDIN_INVALID: "+failure.GetType().FullName);return 28;}
        if(input!=""){Console.WriteLine("NATIVE_STDIN_UNEXPECTED_CONTENT");return 29;}
        File.WriteAllText(Environment.GetEnvironmentVariable("LCRC_FIXTURE_STDIN_PROOF"),"valid-eof",new UTF8Encoding(false));
        Console.WriteLine("NATIVE_VALID_EOF");return 0;
    }
}
''', encoding="utf-8-sig")
    native = tmp_path / "fake-stdin-native.exe"
    compiled = subprocess.run([str(CSC), "/nologo", "/target:exe", "/platform:x64", "/out:" + str(native), str(source)],
                              env=environment(tmp_path / "compiler-temp"), capture_output=True, timeout=60)
    (tmp_path / "compiler.stdout.bin").write_bytes(compiled.stdout)
    (tmp_path / "compiler.stderr.bin").write_bytes(compiled.stderr)
    assert compiled.returncode == 0, compiled.stdout + compiled.stderr
    script = r"""
$env:LCRC_FIXTURE_STDIN_PROOF = Join-Path $Prefix 'fixture-stdin-proof.txt'
Write-Output 'NESTED_BEFORE'
try {
    & (Join-Path $PSScriptRoot 'runtime\native\liquid-agent.exe') --self-check
    if ($LASTEXITCODE -ne 0) { throw ('Synthetic native input check failed: ' + $LASTEXITCODE) }
    Write-Output 'NESTED_AFTER'
} finally { Write-Output 'NESTED_FINALLY' }
exit 0
"""
    executable, _, _ = compile_fixture(builder, tmp_path / "fixture", script,
                                       ((KIT + "/runtime/native/liquid-agent.exe", native.read_bytes()),))
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    with (tmp_path / "caller.stdout.bin").open("wb") as stdout, (tmp_path / "caller.stderr.bin").open("wb") as stderr:
        with subprocess.Popen([str(executable), "--install", str(parent), "--no-path"],
                              env=environment(tmp_path / "temp"), stdin=subprocess.PIPE, stdout=stdout, stderr=stderr,
                              creationflags=subprocess.CREATE_NO_WINDOW) as process:
            assert process.stdin is not None and not process.stdin.closed
            code = process.wait(timeout=60)
            assert not process.stdin.closed
            process.stdin.close()
    assert code == 0, (tmp_path / "caller.stderr.bin").read_bytes()
    assert (parent / "LIQUID-Agent/fixture-stdin-proof.txt").read_text() == "valid-eof"
    assert digest(sentinel) == before
    temp = parent / "LIQUID-Agent-Temp"
    assert not [item for item in temp.glob("setup-*") if item.is_dir()]
    log = next(temp.glob("setup-log-*.txt")).read_text(encoding="utf-8-sig")
    assert all(marker in log for marker in ["NESTED_BEFORE", "NATIVE_VALID_EOF", "NESTED_AFTER", "NESTED_FINALLY"])
    assert "Inner installer exit code: 0" in log and log.rstrip().endswith("Setup result: passed")


def test_original_ownership_checks_refuse_zero_return_without_finalized_installation(builder, tmp_path):
    original = ROOT / "release-artifacts/v0.1.0/windows-x64/LIQUID-Agent-v0.1.0-windows-x64.zip"
    before_zip = digest(original)
    assert before_zip == "637664208950cef80c9515ddbe45b79d39c8e303778b03af41adb751101bd00a"
    with zipfile.ZipFile(original) as accepted:
        roots = {name.split("/", 1)[0] for name in accepted.namelist()}
        assert roots == {"LiquidAgent-v0.1.0-windows-x64-cli"}
        kit = next(iter(roots))
        # Real original checks remain intact. The synthetic installer returns
        # normally, but deliberately never creates its ready managed runtime.
        extra = tuple((KIT + "/" + name, accepted.read(kit + "/" + name))
                      for name in ["installer-common.ps1", "payload-manifest.json", "launch.ps1"])
    executable, _, _ = compile_fixture(builder, tmp_path / "fixture", SUCCESS, extra)
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    result = run(executable, ["--install", str(parent), "--no-path"], tmp_path / "temp")
    assert result.returncode == 1, result.stdout + result.stderr
    assert (parent / "LIQUID-Agent/fixture-arguments.json").is_file()
    assert not (parent / "LIQUID-Agent/share/liquid-agent/current-version.txt").exists()
    assert digest(sentinel) == before and digest(original) == before_zip
    temp = parent / "LIQUID-Agent-Temp"
    assert not [item for item in temp.glob("setup-*") if item.is_dir()]
    log = next(temp.glob("setup-log-*.txt")).read_text(encoding="utf-8-sig")
    assert "Synthetic fixture installation completed." in log
    assert "Inner installer exit code: 1" in log and log.rstrip().endswith("Setup result: failed")
    assert not (parent / "LIQUID-Agent-Data/models").exists()


def test_unknown_extraction_entry_blocks_cleanup_and_preserves_originals(builder, tmp_path):
    script = "[IO.File]::WriteAllText((Join-Path (Split-Path -Parent $PSScriptRoot) 'unexpected-user-file.txt'), 'Unknown entry must survive.')\nexit 0\n"
    executable, _, _ = compile_fixture(builder, tmp_path / "fixture", script)
    parent = tmp_path / "selected-parent"
    assert run(executable, ["--install", str(parent), "--no-path"], tmp_path / "temp").returncode == 1
    temp = parent / "LIQUID-Agent-Temp"
    extractions = [item for item in temp.glob("setup-*") if item.is_dir()]
    assert len(extractions) == 1
    extraction = extractions[0]
    assert (extraction / "unexpected-user-file.txt").read_text() == "Unknown entry must survive."
    assert (extraction / ".liquid-setup-owner").is_file()
    assert (extraction / KIT / "install.ps1").is_file()
    assert (extraction / KIT / "runtime/fixture.txt").read_text() == "Synthetic fixture; no LIQUID native application.\n"
    log = next(temp.glob("setup-log-*.txt")).read_text(encoding="utf-8-sig")
    assert "Inner installer exit code: 0" in log and "Setup result: failed" in log


def test_same_length_extracted_file_mutation_blocks_cleanup(builder, tmp_path):
    script = r"""
$file = Join-Path $PSScriptRoot 'runtime\fixture.txt'
$bytes = [IO.File]::ReadAllBytes($file)
$bytes[0] = $bytes[0] -bxor 1
[IO.File]::WriteAllBytes($file, $bytes)
exit 0
"""
    executable, _, _ = compile_fixture(builder, tmp_path / "fixture", script)
    parent = tmp_path / "selected-parent"
    assert run(executable, ["--install", str(parent), "--no-path"], tmp_path / "temp").returncode == 1
    temp = parent / "LIQUID-Agent-Temp"
    extractions = [item for item in temp.glob("setup-*") if item.is_dir()]
    assert len(extractions) == 1
    extraction = extractions[0]
    original = b"Synthetic fixture; no LIQUID native application.\n"
    changed = (extraction / KIT / "runtime/fixture.txt").read_bytes()
    assert len(changed) == len(original) and changed != original
    assert changed[1:] == original[1:]
    assert (extraction / ".liquid-setup-owner").is_file()
    assert (extraction / KIT / "install.ps1").is_file()
    log = next(temp.glob("setup-log-*.txt")).read_text(encoding="utf-8-sig")
    assert "Inner installer exit code: 0" in log and "Setup result: failed" in log


@pytest.mark.parametrize("kind", ["traversal", "absolute", "backslash", "case-conflict", "symlink"])
def test_unsafe_zip_entries_are_rejected_before_inner_script_and_preserve_external_target(builder, tmp_path, kind):
    if kind == "traversal":
        entry = KIT + "/../external-user-data.txt"
    elif kind == "absolute":
        entry = "/external-user-data.txt"
    elif kind == "backslash":
        # ZipInfo's Windows constructor normalizes backslashes. Override the
        # serialized name explicitly so this is a real unsafe ZIP fixture.
        entry = zipfile.ZipInfo(KIT + "/external-user-data.txt")
        entry.filename = entry.orig_filename = KIT + "\\external-user-data.txt"
    elif kind == "case-conflict":
        entry = KIT + "/runtime/FIXTURE.TXT"
    else:
        entry = zipfile.ZipInfo(KIT + "/runtime/link")
        entry.create_system = 3
        entry.external_attr = (stat.S_IFLNK | 0o777) << 16
    executable, archive, _ = compile_fixture(builder, tmp_path / "fixture", SUCCESS, ((entry, "Unexpected entry."),))
    with zipfile.ZipFile(archive) as stream:
        assert stream.infolist()[-1].orig_filename == (entry.filename if isinstance(entry, zipfile.ZipInfo) else entry)
    parent = tmp_path / "selected-parent"
    parent.mkdir()
    sentinel = parent / "external-user-data.txt"
    sentinel.write_bytes(b"Existing external user data.\n")
    before = digest(sentinel)
    assert run(executable, ["--install", str(parent), "--no-path"], tmp_path / "temp").returncode == 1
    assert digest(sentinel) == before
    assert not (parent / "LIQUID-Agent/fixture-arguments.json").exists()
    assert not [item for item in (parent / "LIQUID-Agent-Temp").glob("setup-*") if item.is_dir()]


@pytest.mark.parametrize("operation", ["uninstall", "rollback"])
def test_maintenance_options_are_forwarded_without_changing_data(setup_fixture, tmp_path, operation):
    executable, _, _ = setup_fixture
    parent = tmp_path / "selected-parent"
    data = parent / "LIQUID-Agent-Data"
    data.mkdir(parents=True)
    sentinel = data / "existing-data.txt"
    sentinel.write_bytes(b"Existing independent data.\n")
    before = digest(sentinel)
    assert run(executable, ["--" + operation, str(parent), "--no-path"], tmp_path / "temp").returncode == 0
    arguments = json.loads((parent / "LIQUID-Agent/fixture-arguments.json").read_text(encoding="utf-8-sig"))
    assert arguments["NoPath"] is True
    assert arguments["Rollback"] is (operation == "rollback")
    assert not arguments["Data"]
    assert digest(sentinel) == before
    assert not [item for item in (parent / "LIQUID-Agent-Temp").glob("setup-*") if item.is_dir()]


MODEL_TAGS = ("qwen3.5:4b", "qwen3.5:9b", "qwen3.8:27b", "muse-glimmer:30b-q4_K_M")


def test_reviewed_model_catalog_is_available_without_installation(setup_fixture, tmp_path):
    executable, _, _ = setup_fixture
    result = run(executable, ["--list-models"], tmp_path / "temp")
    assert result.returncode == 0
    assert tuple(line.partition(" | ")[0] for line in result.stdout.decode("utf-8").splitlines()) == MODEL_TAGS
    assert not (tmp_path / "LIQUID-Agent-Data").exists()


@pytest.mark.parametrize("tags,code", [((), 0), ((MODEL_TAGS[0],), 0), (MODEL_TAGS, 0),
                                      (("unknown:fixture",), 1), ((MODEL_TAGS[0], MODEL_TAGS[0]), 1)])
def test_model_selection_validation_has_no_installation_side_effects(setup_fixture, tmp_path, tags, code):
    executable, _, _ = setup_fixture
    assert run(executable, ["--validate-models", *tags], tmp_path / "temp").returncode == code
    assert not (tmp_path / "LIQUID-Agent").exists()
    assert not (tmp_path / "LIQUID-Agent-Data").exists()


FAKE_MODEL_NATIVE = r'''
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;
class ModelFixture {
    static string Id(string tag) { using(SHA256 hash=SHA256.Create()) return "local-"+BitConverter.ToString(hash.ComputeHash(Encoding.UTF8.GetBytes(tag))).Replace("-","").ToLowerInvariant().Substring(0,12); }
    static int Main(string[] args) {
        Console.SetOut(new StreamWriter(Console.OpenStandardOutput(),new UTF8Encoding(false)){AutoFlush=true});
        JavaScriptSerializer json=new JavaScriptSerializer();
        string data=Environment.GetEnvironmentVariable("LIQUID_AGENT_USER_DATA_DIR"),mode=Environment.GetEnvironmentVariable("LCRC_SETUP_FIXTURE_MODEL_MODE")??"success";
        if(data==null || args.Length<2 || args[0]!="local-models")return 20;
        Dictionary<string,object> observed=new Dictionary<string,object>{{"args",args},{"data",data},{"temp",Environment.GetEnvironmentVariable("TEMP")},{"tmp",Environment.GetEnvironmentVariable("TMP")},{"tmpdir",Environment.GetEnvironmentVariable("TMPDIR")},{"packaged",Environment.GetEnvironmentVariable("LIQUID_AGENT_PACKAGED")},{"resources",Environment.GetEnvironmentVariable("LIQUID_AGENT_RESOURCE_ROOT")},{"cwd",Environment.CurrentDirectory}};
        File.AppendAllText(Path.Combine(data,"fixture-native-calls.jsonl"),json.Serialize(observed)+"\n",new UTF8Encoding(false));
        if(args[1]=="list") {
            object[] profiles=mode=="existing"?new object[]{new Dictionary<string,object>{{"id",Id("qwen3.5:4b")},{"tag","qwen3.5:4b"}}}:new object[0];
            Dictionary<string,object> managed=new Dictionary<string,object>();
            if(mode=="incompatible")managed=new Dictionary<string,object>{{"binary","D:\\fixture-other-runtime\\ollama.exe"},{"models_dir","D:\\fixture-other-models"},{"port",11434},{"runtime_version","v0.fixture"}};
            Console.WriteLine(json.Serialize(new Dictionary<string,object>{{"profiles",profiles},{"managed",managed}}));return 0;
        }
        if(args[1]!="setup")return 21;
        string store=null;List<string> tags=new List<string>();
        for(int i=2;i<args.Length;i++){if(args[i]=="--models-dir")store=args[++i];else if(args[i]=="--model")tags.Add(args[++i]);}
        if(args.Contains("--dry-run")) {
            object[] planned=mode=="empty-plan"?new object[0]:tags.Select(t=>(object)new Dictionary<string,object>{{"model",t},{"eligible",mode!="ineligible"}}).ToArray();
            Console.WriteLine(json.Serialize(new Dictionary<string,object>{{"models",planned}}));return 0;
        }
        if(mode=="download-failure"){Console.Error.WriteLine("Synthetic download failure; no network request was made.");return 9;}
        if(!args.Contains("--install-runtime") || !args.Contains("--yes") || store==null)return 22;
        if(mode=="missing-report"){Console.WriteLine("Synthetic no-report completion.");return 0;}
        Directory.CreateDirectory(store);
        object[] installed=tags.Select(t=>(object)new Dictionary<string,object>{{"model",t},{"profile_id",Id(t)}}).ToArray();
        File.WriteAllText(Path.Combine(store,"liquid-local-install-report.json"),json.Serialize(new Dictionary<string,object>{{"installed",installed},{"failed",new object[0]},{"skipped",0},{"fixture_only",true}}),new UTF8Encoding(false));
        File.WriteAllText(Path.Combine(data,"local_models.json"),json.Serialize(new Dictionary<string,object>{{"fixture_only",true},{"profiles",tags.Select(t=>new Dictionary<string,object>{{"id",Id(t)},{"tag",t},{"model_store",store}}).ToArray()}}),new UTF8Encoding(false));
        Console.WriteLine("Synthetic model registration completed. No weights, runner, HTTP or generation requests.");return 0;
    }
}
'''


MODEL_INSTALL = r"""
[AppContext]::SetSwitch('Switch.System.IO.UseLegacyPathHandling', $false)
[AppContext]::SetSwitch('Switch.System.IO.BlockLongPaths', $false)
if ($env:LCRC_SETUP_ACTION -eq 'uninstall') { Write-Output 'Synthetic uninstall, data preserved.'; exit 0 }
$managed = Join-Path $Prefix 'share\liquid-agent'
$native = Join-Path $managed 'versions\fixture-version\runtime\native'
[IO.Directory]::CreateDirectory($native) | Out-Null
[IO.File]::Copy((Join-Path $PSScriptRoot 'runtime\native\liquid-agent.exe'), (Join-Path $native 'liquid-agent.exe'), $true)
[IO.File]::WriteAllText((Join-Path $managed 'current-version.txt'), 'fixture-version')
$launch = @'
$proof = @{args=@($args); temp=$env:TEMP; tmp=$env:TMP; tmpdir=$env:TMPDIR; cwd=[Environment]::CurrentDirectory}
$proofDirectory = Join-Path (Get-Location).Path 'tasks'
[IO.Directory]::CreateDirectory($proofDirectory) | Out-Null
[IO.File]::WriteAllText((Join-Path $proofDirectory 'fixture-launch-proof.json'), ($proof | ConvertTo-Json -Compress))
Write-Output 'Synthetic fixture launch; no application server, HTTP, weights or generation.'
exit 0
'@
[IO.File]::WriteAllText((Join-Path $managed 'launch.ps1'), $launch)
exit 0
"""


@pytest.fixture(scope="module")
def model_fixture(builder, tmp_path_factory):
    root = tmp_path_factory.mktemp("windows-setup-models")
    d_only(root)
    source = root / "fake-model-native.cs"
    source.write_text(FAKE_MODEL_NATIVE, encoding="utf-8-sig")
    executable = root / "fake-model-native.exe"
    command = [str(CSC), "/nologo", "/target:exe", "/platform:x64", "/out:" + str(executable),
               "/reference:" + str(CSC.parent / "System.Web.Extensions.dll"), str(source)]
    compiled = subprocess.run(command, env=environment(root / "compiler-temp"), capture_output=True, timeout=60)
    (root / "compiler.stdout.bin").write_bytes(compiled.stdout)
    (root / "compiler.stderr.bin").write_bytes(compiled.stderr)
    assert compiled.returncode == 0, compiled.stdout + compiled.stderr
    return compile_fixture(builder, root / "setup", MODEL_INSTALL, ((KIT + "/runtime/native/liquid-agent.exe", executable.read_bytes()),))


def install_models(executable: Path, parent: Path, tmp_path: Path, mode: str = "success", shortcut: bool = False):
    env = environment(tmp_path / "temp")
    env["LCRC_SETUP_FIXTURE_MODEL_MODE"] = mode
    arguments = [str(executable), "--install", str(parent), "--no-path", "--model", MODEL_TAGS[0]]
    if shortcut:
        arguments.append("--shortcut")
    return subprocess.run(arguments, env=env, capture_output=True, timeout=60)


def cloud_sentinel(parent: Path) -> tuple[Path, str]:
    data = parent / "LIQUID-Agent-Data"
    data.mkdir(parents=True)
    sentinel = data / "cloud-default-sentinel.json"
    sentinel.write_text('{"default_model":"gpt-6-luna","fixture_only":true}\n')
    return sentinel, digest(sentinel)


def inspect_fixture_shortcut(link: Path, scratch: Path) -> dict:
    env = environment(scratch)
    env["LCRC_SETUP_FIXTURE_SHORTCUT"] = str(link)
    script = """$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);
$shell=New-Object -ComObject WScript.Shell;$link=$shell.CreateShortcut($env:LCRC_SETUP_FIXTURE_SHORTCUT);
try{@{target=$link.TargetPath;arguments=$link.Arguments;directory=$link.WorkingDirectory;window=$link.WindowStyle;icon=$link.IconLocation}|ConvertTo-Json -Compress}
finally{[Runtime.InteropServices.Marshal]::FinalReleaseComObject($link)|Out-Null;[Runtime.InteropServices.Marshal]::FinalReleaseComObject($shell)|Out-Null}
"""
    command = [str(Path(os.environ["WINDIR"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"), "-NoProfile", "-NonInteractive",
               "-EncodedCommand", base64.b64encode(script.encode("utf-16le")).decode("ascii")]
    result = subprocess.run(command, env=env, capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.decode("utf-8-sig"))


def launch_fixture_shortcut(link: Path, scratch: Path) -> subprocess.CompletedProcess:
    observed = inspect_fixture_shortcut(link, scratch / "inspect")
    # The fixture's original launch.ps1 writes JSON proof then exits. It cannot
    # run a product/native server, request a provider API or download a model.
    command = subprocess.list2cmdline([observed["target"]]) + " " + observed["arguments"]
    return subprocess.run(command, executable=observed["target"], cwd=observed["directory"],
                          env=environment(scratch / "child"), capture_output=True, timeout=60)


def fixture_launch_proof(link: Path, scratch: Path) -> dict:
    proof_path = link.parent.parent / "LIQUID-Agent-Data/tasks/fixture-launch-proof.json"
    if proof_path.exists():
        assert proof_path.is_file() and not proof_path.stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
        proof_path.unlink()
    result = launch_fixture_shortcut(link, scratch)
    assert result.returncode == 0, result.stderr
    assert b"Synthetic fixture launch; no application server" in result.stdout
    proof = json.loads(proof_path.read_text(encoding="utf-8-sig"))
    assert len(proof["args"]) == 3 and proof["args"][:2] == ["web", "--port"]
    assert 1 <= int(proof["args"][2]) <= 65535 and int(proof["args"][2]) != 8765
    assert proof["temp"] == proof["tmp"] == proof["tmpdir"] == str(link.parent.parent / "LIQUID-Agent-Temp")
    return proof


def test_sequential_harmless_launches_reuse_the_saved_automatic_primary_origin(model_fixture, tmp_path):
    executable, _, _ = model_fixture
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    assert run(executable, ["--install", str(parent), "--no-path", "--shortcut"], tmp_path / "temp").returncode == 0
    link = parent / "LIQUID-Agent/LIQUID-Agent.lnk"
    first = fixture_launch_proof(link, tmp_path / "first-launch")
    state = parent / "LIQUID-Agent-Data/tasks/.liquid-agent-web-port.json"
    assert state.is_file()
    state_hash, state_identity = digest(state), state.stat().st_ino
    second = fixture_launch_proof(link, tmp_path / "second-launch")
    assert second["args"][2] == first["args"][2]
    assert digest(state) == state_hash and state.stat().st_ino == state_identity
    assert digest(sentinel) == before


def test_occupied_primary_uses_a_safe_temporary_port_then_reuses_unchanged_primary(model_fixture, tmp_path):
    executable, _, _ = model_fixture
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    assert run(executable, ["--install", str(parent), "--no-path", "--shortcut"], tmp_path / "temp").returncode == 0
    link = parent / "LIQUID-Agent/LIQUID-Agent.lnk"
    first = fixture_launch_proof(link, tmp_path / "first-launch")
    primary = int(first["args"][2])
    state = parent / "LIQUID-Agent-Data/tasks/.liquid-agent-web-port.json"
    state_hash, state_identity = digest(state), state.stat().st_ino
    # An exclusive bound socket proves occupancy without listening, accepting
    # connections, launching an application or serving any HTTP/data.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
        occupied.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        occupied.bind(("127.0.0.1", primary))
        fallback = fixture_launch_proof(link, tmp_path / "occupied-launch")
        assert int(fallback["args"][2]) != primary
        assert digest(state) == state_hash and state.stat().st_ino == state_identity
    returned = fixture_launch_proof(link, tmp_path / "returned-launch")
    assert int(returned["args"][2]) == primary
    assert digest(state) == state_hash and state.stat().st_ino == state_identity
    assert digest(sentinel) == before


def test_first_adapter_launch_preserves_genuinely_fresh_native_storage_validation(model_fixture, tmp_path):
    executable, _, _ = model_fixture
    parent = tmp_path / "fresh selected parent"
    assert not parent.exists()
    assert run(executable, ["--install", str(parent), "--no-path", "--shortcut"], tmp_path / "temp").returncode == 0
    data = parent / "LIQUID-Agent-Data"
    marker = data / ".liquid-agent-user-data.json"
    # The wrapper creates only its empty models directory before a first launch;
    # no native initialization marker, sentinel or preexisting app state is used.
    assert {path.name for path in data.iterdir()} == {"models"}
    assert not list((data / "models").iterdir()) and not marker.exists()
    sys.path.insert(0, str(ROOT / "src"))
    try:
        packaged = importlib.import_module("liquidbiopsy_agent.packaged")
    finally:
        sys.path.pop(0)
    assert Path(packaged.__file__).resolve() == ROOT / "src/liquidbiopsy_agent/packaged.py"
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("LIQUID_AGENT_RESOURCE_ROOT", str(parent / "LIQUID-Agent/share/liquid-agent/versions/fixture-version/runtime"))
        # Exercise the real unchanged native entry-point validator; its allowlist
        # is not copied or mocked. Actual native initialization has separate full
        # acceptance with the frozen distribution, instead of this synthetic kit.
        assert packaged._validate_user_data_directory(str(data)) == data.resolve()
        proof = fixture_launch_proof(parent / "LIQUID-Agent/LIQUID-Agent.lnk", tmp_path / "first-launch")
        state = data / "tasks/.liquid-agent-web-port.json"
        assert state.is_file() and not (data / ".liquid-agent-web-port.json").exists()
        assert {path.name for path in data.iterdir()} == {"models", "tasks"} and not marker.exists()
        assert packaged._validate_user_data_directory(str(data)) == data.resolve()
        second = fixture_launch_proof(parent / "LIQUID-Agent/LIQUID-Agent.lnk", tmp_path / "second-launch")
        assert second["args"][2] == proof["args"][2]
        # The formerly emitted root-level state remains an unknown entry on a
        # genuine first run, and the validator must refuse without adopting it.
        incompatible = data / ".liquid-agent-web-port.json"
        incompatible.write_bytes(state.read_bytes())
        checksum = digest(incompatible)
        with pytest.raises(ValueError, match="unexpected entries"):
            packaged._validate_user_data_directory(str(data))
        assert digest(incompatible) == checksum and not marker.exists()


@pytest.mark.parametrize("kind", ["file", "junction"])
def test_unsafe_tasks_path_is_preserved_and_refuses_first_port_state_creation(model_fixture, tmp_path, kind):
    executable, _, _ = model_fixture
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    assert run(executable, ["--install", str(parent), "--no-path", "--shortcut"], tmp_path / "temp").returncode == 0
    tasks = parent / "LIQUID-Agent-Data/tasks"
    if kind == "file":
        tasks.write_bytes(b"Existing user's tasks file must survive.\n")
        checksum = digest(tasks)
        assert_state_refuses_harmless_launch(parent, tmp_path / "unsafe-tasks-launch")
        assert digest(tasks) == checksum
    else:
        external = tmp_path / "external-task-data"
        external.mkdir()
        outside = external / "existing-data.txt"
        outside.write_bytes(b"External junction target remains untouched.\n")
        checksum = digest(outside)
        sys.path.insert(0, str(ROOT / "scripts/release"))
        try:
            from fixture_paths import directory_link, remove_directory_link
        finally:
            sys.path.pop(0)
        with pytest.MonkeyPatch.context() as patch:
            for name, value in environment(tmp_path / "junction-temp").items():
                patch.setenv(name, value)
            directory_link(tasks, external)
        try:
            assert tasks.is_junction()
            assert_state_refuses_harmless_launch(parent, tmp_path / "unsafe-tasks-launch")
            assert tasks.is_junction() and digest(outside) == checksum
            assert {path.name for path in external.iterdir()} == {outside.name}
        finally:
            remove_directory_link(tasks)
    assert digest(sentinel) == before


def assert_state_refuses_harmless_launch(parent: Path, scratch: Path) -> None:
    prefix, data = parent / "LIQUID-Agent", parent / "LIQUID-Agent-Data"
    proof = data / "tasks/fixture-launch-proof.json"
    if proof.exists():
        assert proof.is_file()
        proof.unlink()
    receipt = prefix / ".liquid-agent-setup-shortcut.json"
    metadata = json.loads(receipt.read_text(encoding="utf-8-sig"))
    protected = [receipt, Path(metadata["path"]), Path(metadata["adapter_path"]), Path(metadata["icon_path"])]
    before = {path: (digest(path), path.stat().st_ino) for path in protected}
    result = launch_fixture_shortcut(prefix / "LIQUID-Agent.lnk", scratch)
    assert result.returncode != 0, result.stdout + result.stderr
    assert not proof.exists(), "Rejected state still dispatched the fixture launch.ps1"
    assert before == {path: (digest(path), path.stat().st_ino) for path in protected}


@pytest.mark.parametrize("change", ["malformed", "wrong-owner", "wrong-data", "extra-field",
                                  "reserved-port", "zero-port", "string-port", "missing-field"])
def test_malformed_or_changed_port_state_is_preserved_and_refuses_launch(model_fixture, tmp_path, change):
    executable, _, _ = model_fixture
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    assert run(executable, ["--install", str(parent), "--no-path", "--shortcut"], tmp_path / "temp").returncode == 0
    data = parent / "LIQUID-Agent-Data"
    state = data / "tasks/.liquid-agent-web-port.json"
    state.parent.mkdir()
    value = {"schema_version": 1, "product": "ai.lcrc.liquid-agent.web-port", "data_directory": str(data), "port": 51327}
    if change == "wrong-owner":
        value["product"] = "existing-user-port-preference"
    elif change == "wrong-data":
        value["data_directory"] = str(tmp_path / "external-user-data")
    elif change == "extra-field":
        value["existing_user_setting"] = True
    elif change == "reserved-port":
        value["port"] = 8765
    elif change == "zero-port":
        value["port"] = 0
    elif change == "string-port":
        value["port"] = "51327"
    elif change == "missing-field":
        del value["data_directory"]
    state.write_text("{ existing user's malformed state" if change == "malformed" else json.dumps(value), encoding="utf-8")
    state_hash, state_identity = digest(state), state.stat().st_ino
    assert_state_refuses_harmless_launch(parent, tmp_path / "rejected-launch")
    assert digest(state) == state_hash and state.stat().st_ino == state_identity
    assert digest(sentinel) == before


def test_readonly_primary_state_is_preserved_and_refuses_launch(model_fixture, tmp_path):
    executable, _, _ = model_fixture
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    assert run(executable, ["--install", str(parent), "--no-path", "--shortcut"], tmp_path / "temp").returncode == 0
    fixture_launch_proof(parent / "LIQUID-Agent/LIQUID-Agent.lnk", tmp_path / "first-launch")
    state = parent / "LIQUID-Agent-Data/tasks/.liquid-agent-web-port.json"
    state_hash, state_identity = digest(state), state.stat().st_ino
    os.chmod(state, stat.S_IREAD)
    try:
        assert state.stat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY
        assert_state_refuses_harmless_launch(parent, tmp_path / "readonly-launch")
        assert digest(state) == state_hash and state.stat().st_ino == state_identity
        assert state.stat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY
        assert digest(sentinel) == before
    finally:
        os.chmod(state, stat.S_IWRITE)


def test_reparse_port_state_preserves_its_external_target_and_refuses_launch(model_fixture, tmp_path):
    executable, _, _ = model_fixture
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    assert run(executable, ["--install", str(parent), "--no-path", "--shortcut"], tmp_path / "temp").returncode == 0
    external = tmp_path / "external-port-state"
    external.mkdir()
    outside = external / "existing-user-state.json"
    outside.write_text('{"existing_user_data":true}\n', encoding="utf-8")
    outside_hash = digest(outside)
    state = parent / "LIQUID-Agent-Data/tasks/.liquid-agent-web-port.json"
    state.parent.mkdir()
    sys.path.insert(0, str(ROOT / "scripts/release"))
    try:
        from fixture_paths import directory_link, remove_directory_link
    finally:
        sys.path.pop(0)
    with pytest.MonkeyPatch.context() as patch:
        for name, value in environment(tmp_path / "junction-temp").items():
            patch.setenv(name, value)
        directory_link(state, external)
    try:
        assert state.is_junction()
        assert_state_refuses_harmless_launch(parent, tmp_path / "junction-launch")
        assert state.is_junction() and digest(outside) == outside_hash
        assert {path.name for path in external.iterdir()} == {outside.name}
        assert digest(sentinel) == before
    finally:
        remove_directory_link(state)


def test_hardlinked_primary_state_is_preserved_and_refuses_launch(model_fixture, tmp_path):
    executable, _, _ = model_fixture
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    assert run(executable, ["--install", str(parent), "--no-path", "--shortcut"], tmp_path / "temp").returncode == 0
    fixture_launch_proof(parent / "LIQUID-Agent/LIQUID-Agent.lnk", tmp_path / "first-launch")
    state = parent / "LIQUID-Agent-Data/tasks/.liquid-agent-web-port.json"
    outside = tmp_path / "external-user-port-state.json"
    os.link(state, outside)
    try:
        state_hash, state_identity = digest(state), state.stat().st_ino
        assert state.stat().st_nlink == outside.stat().st_nlink == 2
        assert_state_refuses_harmless_launch(parent, tmp_path / "hardlink-launch")
        assert digest(state) == digest(outside) == state_hash
        assert state.stat().st_ino == outside.stat().st_ino == state_identity
        assert state.stat().st_nlink == outside.stat().st_nlink == 2
        assert digest(sentinel) == before
    finally:
        outside.unlink()


def schema4_shortcut_fixture(parent: Path) -> tuple[Path, Path, dict]:
    receipt = parent / "LIQUID-Agent/.liquid-agent-setup-shortcut.json"
    metadata = json.loads(receipt.read_text(encoding="utf-8-sig"))
    adapter = Path(metadata["adapter_path"])
    literal = lambda value: "'" + str(value).replace("'", "''") + "'"
    # This is the actual prior schema4 adapter protocol: it chooses a fresh
    # ephemeral port each invocation and never persists a primary origin.
    legacy = (
        "$ErrorActionPreference='Stop'\r\n$env:TEMP=" + literal(parent / "LIQUID-Agent-Temp") +
        "\r\n$env:TMP=$env:TEMP\r\n$env:TMPDIR=$env:TEMP\r\n"
        "do {\r\n  $listener=[Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,0)\r\n"
        "  try { $listener.Server.ExclusiveAddressUse=$true; $listener.Start(); $port=$listener.LocalEndpoint.Port }\r\n"
        "  finally { $listener.Stop() }\r\n} while ($port -eq 8765)\r\n& " +
        literal(parent / "LIQUID-Agent/share/liquid-agent/launch.ps1") + " web --port $port\r\nexit $LASTEXITCODE\r\n"
    )
    adapter.write_bytes(b"\xef\xbb\xbf" + legacy.encode("utf-8"))
    metadata["schema_version"] = 4
    metadata["port_mode"] = "automatic"
    metadata["adapter_sha256"] = digest(adapter)
    receipt.write_text(json.dumps(metadata), encoding="utf-8")
    return receipt, adapter, metadata


def test_verified_schema4_shortcut_migrates_to_stable_primary_and_preserves_existing_port_and_data(model_fixture, tmp_path):
    executable, _, _ = model_fixture
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    arguments = ["--install", str(parent), "--no-path", "--shortcut"]
    assert run(executable, arguments, tmp_path / "temp").returncode == 0
    link = parent / "LIQUID-Agent/LIQUID-Agent.lnk"
    initial = fixture_launch_proof(link, tmp_path / "initial-launch")
    state = parent / "LIQUID-Agent-Data/tasks/.liquid-agent-web-port.json"
    state_hash, state_identity = digest(state), state.stat().st_ino
    receipt, adapter, legacy = schema4_shortcut_fixture(parent)
    assert run(executable, arguments, tmp_path / "temp").returncode == 0
    migrated = json.loads(receipt.read_text(encoding="utf-8-sig"))
    assert migrated["schema_version"] == 5 and migrated["port_mode"] == "automatic"
    assert migrated["adapter_sha256"] == digest(adapter) != legacy["adapter_sha256"]
    assert migrated["sha256"] == digest(link)
    assert migrated["icon_sha256"] == legacy["icon_sha256"] == digest(Path(migrated["icon_path"]))
    restored = fixture_launch_proof(link, tmp_path / "migrated-launch")
    assert restored["args"][2] == initial["args"][2]
    assert digest(state) == state_hash and state.stat().st_ino == state_identity
    assert digest(sentinel) == before


def test_edited_schema4_adapter_refuses_migration_before_refreshing_owned_files(model_fixture, tmp_path):
    executable, _, _ = model_fixture
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    arguments = ["--install", str(parent), "--no-path", "--shortcut"]
    assert run(executable, arguments, tmp_path / "temp").returncode == 0
    receipt, adapter, legacy = schema4_shortcut_fixture(parent)
    adapter.write_bytes(adapter.read_bytes() + b"\n# Existing user's edited legacy launch script.\n")
    protected = [receipt, adapter, Path(legacy["path"]), Path(legacy["icon_path"])]
    hashes = {path: digest(path) for path in protected}
    assert run(executable, arguments, tmp_path / "temp").returncode == 1
    assert hashes == {path: digest(path) for path in protected}
    assert json.loads(receipt.read_text(encoding="utf-8-sig"))["schema_version"] == 4
    assert digest(sentinel) == before


def test_model_manager_receives_selected_data_temp_and_models_directory_and_registers_profile(model_fixture, tmp_path):
    executable, _, _ = model_fixture
    parent = tmp_path / "model selected folder"
    sentinel, before = cloud_sentinel(parent)
    result = install_models(executable, parent, tmp_path)
    assert result.returncode == 0, result.stderr
    data, temp = parent / "LIQUID-Agent-Data", parent / "LIQUID-Agent-Temp"
    store = data / "models/ollama"
    calls = [json.loads(line) for line in (data / "fixture-native-calls.jsonl").read_text(encoding="utf-8-sig").splitlines()]
    assert len(calls) == 3
    assert calls[0]["args"] == ["local-models", "list"]
    assert calls[1]["args"] == ["local-models", "setup", "--models-dir", str(store), "--model", MODEL_TAGS[0], "--dry-run"]
    assert calls[2]["args"] == ["local-models", "setup", "--models-dir", str(store), "--model", MODEL_TAGS[0], "--install-runtime", "--yes"]
    for item in calls:
        assert item["data"] == item["cwd"] == str(data)
        assert item["temp"] == item["tmp"] == item["tmpdir"] == str(temp)
        assert item["packaged"] == "1"
        assert Path(item["resources"]).is_relative_to(parent / "LIQUID-Agent")
    model_config = json.loads((data / "local_models.json").read_text(encoding="utf-8-sig"))
    assert model_config["fixture_only"] is True
    assert model_config["profiles"][0]["tag"] == MODEL_TAGS[0]
    assert model_config["profiles"][0]["model_store"] == str(store)
    assert digest(sentinel) == before
    assert not [item for item in temp.glob("setup-*") if item.is_dir()]


@pytest.mark.parametrize("mode", ["ineligible", "missing-report", "download-failure", "incompatible", "empty-plan"])
def test_model_provision_failure_is_reported_and_does_not_change_existing_model_or_cloud_configuration(model_fixture, tmp_path, mode):
    executable, _, _ = model_fixture
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    existing = parent / "LIQUID-Agent-Data/local_models.json"
    existing.write_text('{"fixture_only":true,"profiles":[{"id":"existing-user-profile"}]}\n')
    original = digest(existing)
    result = install_models(executable, parent, tmp_path, mode)
    assert result.returncode == 1, result.stderr
    assert digest(existing) == original and digest(sentinel) == before
    calls = [json.loads(line) for line in (existing.parent / "fixture-native-calls.jsonl").read_text(encoding="utf-8-sig").splitlines()]
    assert len(calls) == (1 if mode == "incompatible" else 2 if mode in {"ineligible", "empty-plan"} else 3)
    assert not (existing.parent / "models/ollama/liquid-local-install-report.json").exists()
    temp = parent / "LIQUID-Agent-Temp"
    assert not [item for item in temp.glob("setup-*") if item.is_dir()]
    assert "Setup result: failed" in next(temp.glob("setup-log-*.txt")).read_text(encoding="utf-8-sig")


def test_existing_selected_profile_is_preserved_without_plan_or_download(model_fixture, tmp_path):
    executable, _, _ = model_fixture
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    existing = parent / "LIQUID-Agent-Data/local_models.json"
    existing.write_text('{"fixture_only":true,"profiles":[{"id":"local-' + hashlib.sha256(MODEL_TAGS[0].encode()).hexdigest()[:12] + '"}]}\n')
    original = digest(existing)
    assert install_models(executable, parent, tmp_path, "existing").returncode == 0
    calls = [json.loads(line) for line in (existing.parent / "fixture-native-calls.jsonl").read_text(encoding="utf-8-sig").splitlines()]
    assert len(calls) == 1 and calls[0]["args"] == ["local-models", "list"]
    assert digest(existing) == original and digest(sentinel) == before
    assert not (existing.parent / "models/ollama/liquid-local-install-report.json").exists()


def test_real_windows_shortcut_creation_and_owned_removal_preserve_data(model_fixture, tmp_path):
    executable, _, _ = model_fixture
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    result = run(executable, ["--install", str(parent), "--no-path", "--shortcut"], tmp_path / "temp")
    assert result.returncode == 0, result.stderr
    link = parent / "LIQUID-Agent/LIQUID-Agent.lnk"
    receipt = parent / "LIQUID-Agent/.liquid-agent-setup-shortcut.json"
    assert link.read_bytes()[:8] == b"L\x00\x00\x00\x01\x14\x02\x00"
    metadata = json.loads(receipt.read_text(encoding="utf-8-sig"))
    assert metadata["path"] == str(link) and metadata["sha256"] == digest(link)
    adapter = Path(metadata["adapter_path"])
    assert metadata["adapter_sha256"] == digest(adapter)
    icon = Path(metadata["icon_path"])
    assert icon.read_bytes()[:4] == b"\x00\x00\x01\x00" and struct.unpack_from("<H", icon.read_bytes(), 4)[0] > 0
    assert metadata["icon_sha256"] == digest(icon)
    assert run(executable, ["--uninstall", str(parent), "--no-path"], tmp_path / "temp").returncode == 0
    assert not link.exists() and not receipt.exists() and not adapter.exists() and not icon.exists()
    assert digest(sentinel) == before


def test_edited_user_shortcut_is_preserved_and_maintenance_reports_failure(model_fixture, tmp_path):
    executable, _, _ = model_fixture
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    assert run(executable, ["--install", str(parent), "--no-path", "--shortcut"], tmp_path / "temp").returncode == 0
    link = parent / "LIQUID-Agent/LIQUID-Agent.lnk"
    receipt = parent / "LIQUID-Agent/.liquid-agent-setup-shortcut.json"
    link.write_bytes(link.read_bytes() + b"User edited shortcut fixture.\n")
    changed = digest(link)
    assert run(executable, ["--uninstall", str(parent), "--no-path"], tmp_path / "temp").returncode == 1
    assert digest(link) == changed and receipt.exists()
    assert digest(sentinel) == before


@pytest.mark.parametrize("folder", ["selected folder with spaces", "selected ' literal $ and ` directory", "selected 中文目录 with spaces"])
def test_shortcut_embeds_selected_temp_and_data_without_launching_or_interpreting_folder_text(model_fixture, tmp_path, folder):
    executable, _, _ = model_fixture
    parent = tmp_path / folder
    sentinel, before = cloud_sentinel(parent)
    assert run(executable, ["--install", str(parent), "--no-path", "--shortcut"], tmp_path / "temp").returncode == 0
    link = parent / "LIQUID-Agent/LIQUID-Agent.lnk"
    env = environment(tmp_path / "inspection-temp")
    env["LCRC_SETUP_FIXTURE_SHORTCUT"] = str(link)
    # WScript loads the link for inspection; this never saves or launches it.
    script = """$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);
$shell=New-Object -ComObject WScript.Shell;$link=$shell.CreateShortcut($env:LCRC_SETUP_FIXTURE_SHORTCUT);
try{@{target=$link.TargetPath;arguments=$link.Arguments;directory=$link.WorkingDirectory;window=$link.WindowStyle;icon=$link.IconLocation}|ConvertTo-Json -Compress}
finally{[Runtime.InteropServices.Marshal]::FinalReleaseComObject($link)|Out-Null;[Runtime.InteropServices.Marshal]::FinalReleaseComObject($shell)|Out-Null}
"""
    command = [str(Path(os.environ["WINDIR"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"), "-NoProfile", "-NonInteractive",
               "-EncodedCommand", base64.b64encode(script.encode("utf-16le")).decode("ascii")]
    result = subprocess.run(command, env=env, capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr
    observed = json.loads(result.stdout.decode("utf-8-sig"))
    assert observed["target"].lower().endswith(r"\system32\windowspowershell\v1.0\powershell.exe")
    assert observed["directory"] == str(parent / "LIQUID-Agent-Data")
    assert observed["window"] == 7
    metadata = json.loads((parent / "LIQUID-Agent/.liquid-agent-setup-shortcut.json").read_text(encoding="utf-8-sig"))
    adapter = Path(metadata["adapter_path"])
    assert adapter.parent == parent / "LIQUID-Agent"
    assert metadata["adapter_sha256"] == digest(adapter)
    icon = Path(metadata["icon_path"])
    assert metadata["icon_sha256"] == digest(icon)
    assert observed["icon"].endswith(",0") and observed["icon"][:-2].strip('"') == str(icon)
    expected = subprocess.list2cmdline(["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(adapter)])
    assert observed["arguments"] == expected
    assert len(observed["arguments"]) < 1023
    bootstrap = adapter.read_text(encoding="utf-8-sig")
    assert str(parent / "LIQUID-Agent-Temp").replace("'", "''") in bootstrap
    assert all(name in bootstrap for name in ("TEMP", "TMP", "TMPDIR"))
    assert metadata["port_mode"] == "automatic"
    # Execute the exact read-back command line. The embedded fixture launch.ps1
    # only writes this proof; it cannot start an HTTP service or model runner.
    command = subprocess.list2cmdline([observed["target"]]) + " " + observed["arguments"]
    for _ in range(2):
        launched = subprocess.run(command, executable=observed["target"], cwd=observed["directory"], env=env,
                                  capture_output=True, timeout=60)
        assert launched.returncode == 0, launched.stderr
        proof = json.loads((parent / "LIQUID-Agent-Data/tasks/fixture-launch-proof.json").read_text(encoding="utf-8-sig"))
        assert proof["args"][:2] == ["web", "--port"]
        port = int(proof["args"][2])
        assert 1 <= port <= 65535 and port != 8765
        assert proof["temp"] == proof["tmp"] == proof["tmpdir"] == str(parent / "LIQUID-Agent-Temp")
    assert digest(sentinel) == before


@pytest.mark.parametrize("option", ["0", "51327", None])
def test_removed_installer_web_port_option_is_rejected_before_creating_installation_parent(setup_fixture, tmp_path, option):
    executable, _, _ = setup_fixture
    parent = tmp_path / "parent not created"
    args = ["--install", str(parent), "--no-path", "--web-port"]
    if option is not None:
        args.append(option)
    assert run(executable, args, tmp_path / "temp").returncode == 1
    assert not parent.exists()


def test_reinstall_preserves_unchanged_owned_automatic_launch_adapter_icon_and_data(model_fixture, tmp_path):
    executable, _, _ = model_fixture
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    args = ["--install", str(parent), "--no-path", "--shortcut"]
    assert run(executable, args, tmp_path / "temp").returncode == 0
    receipt = parent / "LIQUID-Agent/.liquid-agent-setup-shortcut.json"
    initial = json.loads(receipt.read_text(encoding="utf-8-sig"))
    assert initial["port_mode"] == "automatic"
    assert run(executable, args, tmp_path / "temp").returncode == 0
    changed = json.loads(receipt.read_text(encoding="utf-8-sig"))
    assert changed["port_mode"] == "automatic"
    assert changed["sha256"] == digest(Path(changed["path"]))
    assert changed["adapter_sha256"] == digest(Path(changed["adapter_path"]))
    assert changed["adapter_sha256"] == initial["adapter_sha256"]
    assert changed["icon_sha256"] == initial["icon_sha256"] == digest(Path(changed["icon_path"]))
    assert digest(sentinel) == before


def test_edited_launch_adapter_is_preserved_before_any_owned_shortcut_removal(model_fixture, tmp_path):
    executable, _, _ = model_fixture
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    assert run(executable, ["--install", str(parent), "--no-path", "--shortcut"], tmp_path / "temp").returncode == 0
    link = parent / "LIQUID-Agent/LIQUID-Agent.lnk"
    receipt = parent / "LIQUID-Agent/.liquid-agent-setup-shortcut.json"
    metadata = json.loads(receipt.read_text(encoding="utf-8-sig"))
    adapter = Path(metadata["adapter_path"])
    original_link = digest(link)
    adapter.write_bytes(adapter.read_bytes() + b"\n# Existing user's edited adapter.\n")
    edited = digest(adapter)
    assert run(executable, ["--uninstall", str(parent), "--no-path"], tmp_path / "temp").returncode == 1
    assert digest(adapter) == edited and digest(link) == original_link and receipt.exists()
    assert digest(sentinel) == before


def test_edited_brand_icon_is_preserved_before_any_owned_shortcut_removal(model_fixture, tmp_path):
    executable, _, _ = model_fixture
    parent = tmp_path / "selected-parent"
    sentinel, before = cloud_sentinel(parent)
    assert run(executable, ["--install", str(parent), "--no-path", "--shortcut"], tmp_path / "temp").returncode == 0
    link = parent / "LIQUID-Agent/LIQUID-Agent.lnk"
    receipt = parent / "LIQUID-Agent/.liquid-agent-setup-shortcut.json"
    metadata = json.loads(receipt.read_text(encoding="utf-8-sig"))
    adapter, icon = Path(metadata["adapter_path"]), Path(metadata["icon_path"])
    original_link, original_adapter = digest(link), digest(adapter)
    icon.write_bytes(icon.read_bytes() + b"Existing user's edited icon fixture.\n")
    edited = digest(icon)
    assert run(executable, ["--uninstall", str(parent), "--no-path"], tmp_path / "temp").returncode == 1
    assert digest(icon) == edited and digest(link) == original_link and digest(adapter) == original_adapter and receipt.exists()
    assert digest(sentinel) == before


@pytest.mark.parametrize("winerror", [5, 32, 33])
def test_expected_creation_denial_retries_only_unchanged_fresh_launcher(builder, tmp_path, monkeypatch, winerror):
    actual_run = subprocess.run
    attempts = []
    def transient(command, *args, **kwargs):
        if command[-1] == "--verify":
            attempts.append(command)
            if len(attempts) == 1:
                raise ctypes.WinError(winerror)
        return actual_run(command, *args, **kwargs)
    monkeypatch.setattr(builder.subprocess, "run", transient)
    executable, _, metadata = compile_fixture(builder, tmp_path / "fixture", SUCCESS)
    recorded = json.loads((executable.parent / "verify-attempts.json").read_text(encoding="utf-8-sig"))
    assert len(attempts) == len(recorded) == 2
    assert recorded[0]["winerror"] == winerror and recorded[1]["exit_code"] == 0
    assert all(item["sha256"] == digest(executable) for item in recorded)
    assert metadata["verify_attempts"] == recorded


def test_unexpected_creation_error_is_preserved_without_retry(builder, tmp_path, monkeypatch):
    actual_run = subprocess.run
    attempts = []
    def refusal(command, *args, **kwargs):
        if command[-1] == "--verify":
            attempts.append(command)
            raise ctypes.WinError(2)
        return actual_run(command, *args, **kwargs)
    monkeypatch.setattr(builder.subprocess, "run", refusal)
    with pytest.raises(OSError) as caught:
        compile_fixture(builder, tmp_path / "fixture", SUCCESS)
    assert caught.value.winerror == 2 and len(attempts) == 1
    compiled = tmp_path / "fixture/compiled"
    assert json.loads((compiled / "verify-attempts.json").read_text(encoding="utf-8-sig"))[0]["winerror"] == 2
    assert not (compiled / "setup-build.json").exists()


def test_same_size_and_restored_mtime_executable_change_blocks_retry(builder, tmp_path, monkeypatch):
    actual_run = subprocess.run
    attempts = []
    def tampered(command, *args, **kwargs):
        if command[-1] == "--verify":
            attempts.append(command)
            path = Path(command[0])
            before = path.stat()
            contents = bytearray(path.read_bytes())
            contents[-25] ^= 1
            path.write_bytes(contents)
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
            raise ctypes.WinError(5)
        return actual_run(command, *args, **kwargs)
    monkeypatch.setattr(builder.subprocess, "run", tampered)
    with pytest.raises(ValueError, match="Fresh setup changed"):
        compile_fixture(builder, tmp_path / "fixture", SUCCESS)
    assert len(attempts) == 1
    path = Path(attempts[0][0])
    recorded = json.loads((path.parent / "verify-attempts.json").read_text(encoding="utf-8-sig"))
    assert len(recorded) == 1 and recorded[0]["sha256"] != digest(path)
    assert not (path.parent / "setup-build.json").exists()
