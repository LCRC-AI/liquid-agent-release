"""Failure evidence stays useful on native Windows without weakening release gates."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path

import pytest


@pytest.fixture
def acceptance():
    source = Path(__file__).resolve().parents[1] / "scripts/release_acceptance.py"
    spec = importlib.util.spec_from_file_location("acceptance_diagnostic_fixtures", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_nested_diagnostic_credentials_are_redacted_without_mutating_original(acceptance):
    original = {"session": {"llm_api_key": "private-original", "messages": [
        {"authorization": "private-header", "content": "Provider said AIzaSecretFixture"}]},
        "task_result": {"success": False, "error": "Synthetic task failed"}}
    before = json.dumps(original)
    result = acceptance._acceptance_diagnostic_value(original)
    assert json.dumps(original) == before
    assert result["session"]["llm_api_key"] == "[redacted]"
    assert result["session"]["messages"][0]["authorization"] == "[redacted]"
    assert "AIzaSecretFixture" not in json.dumps(result)
    assert result["task_result"] == original["task_result"]


@pytest.mark.skipif(os.name != "nt", reason="Actual Windows extended-path visibility")
def test_extended_diagnostic_finds_owned_long_output_and_preserves_data(acceptance, tmp_path):
    root = tmp_path / "lra-diagnostics"
    root.mkdir()
    data = root / "user-data"
    data.mkdir()
    output = data / ("conversation-" + "a" * 94) / ("workspace-" + "b" * 94) / "quantification.csv"
    assert len(str(output)) > 300
    native = acceptance._windows_extended_cleanup_path(output)
    os.makedirs(os.path.dirname(native))
    content = b"sample,estimated_copies\nsynthetic,1.0\n"
    with open(native, "xb") as stream:
        stream.write(content)
    credentials = data / "credentials"
    credentials.mkdir()
    secret = credentials / "llm_config.json"
    secret.write_text('{"api_key":"secret-must-not-be-read"}')
    result = acceptance.acceptance_output_diagnostics(data)
    assert result["extended_quantification"] == [{
        "path": str(output.relative_to(data)), "bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(), "path_characters": len(str(output))}]
    assert not result["extended_errors"] and not result["capped"]
    assert "secret-must-not-be-read" not in json.dumps(result)
    assert os.stat(native).st_size == len(content) and secret.is_file()
    acceptance.remove_acceptance_temporary_data(root)
    assert not root.exists()
