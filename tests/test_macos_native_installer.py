"""Native Swift contract tests with synthetic payloads, never the owner's installation.

The RELEASE_TESTING binaries are disposable and cannot be distributed: only that
compile-time variant accepts isolated root/HOME/fault arguments. Real compiled
scientific and desktop acceptance is a separate mandatory release gate.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import tarfile

import pytest


REPO = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(platform.system() != "Darwin" or not shutil.which("xcrun"), reason="native macOS Swift toolchain required")
NEW_MODELS = [
    ("gemma4:e2b-it-q4_K_M", "local-gemma4-e2b"),
    ("gemma4:e4b-it-q4_K_M", "local-gemma4-e4b"),
    ("gemma4:12b-it-q4_K_M", "local-gemma4-12b"),
    ("gemma4:26b-a4b-it-q4_K_M", "local-gemma4-26b-a4b"),
    ("gemma4:31b-it-q4_K_M", "local-gemma4-31b"),
    ("qwen3.6:35b-a3b-q4_K_M", "local-qwen36-35b-a3b"),
    ("nemotron3:33b-q4_K_M", "local-nemotron3-nano-omni"),
]
REVIEWED_IDS = {tag: "local-" + hashlib.sha256(tag.encode()).hexdigest()[:12]
                for tag in ("qwen3.5:4b", "qwen3.5:9b", "qwen3.8:27b", "muse-glimmer:30b-q4_K_M")}
REVIEWED_IDS.update(NEW_MODELS)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def mac_attribute(path: Path, name: str) -> bytes:
    # The redistributable CPython macOS build need not expose Linux os.getxattr.
    result = subprocess.run(["/usr/bin/xattr", "-px", name, str(path)], check=True, capture_output=True, text=True)
    return bytes.fromhex(result.stdout)


@pytest.fixture(scope="module")
def binaries(tmp_path_factory):
    work = tmp_path_factory.mktemp("macos-native-engine")
    compile_env = dict(os.environ, SWIFT_MODULECACHE_PATH=str(work / "swift-cache"), CLANG_MODULE_CACHE_PATH=str(work / "clang-cache"))
    result = {}
    for source, name in (("macos_install_engine.swift", "install-engine"), ("macos_launcher.swift", "liquid-agent")):
        output = work / name
        subprocess.run(["xcrun", "swiftc", "-O", "-target", "arm64-apple-macos15.0", "-module-cache-path", str(work / "swift-cache"), "-D", "RELEASE_TESTING", str(REPO / "scripts/release" / source), "-o", str(output)], env=compile_env, check=True, capture_output=True)
        result[name] = output
    production = work / "production-engine"
    subprocess.run(["xcrun", "swiftc", "-O", "-target", "arm64-apple-macos15.0", "-module-cache-path", str(work / "swift-cache"), str(REPO / "scripts/release/macos_install_engine.swift"), "-o", str(production)], env=compile_env, check=True, capture_output=True)
    result["production-engine"] = production
    return result


@pytest.fixture
def payload(tmp_path, binaries):
    resources = tmp_path / "installer"
    resources.mkdir()
    source = tmp_path / "source"
    app = source / "LIQUID-Agent.app"
    app_entry = app / "Contents/MacOS/liquid-agent"
    native = app / "Contents/Resources/liquid-agent/native/liquid-agent"
    app_entry.parent.mkdir(parents=True)
    native.parent.mkdir(parents=True)
    shutil.copy2(binaries["liquid-agent"], app_entry)
    shutil.copy2(binaries["liquid-agent"], resources / "launcher")
    native.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys, time\n"
        "if '--self-check' in sys.argv:\n"
        " print(json.dumps({'status':'ok','packaged':True,'version':'0.1.0'}))\n"
        "elif '--sleep-fixture' in sys.argv:\n"
        " print('started', flush=True); time.sleep(60)\n"
        "elif sys.argv[1:3] == ['local-models', 'list']:\n"
        " from pathlib import Path\n"
        " store=Path(os.environ['LIQUID_AGENT_USER_DATA_DIR']); file=store/'fixture-profiles.json'\n"
        " print(file.read_text() if file.exists() else json.dumps({'profiles':[],'managed':{}}))\n"
        "elif sys.argv[1:3] == ['local-models', 'download']:\n"
        " from pathlib import Path\n"
        " import hashlib\n"
        " data=Path(os.environ['LIQUID_AGENT_USER_DATA_DIR']); tags=[sys.argv[i+1] for i,a in enumerate(sys.argv) if a=='--model']\n"
        f" identities={REVIEWED_IDS!r}\n"
        " prior=json.loads((data/'fixture-profiles.json').read_text()) if (data/'fixture-profiles.json').exists() else {'profiles':[],'managed':{}}\n"
        " known={p['id'] for p in prior['profiles']}\n"
        " rows=[{'model':tag,'id':('wrong-id' if (data/'fixture-wrong-plan-id').exists() else identities[tag]),'eligible':identities[tag] in known or not (data/'fixture-ineligible').exists(),'already_registered':identities[tag] in known} for tag in tags]\n"
        " if '--dry-run' in sys.argv:\n"
        "  (data/'fixture-dry-run-arguments.json').write_text(json.dumps(sys.argv[1:]))\n"
        "  print(json.dumps({'type':'plan','operation':'download_only','models':rows,'inference_started':False,'memory_admission_performed':False})); sys.exit(0)\n"
        " installed=[row for row in rows if not row['already_registered']]; registered=[{'id':row['id'],'model':row['model']} for row in rows if row['already_registered']]\n"
        " (data/'fixture-download-arguments.json').write_text(json.dumps(sys.argv[1:]))\n"
        " (data/'fixture-download-invoked').write_text(json.dumps([r['model'] for r in installed]))\n"
        " if (data/'fixture-network-failure').exists(): print('synthetic network failure',file=sys.stderr); sys.exit(1)\n"
        " output=Path(sys.argv[sys.argv.index('--models-dir')+1]); output.mkdir(parents=True,exist_ok=True,mode=0o700)\n"
        " completion={'type':'result','operation':'download_only','installed':installed,'already_registered':registered,'failed':[],'skipped':len(registered),'inference_started':False}\n"
        " (data/'fixture-download-completion.json').write_text(json.dumps(completion))\n"
        " profiles=prior['profiles']+[{'id':('wrong-id' if (data/'fixture-wrong-registration').exists() else r['id']),'model':'liquid-fixture:managed'} for r in installed]\n"
        " (data/'fixture-profiles.json').write_text(json.dumps({'profiles':profiles,'managed':{}}))\n"
        " print(json.dumps({'type':'progress','status':'synthetic-download'})); print(json.dumps(completion))\n"
        "elif sys.argv[1:3] == ['local-models', 'setup']:\n"
        " print('The installer must not call the inference-admitting setup command',file=sys.stderr); sys.exit(1)\n"
        "else:\n"
        " print(json.dumps({'argv':sys.argv[1:],'cwd':os.getcwd(),'stdin':sys.stdin.read(),"
        "'data':os.environ.get('LIQUID_AGENT_USER_DATA_DIR'),'temp':os.environ.get('TMPDIR')}))\n",
        encoding="utf-8",
    )
    native.chmod(0o755)
    (native.parent / "unchanged.dat").write_bytes(b"frozen-runtime-fixture\n")
    (native.parent / "internal-link").symlink_to("unchanged.dat")
    records = []
    for path in [app, *sorted(app.rglob("*"))]:
        mode = path.lstat().st_mode & 0o777
        if path.is_symlink():
            item = {"path": path.relative_to(source).as_posix(), "type": "symlink", "mode": mode, "target": os.readlink(path)}
        elif path.is_dir():
            item = {"path": path.relative_to(source).as_posix(), "type": "directory", "mode": mode}
        else:
            item = {"path": path.relative_to(source).as_posix(), "type": "file", "mode": mode, "size": path.stat().st_size, "sha256": digest(path)}
        records.append(item)
    archive = resources / "runtime.tar.gz"
    with tarfile.open(archive, "w:gz", format=tarfile.PAX_FORMAT) as stream:
        for item in records:
            stream.add(source / item["path"], arcname=item["path"], recursive=False)
    manifest = resources / "payload-manifest.json"
    manifest.write_text(json.dumps({"schema": 1, "product": "LIQUID-Agent", "platform": "macos-arm64", "files": records}), encoding="utf-8")
    config = resources / "installer-config.json"
    configuration = {"version": "0.1.0", "platform": "macos-arm64", "minimum_macos": "11.0", "archive_sha256": digest(archive), "manifest_sha256": digest(manifest), "launcher_path": "launcher", "launcher_sha256": digest(resources / "launcher"), "native_sha256": digest(native), "build_id": "synthetic-fixture"}
    configuration["models"] = [{"tag": tag, "id": identifier} for tag, identifier in REVIEWED_IDS.items()]
    config.write_text(json.dumps(configuration), encoding="utf-8")
    parent = tmp_path / "Applications 用户's $quote`"
    parent.mkdir()
    home = tmp_path / "synthetic-home"
    home.mkdir()
    return {"resources": resources, "archive": archive, "manifest": manifest, "config": config, "configuration": configuration, "source": source, "root": parent / "LIQUID-Agent", "home": home, "records": records}


def install(payload, binaries, *extra, shell="zsh", path="/usr/bin:/bin:/usr/sbin:/sbin"):
    env = dict(os.environ)
    env.pop("ZDOTDIR", None)
    env["PATH"] = path
    command = [str(binaries["install-engine"]), "install", "--payload", str(payload["archive"]), "--manifest", str(payload["manifest"]), "--config", str(payload["config"]), "--test-root", str(payload["root"]), "--test-home", str(payload["home"]), "--test-shell", shell, *extra]
    result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
    events = [json.loads(line) for line in result.stdout.splitlines()]
    assert events and events[-1]["type"] == "result", (result.stdout, result.stderr)
    return result, events[-1]


def test_install_reinstall_retains_nested_storage_and_shell_bytes(payload, binaries):
    prefix = b"# original settings without final newline"
    (payload["home"] / ".zshrc").write_bytes(prefix)
    result, final = install(payload, binaries)
    assert result.returncode == 0 and final["status"] == "success"
    root = payload["root"]
    assert (root / "LIQUID-Agent.app").is_dir()
    assert (root / "bin/liquid-agent").is_file()
    sentinel = root / "Data/models/fixture-sentinel"
    sentinel.parent.mkdir(parents=True)
    sentinel.write_text("keep my model/results")
    temp_sentinel = root / "Temp/persistent-temp-sentinel"
    temp_sentinel.write_text("keep temp")
    identities = [(root / child).stat().st_ino for child in ("Data", "Temp")]
    zshrc = payload["home"] / ".zshrc"
    configured = zshrc.read_bytes()
    assert configured.startswith(prefix + b"\n")
    assert configured.count(b"# >>> LIQUID-Agent PATH") == 1
    # The installed path includes Unicode, apostrophes, dollars and backticks.
    env = dict(os.environ, HOME=str(payload["home"]), ZDOTDIR=str(payload["home"]), PATH="/usr/bin:/bin")
    for mode in ("-lic", "-ic"):
        found = subprocess.run(["/bin/zsh", mode, "command -v liquid-agent"], env=env, capture_output=True, text=True, timeout=10)
        assert found.returncode == 0, found.stderr
        assert found.stdout.strip() == str(root / "bin/liquid-agent")
    result, final = install(payload, binaries)
    assert result.returncode == 0 and final["status"] == "success"
    assert identities == [(root / child).stat().st_ino for child in ("Data", "Temp")]
    assert sentinel.read_text() == "keep my model/results"
    assert temp_sentinel.read_text() == "keep temp"
    assert zshrc.read_bytes() == configured
    assert not list((root / "Temp").glob("stage-*"))


def test_cli_preserves_argv_cwd_stdin_and_clean_json(payload, binaries, tmp_path):
    assert install(payload, binaries)[0].returncode == 0
    args = ["cli", "argv-fixture", "", "argument with spaces", "quote'`$中文"]
    result = subprocess.run([str(payload["root"] / "bin/liquid-agent"), *args], input="input with Unicode 输入\n", cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    value = json.loads(result.stdout)
    assert value["argv"] == args
    assert value["cwd"] == str(tmp_path)
    assert value["stdin"] == "input with Unicode 输入\n"
    assert value["data"] == str(payload["root"] / "Data")
    assert value["temp"] == str(payload["root"] / "Temp")


@pytest.mark.parametrize("fault", ["before-promote", "after-promote", "after-path"])
def test_transaction_fault_restores_existing_program_path_and_data(payload, binaries, fault):
    assert install(payload, binaries)[0].returncode == 0
    root = payload["root"]
    sentinel = root / "Data/sentinel"
    sentinel.write_text("preserve")
    shim_hash = digest(root / "bin/liquid-agent")
    prior = (payload["home"] / ".zshrc").read_bytes()
    result, final = install(payload, binaries, "--test-fault", fault)
    assert result.returncode != 0 and final["status"] == "failure"
    assert "Injected" in final["message"]
    assert digest(root / "bin/liquid-agent") == shim_hash
    assert (payload["home"] / ".zshrc").read_bytes() == prior
    assert sentinel.read_text() == "preserve"
    assert not list((root / "Temp").glob("stage-*"))


def test_unknown_folder_refused_without_adopting_data(payload, binaries):
    payload["root"].mkdir()
    sentinel = payload["root"] / "unknown.txt"
    sentinel.write_text("not yours")
    result, final = install(payload, binaries)
    assert result.returncode != 0 and "unknown or legacy" in final["message"]
    assert sentinel.read_text() == "not yours"
    assert not (payload["root"] / "Data").exists()


@pytest.mark.parametrize("kind", ["archive-hash", "manifest-hash", "escape-link", "case-collision", "source-file", "foreign-member"])
def test_rejects_tampered_unsafe_payload(payload, binaries, kind):
    config = payload["configuration"]
    if kind == "archive-hash":
        payload["archive"].write_bytes(payload["archive"].read_bytes() + b"changed")
    elif kind == "manifest-hash":
        payload["manifest"].write_text("{}")
    else:
        manifest = json.loads(payload["manifest"].read_text())
        if kind == "escape-link":
            next(row for row in manifest["files"] if row["type"] == "symlink")["target"] = "../../../../../../external"
        elif kind == "case-collision":
            row = dict(next(row for row in manifest["files"] if row["type"] == "file"))
            row["path"] = row["path"].replace("liquid-agent", "LIQUID-AGENT")
            manifest["files"].append(row)
        elif kind == "source-file":
            row = dict(next(row for row in manifest["files"] if row["type"] == "file"))
            row["path"] += ".py"
            manifest["files"].append(row)
        elif kind == "foreign-member":
            extra = payload["source"] / "LIQUID-Agent.app/foreign"
            extra.write_text("undeclared")
            with tarfile.open(payload["archive"], "w:gz", format=tarfile.PAX_FORMAT) as stream:
                stream.add(payload["source"] / "LIQUID-Agent.app", arcname="LIQUID-Agent.app")
            config["archive_sha256"] = digest(payload["archive"])
        payload["manifest"].write_text(json.dumps(manifest))
        config["manifest_sha256"] = digest(payload["manifest"])
        payload["config"].write_text(json.dumps(config))
    result, final = install(payload, binaries)
    assert result.returncode != 0 and final["status"] == "failure"
    assert not (payload["root"] / "LIQUID-Agent.app").exists()


def test_changed_or_foreign_program_refuses_replacement(payload, binaries):
    assert install(payload, binaries)[0].returncode == 0
    foreign = payload["root"] / "LIQUID-Agent.app/not-owned"
    foreign.write_text("user addition")
    result, final = install(payload, binaries)
    assert result.returncode != 0 and "Foreign file" in final["message"]
    assert foreign.read_text() == "user addition"


def test_active_cli_lock_blocks_reinstall_without_killing_process(payload, binaries):
    assert install(payload, binaries)[0].returncode == 0
    process = subprocess.Popen([str(payload["root"] / "bin/liquid-agent"), "cli", "--sleep-fixture"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert process.stdout.readline().strip() == "started"
        result, final = install(payload, binaries)
        assert result.returncode != 0 and "running or another installation" in final["message"]
        assert process.poll() is None
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_bash_profile_priority_preserved_and_deleted_folder_inactivates_path(payload, binaries):
    profile = payload["home"] / ".profile"
    profile.write_bytes(b"# existing profile\nexport OWNER_SENTINEL=keep\n")
    assert install(payload, binaries, shell="bash")[0].returncode == 0
    assert not (payload["home"] / ".bash_profile").exists()
    assert profile.read_bytes().startswith(b"# existing profile\nexport OWNER_SENTINEL=keep\n")
    env = dict(os.environ, HOME=str(payload["home"]), PATH="/usr/bin:/bin")
    # bash invoked as a shell reads .bashrc for interactive non-login shells.
    shell = subprocess.run(["/bin/bash", "-ic", "command -v liquid-agent"], env=env, capture_output=True, text=True)
    assert shell.stdout.strip() == str(payload["root"] / "bin/liquid-agent")
    # Simulates the expressly approved Finder folder deletion, not a product uninstall.
    shutil.rmtree(payload["root"])
    after = subprocess.run(["/bin/bash", "-ic", "printf '%s' \"$PATH\""], env=env, capture_output=True, text=True)
    assert str(payload["root"] / "bin") not in after.stdout
    assert "# >>> LIQUID-Agent PATH" in profile.read_text()


def test_no_uninstall_and_no_production_destination_override(binaries):
    described = subprocess.run([str(binaries["install-engine"]), "--describe"], check=True, capture_output=True, text=True)
    value = json.loads(described.stdout)
    assert value["operations"] == ["install"]
    assert value["installation_root"] == "/Applications/LIQUID-Agent"
    result = subprocess.run([str(binaries["install-engine"]), "uninstall"], capture_output=True, text=True)
    assert result.returncode != 0 and "Only install" in json.loads(result.stdout)["message"]
    for flag in ("--test-root", "--test-home", "--test-shell", "--test-fault", "--prefix", "--no-path", "--completely-uninstall"):
        production = subprocess.run([str(binaries["production-engine"]), "install", flag, "fixture"], capture_output=True, text=True)
        assert production.returncode != 0 and "Unsupported" in json.loads(production.stdout)["message"]


def test_linked_destination_preserves_external_folder(payload, binaries, tmp_path):
    external = tmp_path / "external"
    external.mkdir()
    sentinel = external / "keep"
    sentinel.write_text("not yours")
    payload["root"].symlink_to(external, target_is_directory=True)
    result, final = install(payload, binaries)
    assert result.returncode != 0 and final["status"] == "failure"
    assert sentinel.read_text() == "not yours"
    assert payload["root"].is_symlink()
    assert not (external / "Data").exists()


def test_finder_delete_then_fresh_install_replaces_only_exact_inactive_path(payload, binaries):
    zshrc = payload["home"] / ".zshrc"
    zshrc.write_text("# keep me\nexport OWNER_SENTINEL=keep\n")
    assert install(payload, binaries)[0].returncode == 0
    old = json.loads((payload["root"] / ".liquid-agent-installation.json").read_text())
    shutil.rmtree(payload["root"])
    result, final = install(payload, binaries)
    assert result.returncode == 0 and final["status"] == "success"
    new = json.loads((payload["root"] / ".liquid-agent-installation.json").read_text())
    assert old["nonce"] != new["nonce"]
    assert zshrc.read_text().startswith("# keep me\nexport OWNER_SENTINEL=keep\n")
    assert zshrc.read_text().count("# >>> LIQUID-Agent PATH") == 1
    assert old["nonce"] not in zshrc.read_text()


def test_unselected_models_are_offline_and_registered_aliases_skip_redownload(payload, binaries):
    assert install(payload, binaries)[0].returncode == 0
    data = payload["root"] / "Data"
    assert not (data / "fixture-download-invoked").exists()
    tag = "qwen3.5:4b"
    profile = {"id": "local-" + hashlib.sha256(tag.encode()).hexdigest()[:12], "model": "liquid-real-native-alias:managed"}
    existing = data / "fixture-profiles.json"
    existing.write_text(json.dumps({"profiles": [profile], "managed": {}}))
    prior = existing.read_bytes()
    result, final = install(payload, binaries, "--model", tag)
    assert result.returncode == 0 and final["status"] == "success"
    assert existing.read_bytes() == prior
    assert not (data / "fixture-download-invoked").exists()


@pytest.mark.parametrize("failure,expected_download", [("fixture-ineligible", False), ("fixture-network-failure", True), ("fixture-wrong-registration", True)])
def test_optional_model_failure_is_partial_and_preserves_application(payload, binaries, failure, expected_download):
    assert install(payload, binaries)[0].returncode == 0
    data = payload["root"] / "Data"
    (data / failure).write_text("synthetic fixture only")
    result, final = install(payload, binaries, "--model", "qwen3.5:4b")
    assert result.returncode == 0 and final["status"] == "partial" and final["application_installed"] is True
    assert (payload["root"] / "bin/liquid-agent").is_file()
    assert (data / failure).exists()
    assert (data / "fixture-download-invoked").exists() == expected_download


def test_optional_models_native_plan_report_and_stable_registration(payload, binaries):
    result, final = install(payload, binaries, "--model", "qwen3.5:4b", "--model", "muse-glimmer:30b-q4_K_M")
    assert result.returncode == 0 and final["status"] == "success"
    data = payload["root"] / "Data"
    tags = json.loads((data / "fixture-download-invoked").read_text())
    assert tags == ["qwen3.5:4b", "muse-glimmer:30b-q4_K_M"]
    report = json.loads((data / "fixture-download-completion.json").read_text())
    assert {row["id"] for row in report["installed"]} == {"local-" + hashlib.sha256(tag.encode()).hexdigest()[:12] for tag in tags}


@pytest.mark.parametrize("tag,identifier", NEW_MODELS)
def test_new_seven_use_reviewed_ids_and_file_download_only_cli(payload, binaries, tag, identifier):
    result, final = install(payload, binaries, "--model", tag)
    assert result.returncode == 0 and final["status"] == "success", final
    data = payload["root"] / "Data"
    dry = json.loads((data / "fixture-dry-run-arguments.json").read_text())
    actual = json.loads((data / "fixture-download-arguments.json").read_text())
    assert dry[:2] == actual[:2] == ["local-models", "download"]
    assert "--dry-run" in dry and "--yes" in actual and "--install-runtime" not in actual
    assert actual[actual.index("--models-dir") + 1] == str(data / "models")
    completion = json.loads((data / "fixture-download-completion.json").read_text())
    assert completion["installed"] == [{"model": tag, "id": identifier, "eligible": True, "already_registered": False}]
    assert completion["inference_started"] is False
    assert json.loads((data / "fixture-profiles.json").read_text())["profiles"][0]["id"] == identifier


@pytest.mark.parametrize("tag,identifier", NEW_MODELS)
def test_new_seven_registered_private_aliases_never_redownload_or_overwrite(payload, binaries, tag, identifier):
    assert install(payload, binaries)[0].returncode == 0
    data = payload["root"] / "Data"
    saved = data / "fixture-profiles.json"
    saved.write_text(json.dumps({"profiles": [{"id": identifier, "model": "private-context-specific-alias", "runtime": "compatible"}], "managed": {}}))
    before = saved.read_bytes()
    result, final = install(payload, binaries, "--model", tag)
    assert result.returncode == 0 and final["status"] == "success", final
    assert saved.read_bytes() == before and not (data / "fixture-download-invoked").exists()


def test_all_eleven_can_preload_with_mixed_known_aliases_and_reinstall_skips_completed(payload, binaries):
    assert install(payload, binaries)[0].returncode == 0
    data = payload["root"] / "Data"
    known_tag, known_id = NEW_MODELS[0]
    prior = {"id": known_id, "model": "private-alias", "runtime": "compatible"}
    (data / "fixture-profiles.json").write_text(json.dumps({"profiles": [prior], "managed": {}}))
    args = [arg for tag in REVIEWED_IDS for arg in ("--model", tag)]
    result, final = install(payload, binaries, *args)
    assert result.returncode == 0 and final["status"] == "success", final
    downloaded = json.loads((data / "fixture-download-invoked").read_text())
    assert set(downloaded) == set(REVIEWED_IDS) - {known_tag}
    saved = data / "fixture-profiles.json"
    assert json.loads(saved.read_text())["profiles"][0] == prior
    before = saved.read_bytes(), (data / "fixture-download-invoked").read_bytes()
    result, final = install(payload, binaries, *args)
    assert result.returncode == 0 and final["status"] == "success", final
    assert (saved.read_bytes(), (data / "fixture-download-invoked").read_bytes()) == before


@pytest.mark.parametrize("tags", [["unknown:model"], [NEW_MODELS[0][0], NEW_MODELS[0][0]]])
def test_unknown_or_duplicate_selection_is_refused_before_install(payload, binaries, tags):
    args = [arg for tag in tags for arg in ("--model", tag)]
    result, final = install(payload, binaries, *args)
    assert result.returncode != 0 and final["status"] == "failure"
    assert not payload["root"].exists()


@pytest.mark.parametrize("failure", ["fixture-ineligible", "fixture-network-failure", "fixture-wrong-plan-id", "fixture-wrong-registration"])
def test_new_model_failure_keeps_existing_data_program_and_private_profile(payload, binaries, failure):
    assert install(payload, binaries)[0].returncode == 0
    data = payload["root"] / "Data"
    tag, identifier = NEW_MODELS[-1]
    private = {"id": NEW_MODELS[0][1], "model": "preserve-private-alias", "runtime": "compatible"}
    (data / "fixture-profiles.json").write_text(json.dumps({"profiles": [private], "managed": {}}))
    sentinel = data / "owner-results.txt"
    sentinel.write_text("keep existing scientific results")
    (data / failure).write_text("synthetic failure only")
    result, final = install(payload, binaries, "--model", tag)
    assert result.returncode == 0 and final["status"] == "partial" and final["application_installed"] is True
    assert sentinel.read_text() == "keep existing scientific results"
    assert json.loads((data / "fixture-profiles.json").read_text())["profiles"][0] == private
    assert (payload["root"] / "bin/liquid-agent").is_file()
    if failure in {"fixture-ineligible", "fixture-wrong-plan-id"}:
        assert not (data / "fixture-download-invoked").exists()


@pytest.mark.parametrize("kind", ["missing-id", "duplicate-id", "duplicate-tag", "wrong-count"])
def test_invalid_config_catalog_is_refused_before_install(payload, binaries, kind):
    rows = payload["configuration"]["models"]
    if kind == "missing-id": rows[0].pop("id")
    elif kind == "duplicate-id": rows[1]["id"] = rows[0]["id"]
    elif kind == "duplicate-tag": rows[1]["tag"] = rows[0]["tag"]
    else: rows.pop()
    payload["config"].write_text(json.dumps(payload["configuration"]))
    result, final = install(payload, binaries)
    assert result.returncode != 0 and final["status"] == "failure" and not payload["root"].exists()


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "unknown-ordinary"])
def test_unsafe_or_unknown_finder_icon_preserves_outside_file_and_program(payload, binaries, tmp_path, kind):
    assert install(payload, binaries)[0].returncode == 0
    outside = tmp_path / "outside-icon"
    outside.write_bytes(b"user-owned external content, not an installer icon")
    outside.chmod(0o640)
    before = (digest(outside), outside.stat().st_mode, outside.stat().st_ino)
    root = payload["root"]
    app = root / "LIQUID-Agent.app/Contents/Resources/liquid-agent/native/liquid-agent"
    prior_program = digest(app)
    icon = root / "Icon\r"
    if kind == "symlink":
        icon.symlink_to(outside)
    elif kind == "hardlink":
        os.link(outside, icon)
    else:
        icon.write_bytes(b"a user-created icon with no installer ownership record")
    result, final = install(payload, binaries)
    assert result.returncode != 0 and final["status"] == "failure"
    assert before == (digest(outside), outside.stat().st_mode, outside.stat().st_ino)
    assert digest(app) == prior_program
    assert icon.exists()
    if kind == "symlink":
        assert icon.is_symlink()
    elif kind == "hardlink":
        assert icon.stat().st_ino == outside.stat().st_ino


def test_real_appkit_brand_icon_generated_and_transferred_without_following_installed_path(payload, binaries):
    logo = REPO / "assets/images/liquid-agent-drop-logo-v3.png"
    shutil.copy2(logo, payload["resources"] / "logo.png")
    config = payload["configuration"]
    config.update(logo_path="logo.png", logo_sha256=digest(logo))
    payload["config"].write_text(json.dumps(config))
    result, final = install(payload, binaries)
    assert result.returncode == 0 and final["status"] == "success", final
    root = payload["root"]
    icon = root / "Icon\r"
    assert icon.is_file() and not icon.is_symlink() and icon.stat().st_nlink == 1
    assert mac_attribute(root, "com.apple.FinderInfo")[8] & 0x04
    assert mac_attribute(icon, "com.apple.ResourceFork")
    receipt = json.loads((root / ".liquid-agent-installation.json").read_text())
    record = receipt["folder_icon_record"]
    assert record["resource_fork_present"] is True
    sentinel = root / "Data/result"
    sentinel.write_text("preserve data")
    result, final = install(payload, binaries)
    assert result.returncode == 0 and final["status"] == "success", final
    assert sentinel.read_text() == "preserve data"
    assert mac_attribute(root, "com.apple.FinderInfo")[8] & 0x04


def foreign_command(payload, location="miniconda3/bin", name="liquid-agent"):
    command = payload["home"] / location / name
    command.parent.mkdir(parents=True, exist_ok=True)
    command.write_text("#!/bin/sh\nprintf '%s\\n' developer-version\n")
    command.chmod(0o755)
    return command


def confirmation(*commands):
    return ("--confirmed-command-conflicts", json.dumps(sorted(str(path.resolve()) for path in commands)))


def fixture_shell(payload, script, shell="zsh", path="/usr/bin:/bin", startup=True):
    env = dict(os.environ, HOME=str(payload["home"]), ZDOTDIR=str(payload["home"]), PATH=path)
    command = ["/bin/" + shell, "-lic" if startup and shell == "zsh" else "-ic" if startup else "-f" if shell == "zsh" else "--noprofile"]
    if not startup:
        if shell == "bash": command += ["--norc"]
        command += ["-c"]
    return subprocess.run([*command, script], env=env, capture_output=True, text=True, timeout=10)


def test_clean_gui_path_discovers_home_conda_before_any_install_mutation(payload, binaries):
    developer = foreign_command(payload)
    before = (developer.read_bytes(), developer.stat().st_mode, developer.stat().st_ino)
    profile = payload["home"] / ".zshrc"
    profile.write_bytes(b"# owner config unchanged\n")
    result, final = install(payload, binaries)
    assert result.returncode != 0 and final["code"] == "command_conflict"
    assert final["command_conflicts"] == [str(developer.resolve())]
    assert final["application_installed"] is False
    assert not payload["root"].exists()
    assert profile.read_bytes() == b"# owner config unchanged\n"
    assert before == (developer.read_bytes(), developer.stat().st_mode, developer.stat().st_ino)


def test_explicit_confirmation_prioritizes_release_after_conda_zshrc_without_changing_developer(payload, binaries):
    developer = foreign_command(payload)
    original = developer.read_bytes()
    zshrc = payload["home"] / ".zshrc"
    original_profile = ("# synthetic Conda prepend\nexport PATH=" + shlex.quote(str(developer.parent)) + ':"$PATH"\n').encode()
    zshrc.write_bytes(original_profile)
    zshrc.chmod(0o640)
    result, final = install(payload, binaries, *confirmation(developer))
    assert result.returncode == 0 and final["status"] == "success", final
    assert zshrc.read_bytes().startswith(original_profile)
    assert zshrc.stat().st_mode & 0o777 == 0o640
    resolved = fixture_shell(payload, "command -v liquid-agent; printf '%s\\n' \"$PATH\"")
    assert resolved.returncode == 0, resolved.stderr
    lines = resolved.stdout.splitlines()
    assert lines[0] == str(payload["root"] / "bin/liquid-agent")
    assert lines[1].split(":").count(str(payload["root"] / "bin")) == 1
    assert lines[1].split(":")[1] == str(developer.parent)
    assert developer.read_bytes() == original
    assert subprocess.run([str(developer)], capture_output=True, text=True).stdout == "developer-version\n"
    receipt = json.loads((payload["root"] / ".liquid-agent-installation.json").read_text())
    record = receipt["confirmed_command_conflicts"][0]
    assert record["path"] == str(developer.resolve())
    assert str(developer) in record["command_paths"]
    assert record["sha256"] == digest(developer)
    assert record["identity"] == f"{developer.stat().st_dev}:{developer.stat().st_ino}"
    before_profile = zshrc.read_bytes()
    assert install(payload, binaries)[0].returncode == 0
    assert zshrc.read_bytes() == before_profile


@pytest.mark.parametrize("supplied", ["*", "[]", '["relative/liquid-agent"]', '["/not/this/command"]', "null", "{}", '[""]'])
def test_conflict_confirmation_is_exact_not_force_and_leaves_no_partial_root(payload, binaries, supplied):
    developer = foreign_command(payload)
    result, final = install(payload, binaries, "--confirmed-command-conflicts", supplied)
    assert result.returncode != 0 and final["code"] == "command_conflict"
    assert final["command_conflicts"] == [str(developer.resolve())]
    assert not payload["root"].exists()


def test_duplicate_or_incomplete_confirmation_refused(payload, binaries):
    first = foreign_command(payload)
    second = foreign_command(payload, "anaconda3/bin")
    for paths in ([str(first), str(first)], [str(first)]):
        result, final = install(payload, binaries, "--confirmed-command-conflicts", json.dumps(paths))
        assert result.returncode != 0 and final["code"] == "command_conflict"
        assert final["command_conflicts"] == sorted([str(first), str(second)])
        assert not payload["root"].exists()


@pytest.mark.parametrize("change", ["content", "identity", "new-command"])
def test_reinstall_never_inherits_confirmation_for_changed_or_new_binary(payload, binaries, change):
    developer = foreign_command(payload)
    assert install(payload, binaries, *confirmation(developer))[0].returncode == 0
    profile = (payload["home"] / ".zshrc").read_bytes()
    receipt = (payload["root"] / ".liquid-agent-installation.json").read_bytes()
    shim = digest(payload["root"] / "bin/liquid-agent")
    if change == "content":
        developer.write_text("#!/bin/sh\nprintf '%s\\n' changed-developer\n")
    elif change == "identity":
        content = developer.read_bytes()
        developer.rename(developer.with_name("original-kept"))
        developer.write_bytes(content)
        developer.chmod(0o755)
    else:
        foreign_command(payload, ".local/bin")
    result, final = install(payload, binaries)
    assert result.returncode != 0 and final["code"] == "command_conflict"
    assert (payload["home"] / ".zshrc").read_bytes() == profile
    assert (payload["root"] / ".liquid-agent-installation.json").read_bytes() == receipt
    assert digest(payload["root"] / "bin/liquid-agent") == shim
    assert install(payload, binaries, "--confirmed-command-conflicts", json.dumps(final["command_conflicts"]))[0].returncode == 0


@pytest.mark.parametrize("shell", ["zsh", "bash"])
def test_owned_path_dedup_retains_other_entries_order_empties_and_local_variables(payload, binaries, shell):
    assert install(payload, binaries, shell=shell)[0].returncode == 0
    profile = payload["home"] / (".zshrc" if shell == "zsh" else ".bashrc")
    bin_dir = str(payload["root"] / "bin")
    inputs = ["", ":", "::", f"{bin_dir}:{bin_dir}", f":/usr/bin:{bin_dir}::/bin:/usr/bin:{bin_dir}:", "/a quote'`$中文:/a\nnewline::/usr/bin:/bin:"]
    for value in inputs:
        entries = [part for part in value.split(":") if part != bin_dir]
        expected = ":".join([bin_dir, *entries]) if entries else bin_dir
        # Only synthetic profiles are sourced; the caller's local/global sentinel
        # and every nonrelease PATH element, including duplicates, stay byte-exact.
        script = "_lcrc_bin=OWNER; export PATH=" + shlex.quote(value) + "; . " + shlex.quote(str(profile)) + "; . " + shlex.quote(str(profile)) + "; printf '%s' \"$PATH\"; printf '\\n%s' \"$_lcrc_bin\""
        actual = fixture_shell(payload, script, shell=shell, startup=False)
        assert actual.returncode == 0, actual.stderr
        assert actual.stdout == expected + "\nOWNER", (value, actual.stdout, actual.stderr)


@pytest.mark.parametrize("shell", ["zsh", "bash"])
@pytest.mark.parametrize("kind", ["alias", "function", "unknown-file", "changed-confirmed-file", "changed-confirmed-identity", "changed-confirmed-mode"])
def test_runtime_path_preserves_alias_function_and_unknown_or_changed_command(payload, binaries, tmp_path, shell, kind):
    developer = foreign_command(payload)
    assert install(payload, binaries, *confirmation(developer), shell=shell)[0].returncode == 0
    profile = payload["home"] / (".zshrc" if shell == "zsh" else ".bashrc")
    if kind == "alias":
        setup = "alias liquid-agent='printf alias-preserved'"
        check = "alias liquid-agent"
    elif kind == "function":
        setup = "liquid-agent() { printf function-preserved; }"
        check = "liquid-agent"
    else:
        if kind == "unknown-file":
            foreign = tmp_path / "profile-added" / "liquid-agent"
            foreign.parent.mkdir()
            foreign.write_text("#!/bin/sh\nprintf unknown-preserved\n")
            foreign.chmod(0o755)
        else:
            foreign = developer
            if kind == "changed-confirmed-file":
                foreign.write_text("#!/bin/sh\nprintf changed-preserved\n")
            elif kind == "changed-confirmed-identity":
                contents = foreign.read_bytes()
                foreign.rename(foreign.with_name("original-kept"))
                foreign.write_bytes(contents)
                foreign.chmod(0o755)
            else:
                foreign.chmod(0o750)
        setup = "export PATH=" + shlex.quote(str(foreign.parent)) + ":/usr/bin:/bin"
        check = "command -v liquid-agent"
    script = setup + "; before=$PATH; . " + shlex.quote(str(profile)) + "; [ \"$PATH\" = \"$before\" ] || exit 39; " + check
    actual = fixture_shell(payload, script, shell=shell, startup=False)
    assert actual.returncode == 0, actual.stderr
    assert "was preserved" in actual.stderr
    assert str(payload["root"] / "bin/liquid-agent") in actual.stderr
    if kind == "alias": assert "alias-preserved" in actual.stdout
    elif kind == "function": assert actual.stdout == "function-preserved"
    else: assert actual.stdout.strip() == str(foreign)


def test_symlink_command_confirmation_binds_canonical_target_and_preserves_link(payload, binaries, tmp_path):
    real = foreign_command(payload, "toolstore/bin", "developer-real")
    named = payload["home"] / "miniconda3/bin/liquid-agent"
    named.parent.mkdir(parents=True)
    named.symlink_to(real)
    result, final = install(payload, binaries)
    assert final["command_conflicts"] == [str(real.resolve())]
    assert not payload["root"].exists()
    assert install(payload, binaries, *confirmation(real))[0].returncode == 0
    assert named.is_symlink() and named.resolve() == real
    actual = fixture_shell(payload, "command -v liquid-agent", startup=False, path=str(named.parent) + ":/usr/bin:/bin")
    assert actual.stdout.strip() == str(named)
    profile = payload["home"] / ".zshrc"
    actual = fixture_shell(payload, ". " + shlex.quote(str(profile)) + "; command -v liquid-agent", startup=False, path=str(named.parent) + ":/usr/bin:/bin")
    assert actual.stdout.strip() == str(payload["root"] / "bin/liquid-agent"), actual.stderr
    replacement = foreign_command(payload, "replacement/bin", "developer-real")
    named.unlink()
    named.symlink_to(replacement)
    result, final = install(payload, binaries)
    assert result.returncode != 0 and final["code"] == "command_conflict"
    assert named.resolve() == replacement


def test_legacy_inactive_path_block_replaced_only_if_canonical(payload, binaries):
    nonce = "01234567-89AB-CDEF-0123-456789ABCDEF"
    bin_dir = str(payload["root"] / "bin")
    quote = lambda value: "'" + value.replace("'", "'\\''") + "'"
    old = (f"# >>> LIQUID-Agent PATH {nonce} >>>\nif [ -x {quote(bin_dir + '/liquid-agent')} ]; then\n"
           f"  case \":${{PATH}}:\" in\n    *:{quote(bin_dir)}:*) ;;\n"
           f"    *) export PATH={quote(bin_dir)}:\"$PATH\" ;;\n  esac\nfi\n# <<< LIQUID-Agent PATH {nonce} <<<\n")
    for name in (".zprofile", ".zshrc"):
        (payload["home"] / name).write_text("# owner\n" + old)
    result, final = install(payload, binaries)
    assert result.returncode == 0, final
    assert nonce not in (payload["home"] / ".zshrc").read_text()


def test_finder_delete_does_not_reuse_old_confirmation_but_can_replace_inert_new_block(payload, binaries):
    developer = foreign_command(payload)
    assert install(payload, binaries, *confirmation(developer))[0].returncode == 0
    configured = (payload["home"] / ".zshrc").read_bytes()
    shutil.rmtree(payload["root"])
    result, final = install(payload, binaries)
    assert result.returncode != 0 and final["code"] == "command_conflict"
    assert not payload["root"].exists()
    assert (payload["home"] / ".zshrc").read_bytes() == configured
    assert install(payload, binaries, *confirmation(developer))[0].returncode == 0
    assert (payload["home"] / ".zshrc").read_text().count("# >>> LIQUID-Agent PATH") == 1


def test_profile_contents_are_inspected_but_never_executed_by_engine(payload, binaries):
    sentinel = payload["home"] / "profile-executed"
    original = ("/usr/bin/touch " + shlex.quote(str(sentinel)) + "\n").encode()
    (payload["home"] / ".zshrc").write_bytes(original)
    assert install(payload, binaries)[0].returncode == 0
    assert not sentinel.exists()
    assert (payload["home"] / ".zshrc").read_bytes().startswith(original)


def test_inherited_relative_path_conflict_is_canonical_and_requires_confirmation(payload, binaries):
    developer = foreign_command(payload, "inherited-only/bin")
    result, final = install(payload, binaries, path=str(developer.parent) + ":/usr/bin:/bin")
    assert result.returncode != 0 and final["command_conflicts"] == [str(developer.resolve())]
    assert not payload["root"].exists()
    assert install(payload, binaries, *confirmation(developer), path=str(developer.parent) + ":/usr/bin:/bin")[0].returncode == 0
