"""Scientific execution gates must not become ready from installation alone."""
from dataclasses import replace
import hashlib

import pytest
from pydantic import ValidationError

from liquidbiopsy_agent.methods.contracts import (
    InputRequirement, MethodExecutionContract, ModelProvenance,
    ResourceReceipt, ResourceRequirement, ScientificInputMetadata,
    assess_execution, verify_resource,
)
from liquidbiopsy_agent.methods.registry import (
    MethodAdvice, RequirementStatus, _METHODS, _advice_to_dict,
)


def contract(**changes):
    values = dict(
        method_id="assay_test", implementation_kind="port",
        supported_scope=("Research feature extraction from the declared assay.",),
        validation_level="V1", validation_evidence=("Fixture and input-gate checks.",),
        inputs=(InputRequirement(field="molecular_material", accepted_values=("cfRNA",),
                                 explanation="This method requires cell-free RNA."),),
        interpretation_limits=("Not clinical cancer detection evidence.",),
    )
    values.update(changes)
    return MethodExecutionContract(**values)


def receipt(root, **changes):
    payload = b"reference\n"
    (root / "reference.txt").write_bytes(payload)
    values = dict(key="reference", role="reference", relative_path="reference.txt",
                  state="reference_ready", sha256=hashlib.sha256(payload).hexdigest(),
                  expected_bytes=len(payload), source_url="https://example.org/reference",
                  source_version="1", license_identifier="MIT", execution_permitted=True)
    values.update(changes)
    return ResourceReceipt(**values)


REQUIREMENT = ResourceRequirement(key="reference", role="reference", acceptable_states=("reference_ready",))


def test_v0_cannot_execute_when_code_dependencies_and_inputs_are_present(tmp_path):
    result = assess_execution(contract(validation_level="V0", validation_evidence=()),
                              code_available=True, metadata=ScientificInputMetadata(molecular_material="cfRNA"),
                              resource_root=tmp_path)
    assert not result.eligible
    assert {item.category for item in result.blockers} == {"validation"}


def test_installed_method_does_not_accept_wrong_molecular_material(tmp_path):
    result = assess_execution(contract(), code_available=True,
                              metadata=ScientificInputMetadata(molecular_material="DNA"), resource_root=tmp_path)
    assert not result.eligible
    assert [(item.category, item.key) for item in result.blockers] == [("input", "molecular_material")]


def test_unknown_metadata_is_not_inferred_or_zero_filled(tmp_path):
    result = assess_execution(contract(), code_available=True, resource_root=tmp_path)
    assert not result.eligible and result.blockers[0].key == "molecular_material"
    assert ScientificInputMetadata().model_dump()["patient_id"] is None
    with pytest.raises(ValidationError):
        ScientificInputMetadata(locale="en")


def test_no_callable_and_missing_runtime_are_separate_gaps(tmp_path):
    result = assess_execution(contract(), code_available=False, missing_dependencies=("lmfit",),
                              metadata=ScientificInputMetadata(molecular_material="cfRNA"), resource_root=tmp_path)
    assert {item.category for item in result.blockers} == {"implementation", "dependency"}


@pytest.mark.parametrize("state", ["metadata_only", "partial_payload", "restricted"])
def test_directory_or_metadata_never_satisfies_acquired_payload(tmp_path, state):
    record = receipt(tmp_path, state=state)
    assert verify_resource(REQUIREMENT, record, tmp_path)[0].category == "resource"


def test_resource_requires_actual_unchanged_file_and_explicit_rights(tmp_path):
    record = receipt(tmp_path)
    assert not verify_resource(REQUIREMENT, record, tmp_path)
    (tmp_path / "reference.txt").write_bytes(b"tampered!\n")
    assert verify_resource(REQUIREMENT, record, tmp_path)
    (tmp_path / "reference.txt").unlink()
    assert verify_resource(REQUIREMENT, record, tmp_path)
    assert verify_resource(REQUIREMENT, record.model_copy(update={"execution_permitted": False}), tmp_path)[0].category == "permission"


def test_resource_hash_budget_cannot_silently_mark_large_payload_ready(tmp_path):
    record = receipt(tmp_path)
    assert verify_resource(REQUIREMENT, record, tmp_path, max_hash_bytes=1)


def test_resource_symlink_escape_and_loop_fail_closed(tmp_path):
    resources = tmp_path / "resources"
    resources.mkdir()
    record = receipt(resources)
    (resources / "reference.txt").unlink()
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"reference\n")
    (resources / "reference.txt").symlink_to(outside)
    assert verify_resource(REQUIREMENT, record, resources)
    (resources / "reference.txt").unlink()
    (resources / "reference.txt").symlink_to(resources / "reference.txt")
    assert verify_resource(REQUIREMENT, record, resources)


@pytest.mark.parametrize("name", ["/etc/passwd", "../outside.txt", "..\\outside.txt", "C:\\outside.txt"])
def test_resource_paths_are_portable_and_scoped(tmp_path, name):
    with pytest.raises(ValidationError):
        receipt(tmp_path, relative_path=name)


def test_duplicate_resource_receipts_do_not_choose_arbitrary_version(tmp_path):
    record = receipt(tmp_path)
    result = assess_execution(contract(resources=(REQUIREMENT,)), code_available=True,
                              metadata=ScientificInputMetadata(molecular_material="cfRNA"),
                              receipts=(record, record), resource_root=tmp_path)
    assert not result.eligible and result.blockers[0].key == "reference"


def test_eligible_requires_all_scientific_gates(tmp_path):
    result = assess_execution(contract(resources=(REQUIREMENT,)), code_available=True,
                              metadata=ScientificInputMetadata(molecular_material="cfRNA"),
                              receipts=(receipt(tmp_path),), resource_root=tmp_path)
    assert result.eligible
    assert "authorized" not in result.model_dump()


def test_model_provenance_requires_cpu_and_declared_weights_reference():
    with pytest.raises(ValidationError):
        ModelProvenance(architecture_version="1", weights_sha256="a" * 64,
                        vocabulary_reference_hash="b" * 64, normalization_spec="training only",
                        training_domain="Assay A", supported_devices=("cuda",))


def test_guidance_declaration_survives_runtime_ready_status(monkeypatch):
    import liquidbiopsy_agent.methods.external_tools as external
    from dataclasses import make_dataclass
    Status = make_dataclass("Status", [("ready", bool), ("installed", bool)])
    monkeypatch.setattr(external, "external_tool_status", lambda _: Status(True, True))
    # Existing external method deliberately used to exercise the override path.
    monkeypatch.setattr(external, "get_external_tool_spec_for_method", lambda _: type("Spec", (), {"key": "test"})())
    method = replace(_METHODS[0], execution_contract=contract(validation_level="V0", validation_evidence=()))
    advice = MethodAdvice(method, 1, (), (RequirementStatus("test", "python_module", True, "installed", "none"),))
    payload = _advice_to_dict(advice)
    assert payload["availability"] == "guidance_only"
    assert payload["execution_contract"]["validation_level"] == "V0"


def test_legacy_method_serialization_keeps_its_existing_schema():
    advice = MethodAdvice(next(method for method in _METHODS if method.execution_contract is None), 1, (), ())
    assert "execution_contract" not in _advice_to_dict(advice)
