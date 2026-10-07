"""Actual Windows installer subprocess fixtures, with harmless native executables.

Use an exclusive ``--basetemp`` on D:.  No fixture serves HTTP, downloads weights,
contacts an LLM, creates shortcuts, or changes PATH.  Both update releases are
synthetic fixtures; acceptance of the genuine shipped native payload is separate.
"""

from __future__ import annotations

import ctypes
import hashlib
import importlib
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import time
import zipfile

import pytest


ROOT = Path(__file__).resolve().parents[1]
CSC = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
KIT = "fixture-portable-kit"
MODELS = ("qwen3.5:4b", "qwen3.5:9b", "qwen3.8:27b", "muse-glimmer:30b-q4_K_M")
REAL_LICENSE_PATH = "third-party-licenses/CPython-native/STATIC-RUST-wasi-0.11.0+wasi-snapshot-preview1-LICENSE-Apache-2.0_WITH_LLVM-exception.txt"
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Real .NET Framework Windows subprocess fixtures")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def d_only(path: Path) -> None:
    if path.drive.casefold() != "d:":
        pytest.fail("Use an exclusive --basetemp on D: for all installer fixtures")


def environment(scratch: Path, **extra: str) -> dict[str, str]:
    d_only(scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    return dict(os.environ, TEMP=str(scratch), TMP=str(scratch), TMPDIR=str(scratch),
                PYTHONDONTWRITEBYTECODE="1", **extra)


def snapshot(root: Path) -> dict[str, tuple]:
    if not root.exists():
        return {}
    return {str(p.relative_to(root)): (p.is_dir(), p.stat().st_dev, p.stat().st_ino,
                                     0 if p.is_dir() else p.stat().st_size,
                                     None if p.is_dir() else sha(p))
            for p in root.rglob("*")}


def application_snapshot(root: Path) -> dict[str, tuple]:
    """Private nested storage belongs to the user, not the application ledger."""
    return {name: row for name, row in snapshot(root).items()
            if Path(name).parts[0].casefold() not in {"data", "temp", ".liquid-agent-storage.json"}}


def registry_environment() -> dict:
    import winreg
    values = {}
    for label, hive, path in (
        ("user", winreg.HKEY_CURRENT_USER, "Environment"),
        ("machine", winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
    ):
        with winreg.OpenKey(hive, path) as key:
            for index in range(winreg.QueryInfoKey(key)[1]):
                name, value, kind = winreg.EnumValue(key, index)
                # Secrets are only hashed in memory, never logged or copied to fixture files.
                values[label, name] = (kind, hashlib.sha256(repr(value).encode()).hexdigest())
    return values


@pytest.fixture(autouse=True)
def no_registry_mutation():
    before = registry_environment()
    yield
    assert registry_environment() == before, "A --no-path fixture changed Windows environment"


FAKE_NATIVE = r'''
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using Microsoft.Win32.SafeHandles;
class HarmlessFixture {
    const string Release="__FIXTURE_VERSION__";
    static JavaScriptSerializer Json=new JavaScriptSerializer();
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]static extern SafeFileHandle CreateFileW(string path,uint access,uint share,IntPtr security,uint mode,uint flags,IntPtr template);
    static string Id(string tag){using(SHA256 hash=SHA256.Create())return "local-"+BitConverter.ToString(hash.ComputeHash(Encoding.UTF8.GetBytes(tag))).Replace("-","").ToLowerInvariant().Substring(0,12);}
    static int Main(string[] args){
        Console.SetOut(new StreamWriter(Console.OpenStandardOutput(),new UTF8Encoding(false)){AutoFlush=true});
        string data=Environment.GetEnvironmentVariable("LIQUID_AGENT_USER_DATA_DIR"), mode=Environment.GetEnvironmentVariable("LCRC_PORTABLE_FIXTURE_MODE")??"success";
        string runtime=Environment.GetEnvironmentVariable("LIQUID_AGENT_RESOURCE_ROOT");
        if(args.Length==1 && args[0]=="--fixture-lock-stage"){
            string temp=Environment.GetEnvironmentVariable("TEMP"),marker=Environment.GetEnvironmentVariable("LCRC_PORTABLE_LOCK_MARKER");
            if(temp==null || marker==null || !temp.StartsWith("D:\\",StringComparison.OrdinalIgnoreCase))return 40;
            DateTime deadline=DateTime.UtcNow.AddSeconds(10);
            while(DateTime.UtcNow<deadline){
                string stage=Directory.GetDirectories(temp,"a-*").FirstOrDefault();
                string child=stage==null?null:Path.Combine(stage,"liquid-agent.exe");
                if(child!=null && File.Exists(child)){
                    using(SafeFileHandle hold=CreateFileW(child,0x80000000,3,IntPtr.Zero,3,0x02200000,IntPtr.Zero)){
                        if(hold.IsInvalid)return 41;
                        File.WriteAllText(marker,"held child: "+child);
                        DateTime releaseDeadline=DateTime.UtcNow.AddSeconds(20);
                        while(DateTime.UtcNow<releaseDeadline && !File.Exists(marker+".release"))Thread.Sleep(10);
                    }
                    File.WriteAllText(marker+".finished","ordinary handle released");return 0;
                }
                Thread.Sleep(2);
            }
            return 42;
        }
        if(args.Length==1 && args[0]=="--self-check") {
            if(mode=="self-check-failure")return 31;
            Console.WriteLine(Json.Serialize(new Dictionary<string,object>{{"status","ok"},{"resource_root",runtime},{"fixture_only",true},{"release",Release}}));return 0;
        }
        if(data==null)return 20;
        Dictionary<string,object> proof=new Dictionary<string,object>{{"args",args},{"data",data},{"config",Environment.GetEnvironmentVariable("LIQUIDBIOPSY_CONFIG_DIR")},{"temp",Environment.GetEnvironmentVariable("TEMP")},{"tmp",Environment.GetEnvironmentVariable("TMP")},{"tmpdir",Environment.GetEnvironmentVariable("TMPDIR")},{"packaged",Environment.GetEnvironmentVariable("LIQUID_AGENT_PACKAGED")},{"resources",runtime},{"cwd",Environment.CurrentDirectory},{"release",Release}};
        File.AppendAllText(Path.Combine(data,"fixture-native-calls.jsonl"),Json.Serialize(proof)+"\n",new UTF8Encoding(false));
        if(args.Length==1 && args[0]=="--fixture-hold"){File.WriteAllText(Path.Combine(data,"fixture-ready"),"ready");Console.ReadLine();return 0;}
        if(args.Length<2 || args[0]!="local-models"){Console.WriteLine(Json.Serialize(proof));return 0;}
        if(args[1]=="list"){
            object[] profiles=mode=="existing"?new object[]{new Dictionary<string,object>{{"id",Id("qwen3.5:4b")},{"tag","qwen3.5:4b"}}}:new object[0];
            string config=Path.Combine(data,"local_models.json");
            if(mode!="existing" && File.Exists(config)){
                object value;Dictionary<string,object> saved=Json.Deserialize<Dictionary<string,object>>(File.ReadAllText(config));
                if(saved.TryGetValue("profiles",out value) && value is System.Collections.IList)profiles=((System.Collections.IList)value).Cast<object>().ToArray();
            }
            Dictionary<string,object> managed=new Dictionary<string,object>();
            if(mode=="incompatible")managed=new Dictionary<string,object>{{"binary","D:\\fixture-other-runtime\\ollama.exe"},{"models_dir","D:\\fixture-other-models"},{"port",11434},{"runtime_version","v0.fixture"}};
            Console.WriteLine(Json.Serialize(new Dictionary<string,object>{{"profiles",profiles},{"managed",managed}}));return 0;
        }
        string store=null;List<string> tags=new List<string>();
        for(int i=2;i<args.Length;i++){if(args[i]=="--models-dir")store=args[++i];else if(args[i]=="--model")tags.Add(args[++i]);}
        if(args.Contains("--dry-run")){
            object[] planned=mode=="empty-plan"?new object[0]:tags.Select(t=>(object)new Dictionary<string,object>{{"id",Id(t)},{"model",mode=="wrong-plan"?"wrong-fixture:tag":t},{"eligible",mode!="ineligible"}}).ToArray();
            Console.WriteLine(Json.Serialize(new Dictionary<string,object>{{"models",planned}}));return 0;
        }
        if(mode=="download-failure"){Console.Error.WriteLine("Synthetic failure; no network request");return 9;}
        if(!args.Contains("--install-runtime") || !args.Contains("--yes") || store==null)return 22;
        if(mode=="missing-report")return 0;
        Directory.CreateDirectory(store);
        object[] installed=tags.Select(t=>(object)new Dictionary<string,object>{{"model",mode=="wrong-report"?"wrong-fixture:tag":t},{"id",Id(t)}}).ToArray();
        File.WriteAllText(Path.Combine(store,"liquid-local-install-report.json"),Json.Serialize(new Dictionary<string,object>{{"installed",installed},{"failed",new object[0]},{"skipped",0},{"fixture_only",true}}),new UTF8Encoding(false));
        File.WriteAllText(Path.Combine(data,"local_models.json"),Json.Serialize(new Dictionary<string,object>{{"fixture_only",true},{"profiles",tags.Select(t=>new Dictionary<string,object>{{"id",Id(t)},{"tag",t},{"model_store",store}}).ToArray()}}),new UTF8Encoding(false));
        Console.WriteLine("Synthetic model registration; no weights, runner, HTTP or generation.");return 0;
    }
}
'''


@pytest.fixture(scope="module")
def builder():
    if not CSC.is_file():
        pytest.skip("Windows .NET Framework C# compiler unavailable")
    sys.path.insert(0, str(ROOT / "scripts/release"))
    try:
        yield importlib.import_module("build_windows_portable_setup")
    finally:
        sys.path.pop(0)


def compile_native(root: Path, version: str) -> Path:
    root.mkdir()
    source = root / "harmless-native.cs"
    source.write_text(FAKE_NATIVE.replace("__FIXTURE_VERSION__", version), encoding="utf-8-sig")
    executable = root / "harmless-native.exe"
    result = subprocess.run([str(CSC), "/nologo", "/target:exe", "/platform:x64", "/codepage:65001",
                             "/out:" + str(executable),
                             "/reference:" + str(CSC.parent / "System.Web.Extensions.dll"), str(source)],
                            env=environment(root / "compiler-temp"), capture_output=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    return executable


def archive_fixture(root: Path, native: Path, version: str, build: str,
                    extras: tuple[tuple[str | zipfile.ZipInfo, bytes], ...] = (), bad_hash: bool = False,
                    real_license: bool = False) -> Path:
    root.mkdir()
    files = {"native/liquid-agent.exe": native.read_bytes(), "fixture-runtime.txt": ("Synthetic release " + version).encode()}
    if real_license:
        files[REAL_LICENSE_PATH] = b"Synthetic fixture content. Exact path shape from the genuine Windows kit.\n"
    manifest = {"schema_version": 1, "package_id": "ai.lcrc.liquid-agent.native", "version": version,
                "platform": "windows-x64", "build_id": build,
                "files": [{"path": name, "bytes": len(body),
                           "sha256": ("0" * 64 if bad_hash else hashlib.sha256(body).hexdigest())}
                          for name, body in files.items()]}
    archive = root / "fixture.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as stream:
        if real_license:
            for directory in ("runtime/", "runtime/native/", "runtime/third-party-licenses/", "runtime/third-party-licenses/CPython-native/"):
                stream.writestr(KIT + "/" + directory, b"")
        stream.writestr(KIT + "/payload-manifest.json", json.dumps(manifest, separators=(",", ":")) + "\n")
        stream.writestr(KIT + "/launch.ps1", "# Synthetic file, never invoked by fixture or wrapper.\n")
        for name, body in files.items():
            stream.writestr(KIT + "/runtime/" + name, body)
        for name, body in extras:
            stream.writestr(name, body)
    return archive


def compile_wrapper(builder, root: Path, archive: Path, version: str) -> tuple[Path, dict]:
    with pytest.MonkeyPatch.context() as patch:
        for key, value in environment(root / "compiler-environment").items():
            patch.setenv(key, value)
        metadata = builder.compile_setup(archive, root / "compiled", version, KIT, csc=CSC)
    return Path(metadata["exe"]), metadata


@pytest.fixture(scope="module")
def releases(builder, tmp_path_factory):
    root = tmp_path_factory.mktemp("portable-native-fixtures")
    d_only(root)
    output = []
    for index, version in enumerate(("0.1.0", "0.1.1"), 1):
        release = root / version
        release.mkdir()
        native = compile_native(release / "native-build", version)
        archive = archive_fixture(release / "archive", native, version, "v" + version + "-" + str(index) * 16)
        executable, metadata = compile_wrapper(builder, release / "wrapper", archive, version)
        output.append((executable, archive, metadata, native))
    return output


def run(executable: Path, arguments: list[str], scratch: Path, mode: str = "success") -> subprocess.CompletedProcess:
    return subprocess.run([str(executable), *arguments],
                          env=environment(scratch, LCRC_PORTABLE_FIXTURE_MODE=mode),
                          capture_output=True, timeout=60)


def install(release, parent: Path, scratch: Path, mode: str = "success", models: tuple[str, ...] = ()):
    args = ["--install", str(parent), "--no-path"]
    for tag in models:
        args += ["--model", tag]
    return run(release[0], args, scratch, mode)


def seed_data(parent: Path) -> Path:
    data = parent / "LIQUID-Agent/Data"
    (data / "models").mkdir(parents=True)
    (data / "models/retained-fixture-model.bin").write_bytes(b"No model weights. Preserve this existing fixture.\n")
    (data / "llm_settings.json").write_text('{"provider":"openai","model":"gpt-6-luna","fixture_only":true}\n')
    return data


def location(tmp_path: Path, suffix: str = "") -> Path:
    # Keep genuine installer transaction paths short enough for the shipped
    # native executable. Long scientific paths have separate documented limits.
    return tmp_path.parent / ("i" + hashlib.sha256(tmp_path.name.encode()).hexdigest()[:8] + suffix)


def test_gui_pe_overlay_is_exact_verified_and_branded(releases, tmp_path):
    executable, archive, metadata, _ = releases[0]
    result = run(executable, ["--verify"], tmp_path / "scratch")
    assert result.returncode == 0, result.stderr
    image = executable.read_bytes()
    pe = struct.unpack_from("<I", image, 0x3C)[0]
    assert image[pe:pe + 4] == b"PE\0\0"
    assert struct.unpack_from("<H", image, pe + 24 + 68)[0] == 2
    assert image[-24:-8] == b"LCRCSETUPZIP0001"
    assert struct.unpack_from("<q", image, len(image) - 8)[0] == archive.stat().st_size
    assert image[-24 - archive.stat().st_size:-24] == archive.read_bytes()
    assert metadata["archive_sha256"] == sha(archive)
    assert metadata["icon_bytes"] > 0


def test_actual_hidden_form_has_install_uninstall_models_and_automatic_defaults(releases, tmp_path):
    # Instantiate the actual form without Show/Application.Run or on-screen input.
    source = tmp_path / "inspect-form.cs"
    source.write_text(r'''
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Windows.Forms;
using System.Web.Script.Serialization;
class InspectForm {
    static IEnumerable<Control> Walk(Control parent){foreach(Control c in parent.Controls){yield return c;foreach(Control child in Walk(c))yield return child;}}
    [STAThread]static int Main(string[] args){
        Console.SetOut(new StreamWriter(Console.OpenStandardOutput(),new UTF8Encoding(false)){AutoFlush=true});
        Assembly a=Assembly.LoadFile(args[0]);Type type=a.GetType("Lcrc.LiquidPortable.SetupForm",true);
        using(Form form=(Form)Activator.CreateInstance(type,BindingFlags.Instance|BindingFlags.NonPublic,null,new object[]{null},null)){
            Control[] all=Walk(form).ToArray();ComboBox operation=(ComboBox)all.Single(c=>c.Name=="Operation");
            CheckedListBox models=(CheckedListBox)all.Single(c=>c.Name=="LocalModels");
            string initial=((Button)all.Single(c=>c.Name=="StartOperation")).Text;
            string parent=((TextBox)all.Single(c=>c.Name=="InstallationParent")).Text;
            CheckBox purge=(CheckBox)all.Single(c=>c.Name=="CompleteUninstall");bool purgeInitialEnabled=purge.Enabled,purgeInitialChecked=purge.Checked;
            operation.SelectedIndex=1;
            var proof=new Dictionary<string,object>{{"title",form.Text},{"parent",parent},{"operations",operation.Items.Cast<object>().ToArray()},
                {"models",models.Items.Cast<object>().Select(x=>x.ToString()).ToArray()},{"checked",models.CheckedItems.Count},
                {"install_text",initial},{"uninstall_text",all.Single(c=>c.Name=="StartOperation").Text},{"models_enabled_uninstall",models.Enabled},
                {"checkbox_count",all.Count(c=>c is CheckBox)},{"numeric_count",all.Count(c=>c is NumericUpDown)},
                {"purge_initial_enabled",purgeInitialEnabled},{"purge_initial_checked",purgeInitialChecked},{"purge_uninstall_enabled",purge.Enabled},{"purge_text",purge.Text},{"purge_name",purge.Name},
                {"textboxes",all.Where(c=>c is TextBox).Select(c=>c.Name).ToArray()},{"buttons",all.Where(c=>c is Button).Select(c=>c.Text).ToArray()},
                {"pictures",all.OfType<PictureBox>().Select(p=>new Dictionary<string,object>{{"name",p.Name},{"image_width",p.Image.Width},{"image_height",p.Image.Height},{"box_width",p.Width},{"box_height",p.Height},{"mode",p.SizeMode.ToString()}}).ToArray()}};
            purge.Checked=true;operation.SelectedIndex=0;proof.Add("purge_checked_after_install",purge.Checked);proof.Add("purge_enabled_after_install",purge.Enabled);
            Console.WriteLine(new JavaScriptSerializer().Serialize(proof));return 0;
        }
    }
}
''', encoding="utf-8-sig")
    probe = tmp_path / "inspect-form.exe"
    result = subprocess.run([str(CSC), "/nologo", "/target:exe", "/platform:x64", "/codepage:65001", "/out:" + str(probe),
                             *["/reference:" + str(CSC.parent / name) for name in
                               ("System.Windows.Forms.dll", "System.Drawing.dll", "System.Web.Extensions.dll")], str(source)],
                            env=environment(tmp_path / "scratch"), capture_output=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    result = run(probe, [str(releases[0][0])], tmp_path / "scratch")
    assert result.returncode == 0, result.stderr
    proof = json.loads(result.stdout.decode("utf-8-sig"))
    assert proof["title"] == "LIQUID-Agent Setup" and proof["parent"] == "D:\\"
    assert proof["operations"] == ["Install", "Uninstall"]
    assert len(proof["models"]) == 4 and proof["checked"] == 0
    assert proof["install_text"] == "Install" and proof["uninstall_text"] == "Uninstall"
    assert proof["models_enabled_uninstall"] is False
    assert proof["checkbox_count"] == 1 and proof["numeric_count"] == 0
    assert proof["purge_name"] == "CompleteUninstall"
    assert proof["purge_text"] == "Completely uninstall (delete Data, Temp, models and saved settings)"
    assert proof["purge_initial_enabled"] is proof["purge_initial_checked"] is False
    assert proof["purge_uninstall_enabled"] is True
    assert proof["purge_checked_after_install"] is proof["purge_enabled_after_install"] is False
    assert proof["textboxes"] == ["InstallationParent"]
    assert set(proof["buttons"]) == {"Uninstall", "Close", "View log", "Browse…"}
    pictures = {row["name"]: row for row in proof["pictures"]}
    assert set(pictures) == {"BrandLogo", "BrandWordmark"}
    from PIL import Image
    with Image.open(ROOT / "assets/images/liquid-agent-drop-logo-v3.png") as original_logo:
        assert (pictures["BrandLogo"]["image_width"], pictures["BrandLogo"]["image_height"]) == original_logo.size
    assert (pictures["BrandWordmark"]["image_width"], pictures["BrandWordmark"]["image_height"]) == (2050, 360)
    assert all(row["mode"] == "Zoom" for row in pictures.values())


@pytest.mark.parametrize("asset,key", [("liquid-agent-drop-logo-v3.png", "logo_source_sha256"),
                                      ("liquid-agent-wordmark.png", "wordmark_source_sha256")])
def test_original_embedded_brand_images_are_pinned_and_corruption_is_refused(releases, tmp_path, asset, key):
    executable, _, metadata, _ = releases[0]
    original_sha = sha(executable)
    resource = (ROOT / "assets/images" / asset).read_bytes()
    assert metadata[key] == hashlib.sha256(resource).hexdigest()
    image = bytearray(executable.read_bytes())
    offset = image.find(resource)
    assert offset >= 0, "The original PNG bytes were not embedded in the managed PE"
    image[offset + len(resource) // 2] ^= 1
    damaged = tmp_path / "damaged-branding.exe"
    damaged.write_bytes(image)
    result = run(damaged, ["--verify"], tmp_path / "scratch")
    assert result.returncode == 1 and b"branding integrity" in result.stderr.lower()
    assert sha(executable) == original_sha


@pytest.mark.parametrize("change", ["payload", "footer", "length", "truncated"])
def test_corrupt_embedded_package_is_rejected_without_original_mutation(releases, tmp_path, change):
    executable, archive, _, _ = releases[0]
    before = sha(executable)
    image = bytearray(executable.read_bytes())
    if change == "payload":
        image[len(image) - 24 - archive.stat().st_size + 8] ^= 1
    elif change == "footer":
        image[-24] ^= 1
    elif change == "length":
        image[-8:] = struct.pack("<q", archive.stat().st_size + 1)
    else:
        del image[-1:]
    damaged = tmp_path / "damaged.exe"
    damaged.write_bytes(image)
    assert run(damaged, ["--verify"], tmp_path / "scratch").returncode == 1
    assert sha(executable) == before


@pytest.mark.parametrize("parent", ["relative", "D:relative", r"D:\fixture%name", r"D:\CON", r"D:\AUX.txt",
                                    "D:/ordinary/../escape", "D:/ordinary/./place", "D:/trailing./place", r"\\server\share\place"])
def test_invalid_parent_is_rejected_before_installation(releases, tmp_path, parent):
    assert run(releases[0][0], ["--validate-parent", parent], tmp_path / "scratch").returncode == 1


def test_valid_parent_validation_does_not_create_it(releases, tmp_path):
    parent = tmp_path / "valid-not-created"
    result = run(releases[0][0], ["--validate-parent", str(parent)], tmp_path / "scratch")
    assert result.returncode == 0
    app = parent / "LIQUID-Agent"
    assert result.stdout.decode("utf-8-sig").splitlines() == [str(app), str(app / "Temp"), str(app / "Data")]
    assert not parent.exists()


@pytest.mark.parametrize("child", ["", "LIQUID-Agent", "LIQUID-Agent/Temp", "LIQUID-Agent/Data"])
def test_linked_selected_parent_or_child_preserves_external_target(releases, tmp_path, child):
    target = tmp_path / "untouched-external-target"
    target.mkdir()
    (target / "user-sentinel.bin").write_bytes(b"Only a fixture. Do not mutate through the junction.")
    before = snapshot(target)
    parent = location(tmp_path)
    if child:
        link = parent / child
        link.parent.mkdir(parents=True)
    else:
        link = parent
    result = subprocess.run([os.environ.get("COMSPEC", r"C:\Windows\System32\cmd.exe"), "/d", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
    try:
        assert install(releases[0], parent, tmp_path / "scratch").returncode == 1
        assert snapshot(target) == before
    finally:
        assert link.is_junction() and str(link.resolve()).casefold() == str(target.resolve()).casefold()
        os.rmdir(link)


def test_install_reinstall_cli_and_uninstall_preserve_data(releases, tmp_path):
    parent = location(tmp_path, "-模型 & (ordinary)")
    data = seed_data(parent)
    before = snapshot(data)
    assert install(releases[0], parent, tmp_path / "scratch").returncode == 0
    app = parent / "LIQUID-Agent"
    prior_native = releases[0][2]["launcher_configuration"]["native_sha256"]
    assert not list(app.rglob("*.lnk")) and not list(parent.glob("*.lnk"))
    assert snapshot(data) == before
    receipt = json.loads((app / ".liquid-agent-portable.json").read_text(encoding="utf-8-sig"))
    assert receipt["native_sha256"] == sha(releases[0][3]) and receipt["path_added"] is False
    assert receipt["schema_version"] == 2 and receipt["storage_layout"] == "nested"
    assert not any(Path(row["path"]).parts[0].casefold() in {"data", "temp"} for row in receipt["entries"])
    assert install(releases[0], parent, tmp_path / "scratch").returncode == 0
    reinstalled = json.loads((app / ".liquid-agent-portable.json").read_text(encoding="utf-8-sig"))
    assert reinstalled["native_sha256"] == prior_native
    assert snapshot(data) == before
    result = run(app / "liquid-agent.exe", ["cli", "Unicode Ω", "", 'quote"arg', "D:\\tail\\"], tmp_path / "scratch")
    assert result.returncode == 0, result.stderr
    calls = [json.loads(line) for line in (data / "fixture-native-calls.jsonl").read_text(encoding="utf-8-sig").splitlines()]
    assert calls[-1]["args"] == ["cli", "Unicode Ω", "", 'quote"arg', "D:\\tail\\"]
    assert calls[-1]["data"] == str(data) and calls[-1]["config"] == str(data)
    before_uninstall = snapshot(data)
    result = run(releases[0][0], ["--uninstall", str(parent), "--no-path"], tmp_path / "scratch")
    assert result.returncode == 0, result.stderr
    assert snapshot(data) == before_uninstall and not application_snapshot(app)
    assert set(p.name for p in app.iterdir()) == {"Data", "Temp", ".liquid-agent-storage.json"}
    assert install(releases[0], parent, tmp_path / "scratch").returncode == 0
    assert snapshot(data) == before_uninstall


def test_fresh_empty_parent_installs_only_one_container_with_nested_storage(releases, tmp_path):
    parent = location(tmp_path)
    assert not parent.exists()
    result = install(releases[0], parent, tmp_path / "scratch")
    assert result.returncode == 0, result.stderr
    assert [p.name for p in parent.iterdir()] == ["LIQUID-Agent"]
    app = parent / "LIQUID-Agent"
    assert (app / "Temp").is_dir() and (app / "Data/models").is_dir()
    owner = json.loads((app / ".liquid-agent-storage.json").read_text(encoding="utf-8-sig"))
    assert owner["product"] == "ai.lcrc.liquid-agent.storage" and owner["storage_layout"] == "nested"
    assert owner["prefix_directory"] == str(app)
    assert owner["data_directory"] == str(app / "Data") and owner["temp_directory"] == str(app / "Temp")
    assert run(releases[0][0], ["--uninstall", str(parent), "--no-path", "--purge-data"], tmp_path / "scratch").returncode == 0
    assert parent.is_dir() and not app.exists()


@pytest.mark.parametrize("keep_first", [False, True])
def test_explicit_complete_uninstall_removes_application_data_temp_and_owner(releases, tmp_path, keep_first):
    parent = location(tmp_path)
    data = seed_data(parent)
    assert install(releases[0], parent, tmp_path / "scratch").returncode == 0
    app, temp = parent / "LIQUID-Agent", parent / "LIQUID-Agent/Temp"
    (temp / "user-temp-fixture.bin").write_bytes(b"Explicit complete removal includes this private entry.")
    before = snapshot(data)
    if keep_first:
        result = run(releases[0][0], ["--uninstall", str(parent), "--no-path"], tmp_path / "scratch")
        assert result.returncode == 0, result.stderr
        assert not application_snapshot(app) and snapshot(data) == before
        assert (app / ".liquid-agent-storage.json").is_file()
    result = run(releases[0][0], ["--uninstall", str(parent), "--no-path", "--purge-data"], tmp_path / "scratch")
    assert result.returncode == 0, result.stderr
    assert not app.exists() and parent.is_dir()
    assert not list(parent.iterdir())
    assert b"saved settings were deleted" in result.stdout and b"Log:" not in result.stdout


@pytest.mark.parametrize("missing", ["Data", "Temp", "both"])
def test_complete_uninstall_can_resume_missing_private_roots_after_ordinary_uninstall(releases, tmp_path, missing):
    parent = location(tmp_path)
    seed_data(parent)
    assert install(releases[0], parent, tmp_path / "scratch").returncode == 0
    app = parent / "LIQUID-Agent"
    assert run(releases[0][0], ["--uninstall", str(parent), "--no-path"], tmp_path / "scratch").returncode == 0
    preserved = []
    for name in (("Data", "Temp") if missing == "both" else (missing,)):
        moved = tmp_path / ("moved-out-" + name)
        (app / name).rename(moved)
        preserved.append((moved, snapshot(moved)))
    result = run(releases[0][0], ["--uninstall", str(parent), "--no-path", "--purge-data"], tmp_path / "scratch")
    assert result.returncode == 0, result.stderr
    assert not app.exists()
    assert all(snapshot(path) == before for path, before in preserved)


def test_complete_removal_flag_is_rejected_for_install_without_creating_anything(releases, tmp_path):
    parent = location(tmp_path)
    result = run(releases[0][0], ["--install", str(parent), "--no-path", "--purge-data"], tmp_path / "scratch")
    assert result.returncode == 1 and b"only to uninstall" in result.stderr
    assert not parent.exists()


def test_complete_uninstall_refuses_unowned_data_temp_only_container(releases, tmp_path):
    parent = location(tmp_path)
    data = seed_data(parent)
    (parent / "LIQUID-Agent/Temp").mkdir()
    before = snapshot(parent)
    result = run(releases[0][0], ["--uninstall", str(parent), "--no-path", "--purge-data"], tmp_path / "scratch")
    assert result.returncode == 1 and b"owned installation or retained storage" in result.stderr
    assert snapshot(parent) == before and data.exists()


@pytest.mark.parametrize("change", ["readonly", "hardlink", "busy", "junction", "edited-owner"])
def test_complete_uninstall_preflight_preserves_program_and_private_data_if_unsafe(releases, tmp_path, change):
    parent = location(tmp_path)
    data = seed_data(parent)
    assert install(releases[0], parent, tmp_path / "scratch").returncode == 0
    app = parent / "LIQUID-Agent"
    sentinel = data / "models/retained-fixture-model.bin"
    handle, junction = None, None
    external = tmp_path / "external"
    if change == "readonly":
        sentinel.chmod(stat.S_IREAD)
    elif change == "hardlink":
        os.link(sentinel, tmp_path / "external-hardlink.bin")
    elif change == "busy":
        import ctypes.wintypes as w
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
        api.CreateFileW.restype = w.HANDLE
        api.CloseHandle.argtypes = [w.HANDLE]
        api.CloseHandle.restype = w.BOOL
        handle = api.CreateFileW(str(sentinel), 0x40000000, 1, None, 3, 0x80, None)
        assert handle != w.HANDLE(-1).value
    elif change == "junction":
        external.mkdir()
        (external / "user-sentinel.bin").write_bytes(b"Do not follow this private junction.")
        junction = data / "private-junction"
        result = subprocess.run([os.environ.get("COMSPEC", r"C:\Windows\System32\cmd.exe"), "/d", "/c", "mklink", "/J", str(junction), str(external)], capture_output=True, timeout=20)
        assert result.returncode == 0, result.stdout + result.stderr
    else:
        (app / ".liquid-agent-storage.json").write_text('{"product":"foreign-edited-owner"}\n')
    before_app, before_data = application_snapshot(app), snapshot(data)
    external_before = snapshot(external)
    try:
        result = run(releases[0][0], ["--uninstall", str(parent), "--no-path", "--purge-data"], tmp_path / "scratch")
        assert result.returncode == 1, result.stdout + result.stderr
        assert application_snapshot(app) == before_app and snapshot(data) == before_data
        assert snapshot(external) == external_before
        assert (app / ".liquid-agent-storage.json").is_file()
    finally:
        if change == "readonly":
            sentinel.chmod(stat.S_IWRITE)
        if handle is not None:
            assert api.CloseHandle(handle)
        if junction is not None:
            assert junction.is_junction() and junction.resolve() == external.resolve()
            os.rmdir(junction)


def test_nested_container_data_and_temp_keep_identity_across_replacement_and_uninstall(releases, tmp_path):
    parent = location(tmp_path)
    data = seed_data(parent)
    app, temp = parent / "LIQUID-Agent", parent / "LIQUID-Agent/Temp"
    temp.mkdir()
    sentinel = temp / "user-retained-temp.bin"
    sentinel.write_bytes(b"User-owned temp entry; the installer must not claim or erase it.")
    identities = {str(p): (p.stat().st_dev, p.stat().st_ino) for p in (app, data, temp)}
    data_before, sentinel_before = snapshot(data), sha(sentinel)
    for release in (releases[0], releases[0], releases[1]):
        result = install(release, parent, tmp_path / "scratch")
        assert result.returncode == 0, result.stderr
        assert snapshot(data) == data_before and sha(sentinel) == sentinel_before
        assert identities == {str(p): (p.stat().st_dev, p.stat().st_ino) for p in (app, data, temp)}
        assert not (parent / "LIQUID-Agent-Data").exists() and not (parent / "LIQUID-Agent-Temp").exists()
        assert not list(temp.glob("a-*")) and not list(temp.glob("b-*"))
        assert not [p for p in temp.glob("setup-*") if p.is_dir()]
    result = run(releases[1][0], ["--uninstall", str(parent), "--no-path"], tmp_path / "scratch")
    assert result.returncode == 0, result.stderr
    assert not application_snapshot(app)
    assert identities == {str(p): (p.stat().st_dev, p.stat().st_ino) for p in (app, data, temp)}
    assert snapshot(data) == data_before and sha(sentinel) == sentinel_before


def write_receipt(path: Path, receipt: dict) -> None:
    receipt.pop("receipt_sha256", None)
    body = json.dumps(receipt, ensure_ascii=False, separators=(",", ":"))
    receipt["receipt_sha256"] = hashlib.sha256(body.encode()).hexdigest()
    path.write_text(json.dumps(receipt, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def test_old_sibling_layout_is_explicitly_rejected_without_migration_or_log_creation(releases, tmp_path):
    # Synthetic coherent legacy receipt: no claim of a genuine previous release.
    parent = location(tmp_path)
    data = seed_data(parent)
    assert install(releases[0], parent, tmp_path / "scratch").returncode == 0
    app = parent / "LIQUID-Agent"
    legacy_data, legacy_temp = parent / "LIQUID-Agent-Data", parent / "LIQUID-Agent-Temp"
    data.rename(legacy_data)
    (app / "Temp").rename(legacy_temp)
    receipt_file = app / ".liquid-agent-portable.json"
    receipt = json.loads(receipt_file.read_text(encoding="utf-8-sig"))
    (app / ".liquid-agent-storage.json").unlink()
    receipt["schema_version"] = 1
    receipt.pop("storage_layout")
    receipt["data_directory"], receipt["temp_directory"] = str(legacy_data), str(legacy_temp)
    write_receipt(receipt_file, receipt)
    before = snapshot(parent)
    for verb in ("--install", "--uninstall"):
        result = run(releases[1][0], [verb, str(parent), "--no-path"], tmp_path / "scratch")
        assert result.returncode == 1
        message = result.stderr.decode("utf-8-sig")
        assert "previous separate Data/Temp layout" in message and str(legacy_data) in message
        assert "original installer" in message
        assert snapshot(parent) == before


def test_receipt_cannot_claim_private_nested_data_as_owned_program(releases, tmp_path):
    parent = location(tmp_path)
    data = seed_data(parent)
    assert install(releases[0], parent, tmp_path / "scratch").returncode == 0
    app = parent / "LIQUID-Agent"
    receipt_file = app / ".liquid-agent-portable.json"
    receipt = json.loads(receipt_file.read_text(encoding="utf-8-sig"))
    receipt["entries"].append({"path": "Data", "directory": True, "bytes": 0, "sha256": "", "identity": "synthetic-private-entry"})
    write_receipt(receipt_file, receipt)
    before_app, before_data = application_snapshot(app), snapshot(data)
    for verb in ("--install", "--uninstall"):
        result = run(releases[1][0], [verb, str(parent), "--no-path"], tmp_path / "scratch")
        assert result.returncode == 1 and b"must never claim private" in result.stderr
        assert application_snapshot(app) == before_app and snapshot(data) == before_data


def test_new_release_replaces_only_owned_application_and_can_remove_it(releases, tmp_path):
    parent = location(tmp_path)
    data = seed_data(parent)
    before = snapshot(data)
    assert install(releases[0], parent, tmp_path / "scratch").returncode == 0
    app = parent / "LIQUID-Agent"
    old = json.loads((app / ".liquid-agent-portable.json").read_text(encoding="utf-8-sig"))
    result = install(releases[1], parent, tmp_path / "scratch")
    assert result.returncode == 0, result.stderr
    new = json.loads((app / ".liquid-agent-portable.json").read_text(encoding="utf-8-sig"))
    assert new["build_id"] != old["build_id"] and new["native_sha256"] == sha(releases[1][3])
    assert not (app / "share/liquid-agent/versions" / old["build_id"]).exists()
    assert snapshot(data) == before
    result = run(app / "liquid-agent.exe", ["cli"], tmp_path / "scratch")
    assert result.returncode == 0, result.stderr
    assert json.loads((data / "fixture-native-calls.jsonl").read_text(encoding="utf-8-sig").splitlines()[-1])["release"] == "0.1.1"
    preserved = snapshot(data)
    assert run(releases[1][0], ["--uninstall", str(parent), "--no-path"], tmp_path / "scratch").returncode == 0
    assert snapshot(data) == preserved and not application_snapshot(app)


def test_failed_new_native_self_check_preserves_previous_application_and_data(releases, tmp_path):
    parent = location(tmp_path)
    data = seed_data(parent)
    assert install(releases[0], parent, tmp_path / "scratch").returncode == 0
    app = parent / "LIQUID-Agent"
    before_app, before_data = application_snapshot(app), snapshot(data)
    assert install(releases[1], parent, tmp_path / "scratch", "self-check-failure").returncode == 1
    assert application_snapshot(app) == before_app and snapshot(data) == before_data


def test_real_kit_long_license_and_explicit_directories_survive_install_update_uninstall(builder, releases, tmp_path):
    # The real kit has this 125-character runtime-relative filename and explicit
    # directories. The former full application-stage-<32GUID> prefix exceeded
    # MAX_PATH after moving the payload, despite a short selected parent.
    parent = location(tmp_path)
    data = seed_data(parent)
    before = snapshot(data)
    shaped = []
    for index, release in enumerate(releases, 3):
        version = release[2]["version"]
        build = "v" + version + "-" + str(index) * 16
        archive = archive_fixture(tmp_path / ("shaped-archive-" + version), release[3], version, build, real_license=True)
        executable, metadata = compile_wrapper(builder, tmp_path / ("shaped-wrapper-" + version), archive, version)
        shaped.append((executable, archive, metadata, release[3]))
        old_stage = parent / "LIQUID-Agent/Temp" / ("application-stage-" + "f" * 32) / "share/liquid-agent/versions" / build / "runtime" / REAL_LICENSE_PATH
        assert len(str(old_stage)) > 260
    assert install(shaped[0], parent, tmp_path / "scratch").returncode == 0
    assert snapshot(data) == before
    result = install(shaped[1], parent, tmp_path / "scratch")
    assert result.returncode == 0, result.stderr
    app = parent / "LIQUID-Agent"
    receipt = json.loads((app / ".liquid-agent-portable.json").read_text(encoding="utf-8-sig"))
    license_path = app / "share/liquid-agent/versions" / receipt["build_id"] / "runtime" / REAL_LICENSE_PATH
    assert license_path.read_bytes().startswith(b"Synthetic fixture content.")
    assert snapshot(data) == before
    assert not list((parent / "LIQUID-Agent/Temp").glob("a-*"))
    assert not list((parent / "LIQUID-Agent/Temp").glob("b-*"))
    result = run(shaped[1][0], ["--uninstall", str(parent), "--no-path"], tmp_path / "scratch")
    assert result.returncode == 0, result.stderr
    assert snapshot(data) == before and not application_snapshot(app)


def test_failed_promotion_restores_previous_application_after_ordinary_sharing_refusal(releases, tmp_path):
    parent = location(tmp_path)
    data = seed_data(parent)
    assert install(releases[0], parent, tmp_path / "scratch").returncode == 0
    app = parent / "LIQUID-Agent"
    before_app, before_data = application_snapshot(app), snapshot(data)
    marker = tmp_path / "scratch/stage-held.txt"
    marker.parent.mkdir(parents=True, exist_ok=True)
    env = environment(parent / "LIQUID-Agent/Temp", LCRC_PORTABLE_LOCK_MARKER=str(marker))
    with subprocess.Popen([str(releases[0][3]), "--fixture-lock-stage"], env=env,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                          creationflags=subprocess.CREATE_NO_WINDOW) as helper:
        try:
            result = subprocess.run([str(releases[1][0]), "--install", str(parent), "--no-path"],
                                    env=environment(tmp_path / "scratch"), capture_output=True, timeout=20)
            assert marker.is_file(), "The fixture did not establish its exact stage child lease"
            assert result.returncode == 1, "The actual stage rename was not refused"
            assert application_snapshot(app) == before_app and snapshot(data) == before_data
        finally:
            marker.with_name(marker.name + ".release").write_text("Release only this owned fixture lease.")
            _, error = helper.communicate(timeout=15)
            assert helper.returncode == 0, error
            assert marker.with_name(marker.name + ".finished").is_file(), "Bounded fixture helper did not release its ordinary handle"


def test_running_owned_application_blocks_update_and_uninstall_before_mutation(releases, tmp_path):
    parent = location(tmp_path)
    data = seed_data(parent)
    assert install(releases[0], parent, tmp_path / "scratch").returncode == 0
    app = parent / "LIQUID-Agent"
    receipt = json.loads((app / ".liquid-agent-portable.json").read_text(encoding="utf-8-sig"))
    native = app / "share/liquid-agent/versions" / receipt["build_id"] / "runtime/native/liquid-agent.exe"
    env = environment(tmp_path / "scratch", LIQUID_AGENT_USER_DATA_DIR=str(data))
    with subprocess.Popen([str(native), "--fixture-hold"], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        try:
            deadline = time.monotonic() + 5
            while not (data / "fixture-ready").exists() and time.monotonic() < deadline:
                assert process.poll() is None
                time.sleep(.05)
            assert (data / "fixture-ready").is_file()
            before_app, before_data = application_snapshot(app), snapshot(data)
            assert install(releases[1], parent, tmp_path / "scratch").returncode == 1
            assert application_snapshot(app) == before_app and snapshot(data) == before_data
            assert run(releases[1][0], ["--uninstall", str(parent), "--no-path"], tmp_path / "scratch").returncode == 1
            assert application_snapshot(app) == before_app and snapshot(data) == before_data
        finally:
            process.communicate(input=b"\n", timeout=10)
            assert process.returncode == 0


@pytest.mark.parametrize("change", ["edited-native", "edited-receipt", "unknown-file", "read-only-native", "hardlinked-native"])
def test_update_and_uninstall_preserve_foreign_or_edited_application(releases, tmp_path, change):
    parent = location(tmp_path)
    data = seed_data(parent)
    assert install(releases[0], parent, tmp_path / "scratch").returncode == 0
    app = parent / "LIQUID-Agent"
    receipt = json.loads((app / ".liquid-agent-portable.json").read_text(encoding="utf-8-sig"))
    native = app / "share/liquid-agent/versions" / receipt["build_id"] / "runtime/native/liquid-agent.exe"
    if change == "edited-native":
        with native.open("ab") as stream:
            stream.write(b"Foreign fixture mutation")
    elif change == "edited-receipt":
        receipt["nonce"] = "f" * 32
        (app / ".liquid-agent-portable.json").write_text(json.dumps(receipt))
    elif change == "unknown-file":
        (app / "user-important-file.txt").write_bytes(b"Unknown to the installer; preserve it.")
    elif change == "read-only-native":
        native.chmod(stat.S_IREAD)
    else:
        os.link(native, tmp_path / "external-hardlink.exe")
    before_app, before_data = application_snapshot(app), snapshot(data)
    try:
        assert install(releases[1], parent, tmp_path / "scratch").returncode == 1
        assert application_snapshot(app) == before_app and snapshot(data) == before_data
        assert run(releases[1][0], ["--uninstall", str(parent), "--no-path"], tmp_path / "scratch").returncode == 1
        assert application_snapshot(app) == before_app and snapshot(data) == before_data
    finally:
        if change == "read-only-native":
            native.chmod(stat.S_IWRITE)


def test_catalog_and_selection_validation_do_not_create_installation(releases, tmp_path):
    assert run(releases[0][0], ["--list-models"], tmp_path / "scratch").returncode == 0
    for tags, code in ((MODELS, 0), ((MODELS[0], MODELS[0]), 1), (("unknown:fixture",), 1)):
        assert run(releases[0][0], ["--validate-models", *tags], tmp_path / "scratch").returncode == code
    assert not (tmp_path / "LIQUID-Agent").exists()


def test_model_manager_uses_selected_data_models_and_native_dry_run(releases, tmp_path):
    parent = location(tmp_path)
    data = seed_data(parent)
    cloud_before = sha(data / "llm_settings.json")
    result = install(releases[0], parent, tmp_path / "scratch", models=(MODELS[0],))
    assert result.returncode == 0, result.stderr
    calls = [json.loads(line) for line in (data / "fixture-native-calls.jsonl").read_text(encoding="utf-8-sig").splitlines()]
    store = str(data / "models/ollama")
    assert [row["args"] for row in calls] == [
        ["local-models", "list"],
        ["local-models", "setup", "--models-dir", store, "--model", MODELS[0], "--dry-run"],
        ["local-models", "setup", "--models-dir", store, "--model", MODELS[0], "--install-runtime", "--yes"],
        ["local-models", "list"],
    ]
    assert all(row["data"] == str(data) and row["temp"] == str(parent / "LIQUID-Agent/Temp") for row in calls)
    assert sha(data / "llm_settings.json") == cloud_before
    assert (data / "models/retained-fixture-model.bin").is_file()


@pytest.mark.parametrize("mode", ["ineligible", "empty-plan", "wrong-plan", "download-failure", "missing-report", "wrong-report", "incompatible"])
def test_model_setup_failure_does_not_claim_success_or_delete_existing_data(releases, tmp_path, mode):
    parent = location(tmp_path)
    data = seed_data(parent)
    cloud_before = sha(data / "llm_settings.json")
    weights_before = sha(data / "models/retained-fixture-model.bin")
    result = install(releases[0], parent, tmp_path / "scratch", mode, (MODELS[0],))
    assert result.returncode == 1, result.stderr
    assert sha(data / "llm_settings.json") == cloud_before
    assert sha(data / "models/retained-fixture-model.bin") == weights_before
    calls = [json.loads(line) for line in (data / "fixture-native-calls.jsonl").read_text(encoding="utf-8-sig").splitlines()]
    if mode in {"ineligible", "empty-plan", "wrong-plan", "incompatible"}:
        assert not any("--install-runtime" in row["args"] for row in calls)


def test_existing_selected_profile_skips_planning_and_download(releases, tmp_path):
    parent = location(tmp_path)
    data = seed_data(parent)
    existing = data / "local_models.json"
    existing.write_text('{"fixture_only":true,"profiles":[{"id":"local-' + hashlib.sha256(MODELS[0].encode()).hexdigest()[:12] + '"}]}\n')
    before = sha(existing)
    result = install(releases[0], parent, tmp_path / "scratch", "existing", (MODELS[0],))
    assert result.returncode == 0, result.stderr
    assert sha(existing) == before
    calls = [json.loads(line) for line in (data / "fixture-native-calls.jsonl").read_text(encoding="utf-8-sig").splitlines()]
    assert len(calls) == 1 and calls[0]["args"] == ["local-models", "list"]
