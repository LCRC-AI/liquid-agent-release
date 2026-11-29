"""Typed scientific contracts; declarations never authorize execution.

These contracts separate a method's scientific scope from its runtime, input,
resource and validation gates. Existing tasks still own authorization, output
directories, cancellation and cache handling.
"""
from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


Text = Annotated[str, Field(min_length=1, max_length=300)]
SHA256 = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
ValidationLevel = Literal["V0", "V1", "V2", "V3", "V4"]
ResourceState = Literal["metadata_only", "partial_payload", "processed_ready", "raw_ready", "reference_ready", "restricted"]
MetadataField = Literal[
    "specimen_type", "molecular_material", "assay_protocol", "library_strategy",
    "representation", "value_scale", "units", "reference_build",
    "annotation_version", "feature_definition_hash", "sample_id", "patient_id",
    "draw_id", "timepoint", "aliquot_id", "batch", "technical_replicate", "input_hash",
]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class ScientificInputMetadata(ContractModel):
    """Unknown metadata remain unknown; each method chooses its required fields."""
    specimen_type: Text | None = None
    molecular_material: Text | None = None
    assay_protocol: Text | None = None
    library_strategy: Text | None = None
    representation: Text | None = None
    value_scale: Text | None = None
    units: Text | None = None
    reference_build: Text | None = None
    annotation_version: Text | None = None
    feature_definition_hash: SHA256 | None = None
    sample_id: Text | None = None
    patient_id: Text | None = None
    draw_id: Text | None = None
    timepoint: Text | None = None
    aliquot_id: Text | None = None
    batch: Text | None = None
    technical_replicate: Text | None = None
    input_hash: SHA256 | None = None


class ModelProvenance(ContractModel):
    architecture_version: Text
    weights_sha256: SHA256
    vocabulary_reference_hash: SHA256
    normalization_spec: Text
    training_domain: Text
    supported_devices: tuple[Literal["cpu", "mps", "cuda"], ...] = ("cpu",)

    @model_validator(mode="after")
    def cpu_required(self) -> "ModelProvenance":
        if "cpu" not in self.supported_devices:
            raise ValueError("A supported CPU route is required; accelerator claims need separate evidence.")
        return self


class InputRequirement(ContractModel):
    field: MetadataField
    accepted_values: tuple[Text, ...] = ()
    explanation: Text


class ResourceRequirement(ContractModel):
    key: Text
    role: Literal["data", "reference", "weights", "software", "oracle"]
    acceptable_states: tuple[ResourceState, ...]

    @model_validator(mode="after")
    def payload_required(self) -> "ResourceRequirement":
        if not self.acceptable_states or any(s in {"metadata_only", "partial_payload", "restricted"} for s in self.acceptable_states):
            raise ValueError("An execution resource must require a complete, explicitly defined payload state.")
        return self


class ResourceReceipt(ContractModel):
    """An immutable record to verify against a file, not a trustable ready flag."""
    key: Text
    role: Literal["data", "reference", "weights", "software", "oracle"]
    relative_path: Text
    state: ResourceState
    sha256: SHA256 | None = None
    expected_bytes: int | None = Field(default=None, ge=1)
    source_url: Text
    source_version: Text
    license_identifier: Text | None = None
    execution_permitted: bool = False
    redistribution_permitted: bool = False

    @model_validator(mode="after")
    def safe_relative_path(self) -> "ResourceReceipt":
        # Check both separators so a manifest created on another platform stays safe.
        raw = self.relative_path.replace("\\", "/")
        path = Path(raw)
        if path.is_absolute() or ".." in path.parts or ":" in raw or not path.parts:
            raise ValueError("Resource paths must be relative and remain within the resource root.")
        return self


class GateFailure(ContractModel):
    category: Literal["implementation", "input", "dependency", "resource", "permission", "validation"]
    key: Text
    reason: Text


class MethodExecutionContract(ContractModel):
    method_id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]+$")]
    implementation_kind: Literal["original_adapter", "port", "independent_reimplementation"] | None = None
    supported_scope: tuple[Text, ...]
    validation_level: ValidationLevel = "V0"
    minimum_execution_validation: ValidationLevel = "V1"
    validation_evidence: tuple[Text, ...] = ()
    inputs: tuple[InputRequirement, ...] = ()
    resources: tuple[ResourceRequirement, ...] = ()
    interpretation_limits: tuple[Text, ...]

    @model_validator(mode="after")
    def evidence_and_identifiers(self) -> "MethodExecutionContract":
        if not self.supported_scope or not self.interpretation_limits:
            raise ValueError("A method must declare its supported scope and interpretation limits.")
        if self.validation_level != "V0" and not self.validation_evidence:
            raise ValueError("Validation beyond guidance needs specific recorded evidence.")
        for keys in ([r.key for r in self.resources], [r.field for r in self.inputs]):
            if len(keys) != len(set(keys)):
                raise ValueError("Each input field and resource must have one unambiguous requirement.")
        return self


