#!/usr/bin/env python3
"""Disposable unit fixtures for release export gates; not native acceptance."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import shutil

import audit_nuitka_modules
import build_cli_kit
import build_native
import finalize_release
import package_macos
import release_gate
from fixture_paths import directory_link
from release_paths import build_work_root


PASS = {"status": "passed", "model_generation_requests_sent": 0,
        "real_api_credentials_used": False, "temporary_data_removed": True,
        "agent_owned_services_stopped": True}


class GateFixtures(unittest.TestCase):
    def setUp(self):
        parent = build_work_root() / "preflight-records/tests/gate-fixtures"
        parent.mkdir(parents=True, exist_ok=True)
        self.scratch = tempfile.TemporaryDirectory(prefix="g-", dir=parent)
        self.root = Path(self.scratch.name).resolve()
        self.reports = self.root / "reports"
        # Public fixture directories are siblings of a dedicated work root,
        # even when the enclosing scratch area is itself in the release cache.
        work = self.root / "default-work"
        self.work_environment = patch.dict(os.environ, {"LCRC_RELEASE_WORK_DIR": str(work)})
        self.work_environment.start()
        self.default_work = patch.object(package_macos, "WORK", work)
        self.default_work.start()

    def tearDown(self):
        self.default_work.stop()
        self.work_environment.stop()
        self.scratch.cleanup()

    def runner(self, report):
        def invoke(command, **kwargs):
            Path(command[command.index("--report") + 1]).write_text(json.dumps(report), encoding="utf-8")
            return subprocess.CompletedProcess(command, 0)
        return invoke

    def test_fresh_actual_app_command_required(self):
        with patch.object(release_gate.subprocess, "run", side_effect=self.runner(PASS)) as run:
            result = release_gate.require_runtime_acceptance(self.reports, app=self.root / "fixture.app")
        self.assertEqual(json.loads(result.read_text())["status"], "passed")
        self.assertIn("--app", run.call_args.args[0])
        self.assertTrue(run.call_args.kwargs["check"])

    def test_native_binary_and_resources_command_required(self):
        with patch.object(release_gate.subprocess, "run", side_effect=self.runner(PASS)) as run:
            release_gate.require_runtime_acceptance(self.reports, binary=self.root / "fixture.exe", resources=self.root / "runtime")
        self.assertIn("--binary", run.call_args.args[0])
        self.assertIn("--resources", run.call_args.args[0])

    def test_invalid_or_mixed_inputs_rejected(self):
        for kwargs in ({}, {"binary": self.root / "binary"}, {"app": self.root / "app", "binary": self.root / "binary"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                release_gate.require_runtime_acceptance(self.reports, **kwargs)

    def test_stale_success_cannot_survive_runner_failure(self):
        self.reports.mkdir()
        report = self.reports / "app-acceptance.json"
        report.write_text(json.dumps(PASS), encoding="utf-8")
        with patch.object(release_gate.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "fixture")):
            with self.assertRaises(subprocess.CalledProcessError):
                release_gate.require_runtime_acceptance(self.reports, app=self.root / "fixture.app")
        self.assertFalse(report.exists())
        self.assertEqual(len(list(self.reports.glob("app-acceptance.json.previous-*"))), 1)

    def test_success_exit_without_fresh_report_rejected(self):
        with patch.object(release_gate.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)):
            with self.assertRaises(RuntimeError):
                release_gate.require_runtime_acceptance(self.reports, app=self.root / "fixture.app")

    def test_failed_or_incomplete_boundary_report_rejected(self):
        for override in ({"status": "failed"}, {"agent_owned_services_stopped": False},
                         {"real_api_credentials_used": True}, {"model_generation_requests_sent": 1}):
            with self.subTest(override=override), patch.object(release_gate.subprocess, "run", side_effect=self.runner(PASS | override)):
                with self.assertRaises(RuntimeError):
                    release_gate.require_runtime_acceptance(self.reports, app=self.root / "fixture.app")

    def test_mac_wrapper_failure_never_calls_either_exporter(self):
        work = self.root / "work"
        tools = self.root / "tools"
        python = tools / "python/macos-arm64/venv/bin/python"
        python.parent.mkdir(parents=True)
        python.touch()
        argv = ["package_macos.py", "--skip-setup", "--skip-frontend", "--with-app-installer", "--",
                "--output-dir", str(self.root / "output"), "--codex-bin", str(self.root / "codex")]
        with patch.object(package_macos, "WORK", work), patch.object(package_macos, "TOOLS", tools), patch.object(package_macos.sys, "argv", argv), \
             patch.object(package_macos.sys, "platform", "darwin"), patch.object(package_macos.platform, "machine", return_value="arm64"), \
             patch.object(package_macos.subprocess, "check_output", return_value="3.12"), \
             patch.object(package_macos, "run") as run, \
             patch.object(package_macos, "require_runtime_acceptance", side_effect=RuntimeError("fixture native acceptance failed")), \
             patch.object(package_macos.common, "export_archives") as archive, \
             patch.object(package_macos, "export_distribution") as public_export:
            with self.assertRaisesRegex(RuntimeError, "acceptance failed"):
                package_macos.main()
        self.assertEqual(len(run.call_args_list), 1)
        self.assertIn("build_macos.py", " ".join(run.call_args.args[0]))
        self.assertIn("--no-app-archives", run.call_args.args[0])
        archive.assert_not_called()
        public_export.assert_not_called()

    def test_mac_final_distribution_precedes_cleanup_and_build_output_is_private(self):
        work, tools, public = self.root / "work", self.root / "tools", self.root / "public"
        python = tools / "python/macos-arm64/venv/bin/python"
        python.parent.mkdir(parents=True)
        python.touch()
        events = []
        argv = ["package_macos.py", "--skip-setup", "--skip-frontend", "--",
                "--version", "unit-fixture", "--output-dir", str(public), "--codex-bin", str(self.root / "codex")]
        with patch.object(package_macos, "WORK", work), patch.object(package_macos, "TOOLS", tools), \
             patch.object(package_macos.sys, "argv", argv), patch.object(package_macos.sys, "platform", "darwin"), \
             patch.object(package_macos.platform, "machine", return_value="arm64"), \
             patch.object(package_macos.subprocess, "check_output", return_value="3.12"), \
             patch.object(package_macos, "run") as run, \
             patch.object(package_macos, "require_runtime_acceptance", return_value=self.root / "app-report"), \
             patch.object(package_macos, "require_installed_posix_kit_acceptance", return_value=(self.root / "installed", self.root / "lifecycle")), \
             patch.object(package_macos, "promote_accepted_kit"), \
             patch.object(package_macos, "finalize", side_effect=lambda *a, **kw: events.append("finalize") or {"artifact_binding": {"native_sha256": "b" * 64}, "compiled_native_input_sha256": "a" * 64}), \
             patch.object(package_macos, "export_distribution", side_effect=lambda *a, **kw: events.append("export") or {"fixture": True}) as export, \
             patch.object(package_macos, "cleanup_release_build", side_effect=lambda *a, **kw: events.append("cleanup") or {"records": str(self.root)} ) as cleanup, \
             patch.object(package_macos, "cleanup_compiler_output", side_effect=lambda *a, **kw: events.append("compiler") or {"status": "removed"}) as compiler_cleanup:
            package_macos.main()
        private = work / "artifacts/vunit-fixture/macos-arm64"
        command = run.call_args_list[0].args[0]
        self.assertEqual(command[command.index("--output-dir") + 1], str(private))
        export.assert_called_once_with(private, public)
        cleanup.assert_called_once_with(private, public, {"fixture": True}, preserve_names=())
        compiler_cleanup.assert_called_once_with(work, "a" * 64)
        self.assertEqual(events, ["finalize", "export", "cleanup", "compiler"])

    def test_mac_invalid_kit_path_rejected_before_compilation(self):
        work, tools = self.root / "work", self.root / "tools"
        python = tools / "python/macos-arm64/venv/bin/python"
        python.parent.mkdir(parents=True)
        python.touch()
        alias = self.root / "alias"
        directory_link(alias, self.root)
        for target in (self.root / "unrelated-kit", alias / ".." / "unrelated-kit"):
            argv = ["package_macos.py", "--skip-setup", "--skip-frontend", "--cli-output-dir", str(target), "--",
                    "--output-dir", str(self.root / "public"), "--codex-bin", str(self.root / "codex")]
            with self.subTest(target=target), patch.object(package_macos, "WORK", work), patch.object(package_macos, "TOOLS", tools), \
                 patch.object(package_macos.sys, "argv", argv), patch.object(package_macos.sys, "platform", "darwin"), \
                 patch.object(package_macos.platform, "machine", return_value="arm64"), \
                 patch.object(package_macos.subprocess, "check_output", return_value="3.12"), \
                 patch.object(package_macos, "run") as run:
                with self.assertRaises(SystemExit) as result:
                    package_macos.main()
            self.assertEqual(result.exception.code, 2)
            run.assert_not_called()

    def test_native_failure_never_calls_kit_exporter(self):
        argv = ["build_native.py", "--target", "windows-x64", "--codex-vendor", str(self.root / "vendor"),
                "--work-dir", str(self.root / "work"), "--output-dir", str(self.root / "output")]
        with patch.object(build_native.sys, "argv", argv), patch.object(build_native.sys, "version_info", (3, 12)), \
             patch.object(build_native, "validate_platform"), patch.object(build_native.common, "dependency_records", return_value=[]), \
             patch.object(build_native.importlib.metadata, "version", return_value="fixture"), \
             patch.object(build_native.common, "compile_application", return_value=self.root / "dist"), \
             patch.object(build_native, "assemble_resources", return_value=self.root / "runtime"), \
             patch.object(build_native, "require_runtime_acceptance", side_effect=RuntimeError("fixture native acceptance failed")), \
             patch.object(build_native, "windows_kit") as exporter:
            with self.assertRaisesRegex(RuntimeError, "acceptance failed"):
                build_native.main()
        exporter.assert_not_called()

    def test_native_assemble_only_is_intermediate_not_final_kit(self):
        argv = ["build_native.py", "--target", "windows-x64", "--assemble-only", "--codex-vendor", str(self.root / "vendor"),
                "--work-dir", str(self.root / "work"), "--output-dir", str(self.root / "output")]
        with patch.object(build_native.sys, "argv", argv), patch.object(build_native.sys, "version_info", (3, 12)), \
             patch.object(build_native, "validate_platform"), patch.object(build_native.common, "dependency_records", return_value=[]), \
             patch.object(build_native.importlib.metadata, "version", return_value="fixture"), \
             patch.object(build_native, "assemble_resources", return_value=self.root / "runtime"), \
             patch.object(build_native, "require_runtime_acceptance") as gate, \
             patch.object(build_native, "windows_kit") as exporter:
            build_native.main()
        gate.assert_not_called()
        exporter.assert_not_called()

    def audit_input(self, *, missing=(), completion="yes"):
        package = self.root / "langchain_core"
        (package / "embeddings").mkdir(parents=True)
        (package / "embeddings/__init__.py").write_text(
            '_dynamic_imports = {"Embeddings": "embeddings", "fake": "__module__"}\n', encoding="utf-8")
        names = audit_nuitka_modules.REQUIRED | {"langchain_core.embeddings.embeddings", "langchain_core.embeddings.fake"}
        report = ET.Element("nuitka-compilation-report", completion=completion, nuitka_version="unit-fixture")
        for name in sorted(names - set(missing)):
            ET.SubElement(report, "module", name=name, kind="CompiledPythonModule")
        xml = self.root / "fixture-report.xml"
        ET.ElementTree(report).write(xml)
        return xml, package

    def test_lazy_map_audit_uses_module_tags_not_import_mentions(self):
        xml, package = self.audit_input(missing={"langchain_core.embeddings.fake"})
        tree = ET.parse(xml)
        ET.SubElement(tree.getroot(), "module_usage", name="langchain_core.embeddings.fake")
        tree.write(xml)
        with self.assertRaisesRegex(RuntimeError, "embeddings.fake"):
            audit_nuitka_modules.audit(xml, self.reports / "audit.json", package_root=package)
        self.assertEqual(json.loads((self.reports / "audit.json").read_text())["status"], "failed")

    def test_lazy_map_audit_excludes_testing_alias_false_positives(self):
        xml, package = self.audit_input()
        result = audit_nuitka_modules.audit(xml, self.reports / "audit.json", package_root=package)
        self.assertEqual(result["status"], "passed")
        self.assertNotIn("numpy.testing", result["required_modules"])
        self.assertNotIn("scipy.optimize._moduleTNC", result["required_modules"])

    def test_incomplete_compiler_report_cannot_satisfy_module_audit(self):
        xml, package = self.audit_input(completion="no")
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            audit_nuitka_modules.audit(xml, self.reports / "audit.json", package_root=package)

    def finalizer_input(self, compiled_input=None):
        output = self.root / "release"
        cli = output / "cli-kit"
        kit = cli / "fixture-kit"
        runtime = kit / "runtime"
        build = {"version": "unit-fixture", "platform": "macos-arm64", "built_at": "fixture-time",
                 "compilation_inputs_sha256": "fixture-compile", "source_tree_sha256": "fixture-source"}
        if compiled_input is not None:
            build["compiled_native_input_sha256"] = compiled_input
        for path in ("native", "frontend/dist/docs", "skills", "ref", "configs", "templates"):
            (runtime / path).mkdir(parents=True)
        for path in ("native/liquid-agent", "frontend/dist/index.html", "configs/default.yaml", "templates/report.html.j2"):
            (runtime / path).write_text("Disposable unit fixture, not a native product.", encoding="utf-8")
        (runtime / "build-info.json").write_text(json.dumps(build), encoding="utf-8")
        (kit / "bin").mkdir()
        (kit / "bin/liquid-agent").write_text("Disposable fixture launcher", encoding="utf-8")
        (kit / "manifest.json").write_text(json.dumps(build | {"release_id": "fixture-123456789abc"}), encoding="utf-8")
        (kit / "RUNTIME-INVENTORY").write_text(build_cli_kit.runtime_inventory_text(runtime), encoding="utf-8")
        records = [(path.relative_to(kit).as_posix(), finalize_release.digest(path)) for path in sorted(kit.rglob("*")) if path.is_file()]
        (kit / "SHA256SUMS").write_text("".join(f"{checksum}  {relative}\n" for relative, checksum in records), encoding="utf-8")
        archive = cli / "fixture.zip"
        archive.write_bytes(b"Disposable unit fixture, not a ZIP or native product.")
        (cli / "manifest.json").write_text(json.dumps({"kit": str(kit), "release_id": "fixture-123456789abc",
            "archives": {archive.name: finalize_release.digest(archive)}}), encoding="utf-8")
        shutil.copytree(runtime, output / "LIQUID-Agent.app/Contents/Resources/liquid-agent")
        (output / "manifest.json").write_text(json.dumps({"name": "LIQUID-Agent", "version": "unit-fixture",
            "platform": "macos-arm64", "native_app": "LIQUID-Agent.app", "files": []}), encoding="utf-8")
        self.reports.mkdir()
        accepted = PASS | {"path_without_python_node": True, "doctor": {"status": "ok", "packaged": True, "build": build}}
        accepted |= {name: {"unit_fixture": True} for name in ("cli_analysis", "cli_rna_contrast", "cli_matrix_ml", "codex", "web", "restart", "browser_close")}
        app = self.reports / "app.json"
        installed = self.reports / "installed.json"
        app.write_text(json.dumps(accepted), encoding="utf-8")
        installed.write_text(json.dumps(accepted | {"artifact_binding": finalize_release.artifact_binding(kit) | {"kit_path": str(kit)}}), encoding="utf-8")
        return output, cli, kit, archive, app, installed

    def test_finalizer_preserves_compiled_input_identity_when_signing_changes_output(self):
        output, cli, _, _, app, installed = self.finalizer_input(compiled_input="a" * 64)
        result = finalize_release.finalize(output, cli, app, installed)
        self.assertEqual(result["compiled_native_input_sha256"], "a" * 64)
        self.assertNotEqual(result["artifact_binding"]["native_sha256"], "a" * 64)

    def test_finalizer_rejects_changed_compiled_input_record(self):
        output, cli, _, _, app, installed = self.finalizer_input(compiled_input="a" * 64)
        manifest = output / "manifest.json"
        changed = json.loads(manifest.read_text()) | {"compiled_native_input_sha256": "b" * 64}
        manifest.write_text(json.dumps(changed))
        original = manifest.read_bytes()
        with self.assertRaisesRegex(ValueError, "compilation input differs"):
            finalize_release.finalize(output, cli, app, installed)
        self.assertEqual(manifest.read_bytes(), original)

    def test_finalizer_records_exact_current_archive_and_both_reports(self):
        output, cli, _, archive, app, installed = self.finalizer_input()
        result = finalize_release.finalize(output, cli, app, installed)
        self.assertEqual(result["release_status"], "accepted")
        self.assertEqual(result["files"][0]["name"], "cli-kit/fixture.zip")
        self.assertEqual(set(result["release_acceptance"]), {"app", "installed_cli_kit"})
        self.assertIn(finalize_release.digest(archive), (output / "SHA256SUMS").read_text())

    def test_finalizer_rejects_archive_tamper_without_metadata_changes(self):
        output, cli, _, archive, app, installed = self.finalizer_input()
        original = (output / "manifest.json").read_bytes()
        archive.write_bytes(b"Tampered disposable fixture")
        with self.assertRaisesRegex(ValueError, "archive changed"):
            finalize_release.finalize(output, cli, app, installed)
        self.assertEqual((output / "manifest.json").read_bytes(), original)
        self.assertFalse((output / "SHA256SUMS").exists())

    def test_finalizer_rejects_wrong_launcher_binding(self):
        output, cli, _, _, app, installed = self.finalizer_input()
        report = json.loads(installed.read_text())
        report["artifact_binding"]["launcher_sha256"] = "0" * 64
        installed.write_text(json.dumps(report), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "exact kit and launcher"):
            finalize_release.finalize(output, cli, app, installed)

    def test_finalizer_rejects_pending_installation_lifecycle(self):
        output, cli, kit, _, app, installed = self.finalizer_input()
        lifecycle = self.reports / "installation.json"
        lifecycle.write_text(json.dumps({"status": "pending_full_acceptance", "artifact_binding": finalize_release.artifact_binding(kit)}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "uninstallation acceptance did not pass"):
            finalize_release.finalize(output, cli, app, installed, installer_report=lifecycle)

    @unittest.skipUnless(sys.platform == "darwin", "Disposable native POSIX shell fixture runs on this Mac host only")
    def test_installed_gate_lifecycle_uses_real_owned_fixture_installer(self):
        _, _, original, _, _, _ = self.finalizer_input()
        runtime = original / "runtime"
        (runtime / "native/liquid-agent").chmod(0o755)
        candidate = self.root / "candidate"
        build_cli_kit.create_kit(None, candidate, "unit-fixture", resources=runtime)
        def fake_full_runtime(report_directory, **kwargs):
            self.assertTrue(kwargs["binary"].name == "liquid-agent")
            self.assertIn("isolated-prefix", str(kwargs["binary"]))
            report = report_directory / kwargs["report_name"]
            report.write_text(json.dumps(PASS | {"unit_fixture": True}), encoding="utf-8")
            return report
        with patch.object(release_gate, "require_runtime_acceptance", side_effect=fake_full_runtime):
            installed, lifecycle = release_gate.require_installed_posix_kit_acceptance(candidate, self.reports)
        result = json.loads(lifecycle.read_text())
        self.assertEqual(result["status"], "passed")
        self.assertTrue(result["installation"]["same_version_reinstall_passed"])
        self.assertTrue(result["uninstall"]["independent_user_data_preserved"])
        self.assertTrue(result["cleanup"]["temporary_root_removed"])
        self.assertTrue(json.loads(installed.read_text())["artifact_binding"]["installed_version_files_match_original_kit"])

    def test_failed_candidate_is_not_promoted(self):
        candidate = self.root / "candidate"
        candidate.mkdir()
        target = self.root / "final-kit"
        with self.assertRaises(ValueError):
            package_macos.promote_accepted_kit(candidate, self.root)
        self.assertTrue(candidate.exists())
        self.assertFalse(target.exists())

    def test_packaging_separates_public_destination_from_private_builder_arguments(self):
        public = self.root / "public packages"
        private = self.root / "private build"
        internal, destination, arguments = package_macos.build_layout(
            ["--output-dir", str(public), "--version", "unit-fixture", "--jobs", "2"],
            "unit-fixture", private,
        )
        self.assertEqual(destination, public)
        self.assertEqual(internal, private)
        self.assertEqual(arguments[-2:], ["--output-dir", str(private)])
        self.assertNotIn(str(public), arguments)
        self.assertIn("--jobs", arguments)

    def test_packaging_rejects_build_files_inside_distribution_and_symlink_outputs(self):
        public = self.root / "public"
        with self.assertRaisesRegex(ValueError, "must be separate"):
            package_macos.build_layout(["--output-dir", str(public)], "unit-fixture", public / "private")
        actual = self.root / "actual"
        actual.mkdir()
        link = self.root / "linked"
        directory_link(link, actual)
        with self.assertRaisesRegex(ValueError, "symbolic-link ancestors"):
            package_macos.build_layout(["--output-dir", str(link / "release")], "unit-fixture", self.root / "private")


if __name__ == "__main__":
    unittest.main()