class ExecutionReadiness(ContractModel):
    method_id: Text
    validation_level: ValidationLevel
    blockers: tuple[GateFailure, ...]

    @property
    def eligible(self) -> bool:
        """Eligible for the declared research scope; user authorization is separate."""
        return not self.blockers


def verify_resource(requirement: ResourceRequirement, receipt: ResourceReceipt | None,
                    root: Path, *, max_hash_bytes: int = 512 * 1024**2) -> tuple[GateFailure, ...]:
    def failure(category: str, reason: str) -> tuple[GateFailure, ...]:
        return (GateFailure(category=category, key=requirement.key, reason=reason),)

    if receipt is None:
        return failure("resource", "No acquired resource receipt; a landing page or directory is insufficient.")
    if receipt.key != requirement.key or receipt.role != requirement.role:
        return failure("resource", "Resource identity or scientific role does not match the method.")
    if not receipt.execution_permitted or not receipt.license_identifier:
        return failure("permission", "Execution rights are unverified or not permitted for this resource.")
    if receipt.state not in requirement.acceptable_states:
        return failure("resource", f"Resource state {receipt.state} does not meet the required payload scope.")
    if not receipt.sha256:
        return failure("resource", "A verified payload SHA256 is required before execution.")
    try:
        root = root.resolve()
        path = (root / receipt.relative_path.replace("\\", "/")).resolve()
        if not path.is_relative_to(root):
            return failure("resource", "Resource resolves outside its declared root.")
        if not path.is_file():
            return failure("resource", "The declared resource is not an existing file.")
        size = path.stat().st_size
        if not size:
            return failure("resource", "The acquired payload is empty.")
        if receipt.expected_bytes is not None and size != receipt.expected_bytes:
            return failure("resource", "Payload size differs from its recorded download manifest.")
        if size > max_hash_bytes:
            return failure("resource", "Payload exceeds this bounded verification budget; explicit verification is still required.")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024**2), b""):
                digest.update(block)
        if digest.hexdigest() != receipt.sha256:
            return failure("resource", "Payload SHA256 differs from its recorded resource version.")
    except (OSError, RuntimeError) as exc:
        return failure("resource", f"Resource cannot be verified: {type(exc).__name__}.")
    return ()


def assess_execution(contract: MethodExecutionContract, *, code_available: bool,
                     missing_dependencies: tuple[str, ...] = (),
                     metadata: ScientificInputMetadata | None = None,
                     receipts: tuple[ResourceReceipt, ...] = (), resource_root: Path,
                     max_hash_bytes: int = 512 * 1024**2) -> ExecutionReadiness:
    """Use executor-verified facts. Never install packages, download or run code."""
    failures: list[GateFailure] = []
    if not code_available or contract.implementation_kind is None:
        failures.append(GateFailure(category="implementation", key=contract.method_id,
                                    reason="No implemented callable is available for this method."))
    if contract.validation_level == "V0" or int(contract.validation_level[1]) < int(contract.minimum_execution_validation[1]):
        failures.append(GateFailure(category="validation", key=contract.method_id,
                                    reason="The declared scope has not reached its required execution validation level."))
    failures.extend(GateFailure(category="dependency", key=name, reason="Required runtime dependency is unavailable.")
                    for name in missing_dependencies)
    for requirement in contract.inputs:
        value = getattr(metadata, requirement.field, None) if metadata else None
        if value is None or (requirement.accepted_values and value not in requirement.accepted_values):
            failures.append(GateFailure(category="input", key=requirement.field, reason=requirement.explanation))
    by_key: dict[str, ResourceReceipt] = {}
    duplicates = {key for key, count in Counter(r.key for r in receipts).items() if count > 1}
    for receipt in receipts:
        by_key[receipt.key] = receipt
    for requirement in contract.resources:
        if requirement.key in duplicates:
            failures.append(GateFailure(category="resource", key=requirement.key, reason="Conflicting duplicate resource receipts."))
        else:
            failures.extend(verify_resource(requirement, by_key.get(requirement.key), resource_root,
                                            max_hash_bytes=max_hash_bytes))
    return ExecutionReadiness(method_id=contract.method_id, validation_level=contract.validation_level,
                              blockers=tuple(failures))
