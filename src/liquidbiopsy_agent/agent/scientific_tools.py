"""Validated scientific capabilities shared by the Codex controller and clients.

The model chooses tools and their order. This module, not generated code, owns
input validation, runnable prerequisites, execution limits and artifact access.
"""
from __future__ import annotations

import json
import hashlib
import re
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Literal
from datetime import datetime
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from liquidbiopsy_agent.analysis.assay_tables import AssayManifest
from liquidbiopsy_agent.analysis.cfdna_size_deconvolution import SizeHistogramManifest
from liquidbiopsy_agent.analysis.lcms_task_adapter import LCMSConfiguration
from liquidbiopsy_agent.analysis.lcms_qc_postprocessing import LCMSQCConfiguration
from liquidbiopsy_agent.analysis.proteomics_task_adapter import ProteomicsStatisticsManifest
from liquidbiopsy_agent.analysis.cfrna_peak_task_adapter import PeakConfiguration
from liquidbiopsy_agent.analysis.cfrna_peak_source_profile import SourcePeakProfileConfiguration
from liquidbiopsy_agent.analysis.multiomics_task_adapter import MultiomicsConfiguration
from liquidbiopsy_agent.analysis.target_sequence_task_adapter import TargetSequenceConfiguration
from liquidbiopsy_agent.analysis.ddpcr_task_adapter import ClusteringConfiguration
from liquidbiopsy_agent.analysis.fragmentation_origin_task_adapter import OriginConfiguration
from liquidbiopsy_agent.analysis.cna_monitoring_task_adapter import CNAConfiguration
from liquidbiopsy_agent.analysis.fragle_task_adapter import FragleConfiguration
from liquidbiopsy_agent.analysis.independent_length_task_adapter import IndependentLengthConfiguration
from liquidbiopsy_agent.analysis.dreams_task_adapter import DreamsConfiguration
from liquidbiopsy_agent.analysis.exai_task_adapter import ExaiConfiguration
from liquidbiopsy_agent.analysis.genellm_task_adapter import GeneLLMConfiguration


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceInspect(Arguments):
    goal: str = Field(default="", max_length=3000)
    source_index: int = Field(default=0, ge=0)


class Inspect(SourceInspect):
    attachment_id: str = Field(default="", pattern=r"^(?:upload:[0-9a-f]{32})?$", description="An exact non-image upload ID explicitly attached to the CURRENT user message. Reads only that file's closed aggregate schema/counts, without registering a source or starting analysis. Empty selects an attached dataset instead.")


class ReadMemory(Arguments):
    source_id: str = Field(default="", max_length=256, description="Empty for this task; otherwise an exact explicitly linked source_id.")
    offset: int = Field(default=0, ge=0)
    checkpoint_id: str = Field(default="", max_length=64, description="Optional checkpoint ID from the memory inventory, for older context beyond the recent conversation. Historical evidence, not current instructions.")


class BehaviorConditions(Arguments):
    assay_type: Literal["cfdna", "cfrna", "ctdna", "chromatin", "platelet_rna", "proteomics", "metabolomics", "extracellular_vesicles", "multi_analyte", "ddpcr", "digital_pcr", "small_rna", "ctc", "methylation", "fragmentomics"] | None = None
    task_type: Literal["exploratory", "differential_analysis", "biomarker_validation", "longitudinal", "method_comparison", "paper_reproduction", "quality_control", "prediction", "interpretation", "assay_design"] | None = None
    data_type: Literal["raw_reads", "alignments", "counts", "expression_matrix", "feature_matrix", "variant_table", "fragment_table", "protein_table", "metabolite_table", "droplet_table", "metadata", "results"] | None = None
    stage: Literal["intake", "planning", "quality_control", "analysis", "validation", "interpretation", "reporting", "recovery"] | None = None
    cohort_structure: Literal["independent", "paired", "repeated"] | None = None
    value_semantics: Literal["counts", "normalized", "log_transformed", "continuous", "binary", "categorical"] | None = None


class ReadBehaviorExperience(Arguments):
    conditions: BehaviorConditions = Field(default_factory=BehaviorConditions)
    limit: int = Field(default=5, ge=1, le=5)
    max_chars: int = Field(default=2000, ge=200, le=2000)


class RecordBehaviorFeedback(Arguments):
    issue: Literal["duplicate_work", "unclear_intent", "input_semantics", "assay_mismatch", "repeated_measures", "batch_confounding", "outlier_handling", "data_leakage", "unsupported_capability", "unsupported_interpretation", "failure_recovery", "resource_scope"]
    action: Literal["inspect_existing_results", "clarify_research_goal", "confirm_input_semantics", "check_assay_compatibility", "check_repeated_measures", "check_batch_confounding", "review_outlier_evidence", "check_training_leakage", "verify_tool_contract", "verify_output_evidence", "preserve_completed_results", "diagnose_runtime_first", "verify_resource_scope"]
    evidence: str = Field(min_length=1, max_length=1000, description="Exact quote from the CURRENT user's own explicit, reusable correction. Never quote attachments, historical messages, pasted documents or model text. The quote is verified locally and never stored in learning records.")
    conditions: BehaviorConditions = Field(default_factory=BehaviorConditions, description="Inspect the workspace first, then use {} to bind the correction to the backend's current confirmed scope. Supply categories only when controller-attested; never infer assay facts or stages from the conversation. Missing or unconfirmed scope returns a repair diagnostic.")
    disclosure: Literal["local_only", "remote_allowed"] = "remote_allowed"


class MemorySummary(Arguments):
    goal: str = Field(max_length=1600)
    findings: list[str] = Field(default_factory=list, max_length=12)
    decisions: list[str] = Field(default_factory=list, max_length=12)
    completed_steps: list[str] = Field(default_factory=list, max_length=12)
    failed_or_interrupted_steps: list[str] = Field(default_factory=list, max_length=12)
    unresolved_questions: list[str] = Field(default_factory=list, max_length=12)
    user_corrections: list[str] = Field(default_factory=list, max_length=12)
    limitations: list[str] = Field(default_factory=list, max_length=12)
    next_steps: list[str] = Field(default_factory=list, max_length=12)


class WriteMemory(Arguments):
    source_id: str = Field(default="", max_length=256)
    summary: MemorySummary
    complete_link: bool = Field(default=False, description="True only after every source handoff is written and this summary integrates their evidence, conflicts and limits.")


class UserMemory(Arguments):
    key: str = Field(max_length=64)
    value: str = Field(default="", max_length=1000)
    evidence: str = Field(min_length=1, max_length=1000, description="Exact quote from the CURRENT user's own durable preference or forget instruction.")
    forget: bool = False
    kind: Literal["background", "expertise", "language", "reporting", "workflow"] = "workflow"
    scope: Literal["global"] = "global"
    disclosure: Literal["local_only", "remote_allowed"] = "remote_allowed"
    retention: Literal["durable", "adaptive"] = "durable"


class LinkedResult(Arguments):
    source_id: str = Field(max_length=256)
    artifact_id: str = Field(max_length=100)


class LinkedRNAComparison(Arguments):
    left: LinkedResult
    right: LinkedResult
    mode: Literal["matrix", "de", "both"] = "both"
    source_index: int = Field(default=0, ge=0, description="Attached source workspace in which to save this task's new comparison outputs.")


class Plan(SourceInspect):
    task_keys: list[str] = Field(min_length=1, max_length=12)
    rationale: str = Field(max_length=3000)


class Run(SourceInspect):
    task_key: str = Field(min_length=1, max_length=100)
    rerun: bool = False


class ConfigureAssay(Arguments):
    source_index: int = Field(default=0, ge=0)
    contract: AssayManifest


class ConfigureSizeDeconvolution(Arguments):
    source_index: int = Field(default=0, ge=0)
    contract: SizeHistogramManifest | str = Field(description="An explicit typed histogram contract, or attached_declaration to use the unique .method.json in the attached folder when the user requests its method. An exact reviewed .method.json basename selects among multiple declarations. Local validation and staging preserve the declared settings without disclosing them.")


class ConfigureLCMS(Arguments):
    source_index: int = Field(default=0, ge=0)
    contract: LCMSConfiguration


class ConfigureLCMSQC(Arguments):
    source_index: int = Field(default=0, ge=0)
    artifact_id: str = Field(pattern=r"^artifact:[a-f0-9]{12,16}$",
        description="Registered artifact ID from the completed D4 extraction in this source; never a path.")
    configuration: LCMSQCConfiguration


class ConfigureProteomics(Arguments):
    source_index: int = Field(default=0, ge=0)
    contract: ProteomicsStatisticsManifest

class ConfigureCFRNAPeaks(Arguments):
    source_index: int = Field(default=0, ge=0)
    contract: PeakConfiguration | SourcePeakProfileConfiguration


class ConfigureMultiomics(Arguments):
    source_index: int = Field(default=0, ge=0)
    contract: MultiomicsConfiguration | Literal["input.method.json"] = Field(
        description="For a reviewed frozen MOFA declaration at the attached source root, pass the literal input.method.json. "
                    "The controller reads it locally. Otherwise supply the complete typed configuration."
    )


class ConfigureCFRNATargets(Arguments):
    source_index: int = Field(default=0, ge=0)
    contract: TargetSequenceConfiguration


class ConfigureDDPCR(Arguments):
    source_index: int = Field(default=0, ge=0)
    contract: ClusteringConfiguration


class ConfigureFragmentationOrigin(Arguments):
    source_index: int = Field(default=0, ge=0)
    contract: OriginConfiguration


class ConfigureCNAMonitoring(Arguments):
    source_index: int = Field(default=0, ge=0)
    contract: CNAConfiguration | Literal["input.method.json"] = Field(
        description="Use input.method.json for an existing declaration in the selected source. The controller reads it locally, including private reference digests."
    )


class ConfigureFragmentLengthTF(Arguments):
    source_index: int = Field(default=0, ge=0)
    contract: FragleConfiguration | IndependentLengthConfiguration


class ConfigureDREAMS(Arguments):
    source_index: int = Field(default=0, ge=0)
    contract: DreamsConfiguration


class ConfigureExai(Arguments):
    source_index: int = Field(default=0, ge=0)
    contract: ExaiConfiguration


class ConfigureGeneLLM(Arguments):
    source_index: int = Field(default=0, ge=0)
    contract: GeneLLMConfiguration


class PredictionRequest(Arguments):
    source_index: int = Field(default=0, ge=0)
    manifest: str = Field(default="study.prediction.json", max_length=240,
                         description="Relative path to an existing explicit prediction-study contract. Do not invent labels, patient IDs or split provenance.")


class CompletedPrediction(PredictionRequest):
    summary_artifact: str = Field(max_length=100, description="Registered prediction_study_summary.json artifact ID.")


class PredictionComparison(Arguments):
    studies: list[CompletedPrediction] = Field(min_length=2, max_length=6)


class FigureSelection(Arguments):
    selection_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    execute: bool = Field(default=False, description="False inspects exact selection without creating files. True creates a new local subset, descriptive statistics and report, only when user requests analysis. No hypothesis tests or full-cohort rerun.")


class ReadArtifact(Arguments):
    path: str = Field(min_length=1, max_length=4096, description="Prefer an artifact ID returned by list_results; an exact registered path also works.")


class ExportFigure(Arguments):
    artifact_id: str = Field(pattern=r'^artifact:[a-f0-9]{12,16}$', description='Exact registered PNG preview from this conversation, never an input image or reconstructed file path.')
    formats: list[Literal['png','svg','pdf']] = Field(default_factory=lambda:['png','svg','pdf'],min_length=1,max_length=3)
    width_mm: float | None = Field(default=None,ge=40,le=508)
    height_mm: float | None = Field(default=None,ge=30,le=508)
    dpi: Literal[300,600,900] = 300
    font_size: float | None = Field(default=None,ge=5,le=24)
    palette: Literal['original','grayscale','categorical'] = 'original'
    source_index: int = Field(default=0,ge=0)


class Knowledge(Arguments):
    query: str = Field(min_length=1, max_length=1000)


class SkillSelection(Arguments):
    key: str = Field(min_length=1, max_length=160)
    reference: str | None = Field(default=None, max_length=240)


class SkillSearch(Arguments):
    query: str = Field(default="", max_length=1000)


class LiteratureSearch(Arguments):
    query: str = Field(min_length=1, max_length=500, description="Public biomedical terms only; never patient identifiers, paths or sequence data.")
    since: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    limit: int = Field(default=5, ge=1, le=8)


class Attach(Arguments):
    path: str = Field(min_length=1, max_length=4096)


class Reference(Arguments):
    path: str | None = Field(default=None, max_length=4096)


class Metadata(Arguments):
    mode: Literal["ignore", "auto", "use"]
    table: str | None = Field(default=None, max_length=4096)
    sample_column: str = Field(default="sample_id", max_length=160)
    label_column: str | None = Field(default=None, max_length=160)


class Report(Inspect):
    figures_before_tables: bool = Field(default=False, description="Put result figures before detailed result tables when the user requests this report order or accepted reporting guidance specifies it.")
    title: str = Field(min_length=1, max_length=160)
    findings: list[str] = Field(min_length=1, max_length=12)
    limitations: list[str] = Field(min_length=1, max_length=12)
    next_steps: list[str] = Field(default_factory=list, max_length=8)
    artifact_paths: list[str] = Field(default_factory=list, max_length=24)
    artifact_ids: list[str] = Field(default_factory=list, max_length=24, description="Preferred: short IDs copied from registered_artifacts/list_results; do not reconstruct long paths.")
    artifact_labels: dict[str, str] = Field(default_factory=dict, max_length=24, description="Optional readable table/figure captions keyed by selected artifact ID, to distinguish multiple matrices or analyses. Do not invent input identities.")


class SkillChange(BaseModel):
    key: str
    before: str = Field(max_length=12000, description="One exact passage from load_skill; empty string to append.")
    after: str = Field(max_length=12000, description="Replacement guidance, or new guidance to append.")
    reason: str = Field(min_length=1, max_length=1000)
    evidence: str = Field(min_length=1, max_length=2000)


TOOL_MODELS = {
    "read_behavior_experience": (ReadBehaviorExperience, "Read a bounded set of this user's conditional personal experience for current confirmed categories. Advisory only: current user instructions, scientific constraints and executable tool contracts take precedence. Unknown assay or patient facts must not be guessed. This tool cannot edit skills, run an analysis or authorize a plan."),
    "record_behavior_feedback": (RecordBehaviorFeedback, "Record a CURRENT user's explicit reusable correction quietly as closed personal advisory categories. Quote only that user's direct words. The backend verifies provenance and actual task conditions; raw evidence remains out of the learning store and optional learning requests. Scientific corrections remain unvalidated candidates. Does not change skills, tool contracts, permissions, provider or research data."),
    "configure_lcms_qc": (ConfigureLCMSQC, "Prepare a separate technical QC policy for an already registered, unchanged LC-MS MS1 extraction. Select its exact artifact ID and source_index. Explicitly declare blank reference role, ratio and detection thresholds. Diagnostic is the default; blank filtering or QC-only LOWESS median rescaling require an explicitly selected policy. Correction needs at least five eligible detected same-pool QC injections and interior injection-order support; no extrapolation, biological/outcome-label tuning, imputation, cross-batch merge or chemical identification. The controller verifies actual completed native tables/roles/order/hashes; tool JSON cannot supply a trusted completion. Configuration performs no filtering or correction. Inspect the workspace afterwards."),
    "configure_read_error_model": (ConfigureDREAMS, "Prepare independent V1 DREAMS background training or registered SNV research inference from actual indexed cfDNA BAM, FASTA, explicit panel/exclusions and molecule/patient registration. Training, validation and inference patients/molecules remain separated. Persisted numeric model architecture, provenance and assay must match at inference. Unsampled validation assesses background calibration; indels are unavailable. Configuration hashes and checks inputs without training or likelihood fitting. Source-model mixture parameters are not clinical tumour fractions, cancer probabilities or MRD thresholds. Inspect the workspace afterwards."),
    "configure_exai_representation": (ConfigureExai, "Prepare bounded unchanged Exai smRNA representations within a separately reviewed host resource scope. Require exact original 7349 feature order and author log1p-CPM scale, actual conditioning metadata, explicit nullable patient/draw/aliquot/platform/library and original train/validation/test overlap declarations. Known/unknown overlap and unknown physical assay are reference-only. Model JSON cannot grant NC-ND resource or GPL source rights, choose an interpreter or alter weights. Configuration hashes and inspects without model forward. Reconstruction diagnostics and embeddings are not cancer scores or independent validation. Inspect the workspace afterwards."),
    "configure_genellm_representation": (ConfigureGeneLLM, "Prepare bounded GeneLLM cfRNA read representations within a separately reviewed host scope. Declare actual FASTQ stream/mate selection, human mapping/preprocessing review, platform/library and orientation; a selected prefix is not a whole assay. Unknown assay metadata may be retained only for explicit author-reference representation, without research scores. Synthetic container qualities cannot establish Phred QC. Default output is a representation; optional fully qualified research scores are uncalibrated, never clinical probabilities. JSON cannot grant rights or supply model executables. Configuration checks and copies resources without neural inference; inspect the workspace afterwards."),
    "configure_ddpcr_clustering": (ConfigureDDPCR, "Prepare owned experimental V1 ddPCR clustering from declared two-channel amplitudes. Keep actual well/control/channel/target/material/device identities and unknown volumes; do not infer QX100/QX200 or accepted counts. All three clustering families produce suggestions, rain/ambiguity and unsigned review templates. Configuration neither runs clustering nor authorizes human review, concentration or MRD inference. Observed product samples must be liquid material; original non-plasma references remain research-only. The controller computes hashes; inspect the workspace afterwards."),
    "configure_cna_monitoring": (ConfigureCNAMonitoring, "Prepare owned independent V1 tumour-informed CNA research from an informative patient-matched baseline and separately drawn plasma cfDNA queries. Declare actual genome/bin/normalization references, protocol, depth, batch and clone-evolution review; unknown identity/evolution cannot become execution-ready. Raw counts or indexed BAM require reviewed neutral anchors. Reference TF is optional but needs its assessed method; similarity does not establish positivity, a cancer probability or MRD LoD. For an existing input.method.json, pass its literal filename as contract so private reference hashes remain local. Configuration computes hashes and does no normalization, segmentation, fitting or counting. Inspect the workspace afterwards."),
    "configure_fragment_length_tf": (ConfigureFragmentLengthTF, "Prepare explicit plasma cfDNA fragment-length research. Select either unchanged original Fragle resources with assembly-filtered paired BAM lengths, or project_independent_trained_length_regressor with reviewed integer region-filtered 51–400bp counts. Independent training requires actual orthogonal/physical-dilution fraction labels and subject-disjoint declared training/validation sets; inference uses its frozen owned JSON/numeric-array model with compatible assay, regions and normalization. Original conformity, independent training and independent inference require separate exact host-reviewed purposes; JSON never grants rights. Configuration only validates and snapshots inputs; it does not fit or infer. Synthetic inference withholds tumor-fraction points; low coverage and out-of-training-range results retain warnings. Independent clinical calibration, CI and MRD LoD remain unavailable. Inspect the workspace afterwards."),
    "configure_fragmentation_origin": (ConfigureFragmentationOrigin, "Prepare owned experimental V1 cfDNA WPS/FFT cell-reference ranking. Require real molecular BED intervals or proper paired WGS BAM, declared genome/annotation, gene windows and an explicit expression reference with scale/transform/provenance. Do not substitute cfRNA matrices, fragment centres or bigWig widths, invent patient/draw IDs, treat source correlations as calibrated fractions or primary cancer origin. Configuration copies bounded inputs with actual hashes and does no WPS, fitting or analysis. Inspect the workspace afterwards."),
    "configure_cfrna_targets": (ConfigureCFRNATargets, "Prepare an owned experimental V1 cfRNA paired-read target evidence contract without mapping. Require declared plasma/serum cfRNA, stranded R1-forward/R2-reverse library, platform, actual FASTQ mates and versioned nullomer/annotation/native-index resources. The controller computes hashes. Paths are relative to the attached source; no executable, command, rights grant or classifier can be supplied. Strict libraries are the default; author fixture compatibility is only for explicit original reference checks. Do not invent patient/draw IDs, database provenance, independent molecules or HLA/treatment utility. Configuration does not authorize analysis; inspect the workspace afterwards."),
    "configure_multiomics": (ConfigureMultiomics, "Prepare a conversation-owned paired molecular integration contract without fitting. For frozen MOFA with a reviewed input.method.json in the selected source folder, pass contract as the literal string input.method.json and source_index. This imports and verifies the local declaration, including view order, QC and pairing, without reconstructing private fields or searching literature. Use the typed configuration for other requests. Select MOFA single-group Gaussian discovery or DIABLO supervised integration explicitly. MOFA defaults to training-only discovery; explicitly set infer_heldout_factors=true to freeze and reload its converged training posterior and preprocessing, then infer factors only for declared validation/test subjects without refitting. Conditional mean-field variance is not clinical uncertainty. Multi-group and non-Gaussian models and arbitrary new-cohort model import remain unavailable. DIABLO keeps legacy_numpy_positive_svd_v1 as its V1 default; an explicit mixomics_6_32_spectra_0_16_k1_no_restart_v1 profile has scoped V2 original-reference correspondence. Declare convergence_tolerance when needed; unsupported restart or degenerate initialization is withheld without a silent profile switch. Declare view_order as every views key exactly once; preserve the reviewed molecular block order independently of JSON object-key order. DIABLO design and all tuning matrices use that same row/column order; sequential updates can depend on it, so never change order to optimize held-out results. Each molecular view needs its own sample_id feature matrix, assay, scale/transform, declared completed QC and batch review with provenance; the pairing table must establish actual patient/draw/aliquot and train/validation/test roles. Do not infer pairing, labels or QC from row order. MOFA may retain missing views; DIABLO requires complete views, explicit categorical training labels, ordered block design and keepX, and defaults to cumulative centroid-distance majority voting. Explicit prediction_vote=training_correlation_weighted uses training component correlations only; reject negative/degenerate weights and abstain on ambiguity/ties. This independent V1 extension does not inherit complete original weighted-vote parity. DIABLO missing-block prediction and other distances remain unavailable. Optional tuning candidates and patient CV folds use training labels only. Copies hash-verified bounded resources, does not authorize execution. No clinical probabilities or unmatched multi-analyte performance claims. Inspect the workspace after configuration."),
    "configure_lcms_features": (ConfigureLCMS, "Prepare a conversation-owned centroid mzML LC-MS contract. Require explicit plasma/serum material, acquisition method, polarity, batch, injection order, biological/blank/pooled_qc roles and same-pool qc_pool_id for pooled QC. The controller computes actual SHA256; leave sha256 null unless an existing expected hash is known, never invent it. Copies bounded hash-verified inputs; does not extract, authorize execution, infer roles, convert RAW or identify chemicals. V1 native API integration, tested on real pooled-plasma QC and blank injections. Broader assay and patient-level validation remain pending. Execution checks actual spectrum CVs and decoded arrays. Inspect the workspace after configuration."),
    "configure_cfrna_peaks": (ConfigureCFRNAPeaks, "Prepare a conversation-owned experimental transcript-aligned cfRNA core contract without analysis. Historical version1 remains independent V1. Version2 requires explicit cfpeak_source_core_2525d38_v2 algorithm_profile and already_unit_assigned or clam_source_window_2525d38_v2 assignment_strategy; CLAM requires complete caller-classified candidate tables, not primary-only BAM. Require library/protocol, exact reference FASTA/table, transcript-forward standalone orientation, coordinate and duplicate/assignment provenance and sample roles. Unknown descriptive patient IDs remain null; supervised discovery requires actual patient isolation. The controller computes hashes and snapshots bounded inputs. Source candidate probabilities and independently Bernoulli realized unit alignments are separate. Scoped original-function comparisons do not validate arbitrary assays, raw preprocessing, complete cfPeak, CNN or clinical interpretation. CNN rights cannot be granted here. Inspect the workspace after configuration."),
    "configure_size_deconvolution": (ConfigureSizeDeconvolution, "Prepare a conversation-owned cfDNA molecular-length histogram contract from an attached CSV/TSV with length_bp and value columns. For an attached method the user has asked to use, pass contract=attached_declaration (or the specified .method.json basename); the controller reads all settings locally, validates the input and creates an owned snapshot. Do not request numeric settings already in that declaration. Otherwise the user must establish cfDNA material, counts or frequency, bp units, 1 bp bins and source kind. Copies a bounded input snapshot and validates bins; does not fit or authorize execution. V2 author numerical correspondence and a scoped real pooled-plasma histogram check. Independent-patient validation remains pending. Coverage, fragment centers, RNA transcripts and tumour fractions are incompatible inputs or outputs. Inspect the workspace after configuration."),
    "configure_proteomics_statistics": (ConfigureProteomics, "Prepare a conversation-owned experimental V1 feature-level proteomics contract: explicit plasma/serum, linear relative intensity, MaxQuant DDA, Spectronaut DIA or bounded OpenSWATH transition-ID DIA profile, selected input format and named contrasts. Each contrast must explicitly include every measured Condition, using zero weights for uninvolved conditions; configuration rejects incomplete coverage before staging. For input_format=canonical, files must be {features: <returned local handle>}, never {canonical: ...}. MaxQuant files require evidence/protein_groups/annotation roles; Spectronaut/OpenSWATH require export/annotation roles. OpenSWATH uses aggr_Peak_Area with exact physical-filename annotation and fixed target-only m_score<=0.01; preserve opaque transition IDs and unknown ProductCharge=NA. This new V1 converter is outside prior converter V2 scope; it does not run the upstream search/identification pipeline. Canonical input must retain feature, physical Run, Condition and BioReplicate identities; raw exports require annotation. Never infer subjects, labels, normalization, censoring or contrast weights. Explicit independent/paired/categorical time-course and complete_only/observed_only/censored_aft branches are supported; time-course requires numeric Time and a declared unit. Controlled-mixture scope is technical validation only and must be explicitly selected. The controller computes SHA256 and copies bounded tables; configuration starts no analysis. No estimable contrasts yields diagnostic-only outputs, not successful differential statistics. Scoped original-version references cover the declared tested subset; paired/time technical designs use a separately declared sharper-control same-original-model reference, with original-default precision failures retained. Canonical real-plasma statistical validation remains pending. Inspect the workspace after configuration."),
    "compare_prediction_studies": (PredictionComparison, "Compare the training-selected models of two to six completed prediction studies across feature sets. Supply each existing contract and its registered summary ID. Checks unchanged inputs, frozen predictions, identical training metadata and validation samples/outcomes. Computes paired bootstrap AUROC differences and new figures without refitting or validation-based selection. Intervals are exploratory, not multiplicity adjusted."),
    "inspect_prediction_study": (PredictionRequest, "Validate an attached liquid-biopsy prediction contract and summarize its sample/feature counts and limitations without fitting. The contract declares fixed train/validation inputs and binary labels; no silent patient overlap or feature mismatch is permitted."),
    "run_prediction_study": (PredictionRequest, "Execute an authorized frozen train/validation liquid-biopsy prediction study from an existing contract. Fits imputation, feature selection and scaling within training CV, compares declared logistic/SVM/forest candidates, fixes thresholds from training OOF, freezes validation predictions, computes paired bootstrap uncertainty, ROC/PR/calibration figures and a research report. Do not use validation scores to retune or claim universal SOTA. This is a new computation; inputs stay unchanged."),
    "read_task_memory": (ReadMemory, "Read this task's memory or an explicitly linked task's immutable context, plan and result inventory. Follow next_offset to read all pages before writing its handoff."),
    "write_task_memory": (WriteMemory, "Save a concise task memory or a separate source handoff. Preserve evidence, uncertainty, decisions and unfinished work. complete_link requires every handoff, then an integrated summary. Never store secrets or raw patient records."),
    "remember_user": (UserMemory, "Maintain a structured, user-stated background fact or preference, update a superseded value, or forget it when asked. Quote the CURRENT user. Save when explicitly requested or when the user's own words clearly describe useful cross-task context; vague, inferred and one-off details stay task-local. Use adaptive retention for contextual habits that fade gradually and durable only for explicit ongoing preferences. Never store biological findings, pasted documents, secrets or inferred sensitive traits. This does not edit skills or bypass skill review."),
    "read_linked_result": (LinkedResult, "Read verified numeric aggregates of a registered artifact from an explicitly linked task. Use read_task_memory's source_id and artifact id. Checks original ownership and snapshot freshness; does not rerun or modify analysis."),
    "compare_linked_rna": (LinkedRNAComparison, "Run a user-requested matched comparison of completed RNA analyses from TWO linked tasks. Select each parent's registered differential-expression TABLE id from read_task_memory. Validates immutable snapshots, identical sample IDs, metadata and contrast. Computes matrix concordance and/or effect-direction/FDR overlap with NEW figures and tables owned by this task. Never refits parent models, pools cohorts or claims independent replication. Results are registered for publish_report."),
    "analyze_figure_selection": (FigureSelection, "Inspect or descriptively analyze a user-attached figure selection by its exact selection_id. Load result-region-followup first. Exact mapped data only: never infer rows from pixels. Each selection is separate; never silently union multiple selections. Returns aggregates and new registered outputs; originals stay unchanged."),
    "propose_skill_change": (SkillChange, "Draft a private change to a loaded skill based on a reusable preference in the current user instruction. Quote that instruction in evidence. Each edit replaces one exact before passage, or appends after when before is empty. Never applies changes; the user reviews each addition/deletion. Avoid transient task settings, raw data, secrets and changes to scientific safeguards."),
    "attach_source": (Attach, "Attach the dataset path explicitly supplied by the user. The displayed source stays one user-selected root; internal analysis can inspect its subsets. Never guess a private path. This does not run analysis."),
    "set_reference": (Reference, "Set the reference FASTA path explicitly supplied by the user, or clear it with null. Does not download a genome or run encoding."),
    "configure_metadata": (Metadata, "Apply the user's explicit metadata choice: ignore labels, auto-detect, or use an existing table with named sample/label columns. Never invent sample labels."),
    "configure_assay": (ConfigureAssay, "Prepare a conversation-owned assay-table contract from an attached source. The user must establish assay type, units and value semantics; never guess raw counts, independent replicates, groups or a contrast. Paths are relative to the selected source. This copies bounded CSV/TSV inputs for provenance; it does not execute analysis. Inspect the workspace afterwards to see separate QC/contrast capabilities."),
    "inspect_workspace": (Inspect, "Read attached-source evidence and the full available scientific tool catalog, independent of the displayed plan. No analysis is executed. Select source_index for multi-source work."),
    "propose_plan": (Plan, "Publish a focused plan using only exact task_keys returned in inspect_workspace.tasks. Never invent a key. When an explicit prediction contract has no compatible listed tasks, use a clearly labeled chat proposal and the dedicated inspect_prediction_study/run_prediction_study path; run only after the user authorizes execution. Prediction-only plans cannot currently be published to the Plan panel. Preserve older plans. Planning is not permission to execute."),
    "run_analysis": (Run, "Execute one specifically requested scientific task through an isolated, cancellable worker and return actual results. Only after the user authorizes execution, never for a capability question. Not restricted to the old plan's recommendation. Rerun requires explicit user permission."),
    "read_artifact": (ReadArtifact, "Ask a local tool to summarize a registered result. Returns numeric aggregates, never rows, report text, sequences or images. For LC-MS control comparisons, read the current run's sample QC or TIC artifact for measured detection yields and pooled-control chromatogram agreement. Full tables/figures stay in the local report viewer and can be embedded with publish_report using their IDs."),
    "export_figure": (ExportFigure, "Restyle or export an existing registered PNG using its verified frozen display source. This is presentation only: no fitting, PCA, differential statistics, filtering, new confidence intervals, smoothing or scientific recomputation. Original images, maps, tables and reports remain unchanged. Select original colors by default, grayscale for an explicitly requested alternate, or categorical recoloring only for a compatible non-continuous scene; do not change a heatmap's meaning. Physical aspect ratio is preserved. Returns a new report plus downloadable PNG/SVG/PDF artifacts; some layers remain raster. New previews retain exact map references when a verified original map exists. Historical images lacking frozen source require an honest limitation; do not infer data from pixels or rerun a scientific task as a substitute. Load scientific-visualization and preserve the requested scientific language independently of UI locale."),
    "list_results": (Arguments, "List only the artifacts produced in this conversation, not another conversation's cached results."),
    "lookup_knowledge": (Knowledge, "Retrieve relevant local liquid-biopsy skills and workflow knowledge to ground personalized advice."),
    "list_skills": (SkillSearch, "Discover the hierarchical skill catalog: orchestration, shared methods and assay-specific guidance. Query ranks metadata only; it does not select a task or authorize execution."),
    "load_skill": (SkillSelection, "Load a selected skill and its ancestors in full, or one listed reference. Use the most relevant professional guidance before scientific planning, interpretation or execution. Skills do not add executable capabilities or override user intent."),
    "search_literature": (LiteratureSearch, "Search Europe PMC for public biomedical literature and read returned abstracts with dated identifiers/citations. Does not read full text, validate clinical claims or update skills. No private data may be included in the query."),
    "publish_report": (Report, "Publish a new scientific Markdown report containing your evidence-grounded findings, limitations, and registered result tables/figures. Read actual outputs first. Previous reports remain unchanged; only this conversation's registered artifacts may be embedded."),
}


def tool_specs() -> list[dict[str, Any]]:
    return [{"type": "function", "name": name, "description": description,
             "inputSchema": model.model_json_schema()}
            for name, (model, description) in TOOL_MODELS.items()]


class PeakRetryParametersRequired(ValueError):
    """A failed explicit peak parameter request cannot fall back to defaults."""


class ScientificTools:
    def __init__(self, *, state: Any, graph: Any, thread_id: str, emit: Any,
                 cancel_event: Any, register_worker: Any = None,
                 artifacts: list[str] | None = None,
                 message_uploads: Any = ()) -> None:
        self.state, self.graph, self.thread_id = state, graph, thread_id
        self.emit, self.cancel_event = emit, cancel_event
        self.register_worker = register_worker
        self.artifacts = set(artifacts or [])
        self.plan_changed = False
        self.workspace_changed = False
        self.finalizing = False
        self.reports: list[str] = []
        self.runs: list[dict[str, Any]] = []
        self.skill_usage: list[dict[str, Any]] = []
        self._executed: set[tuple[int, str]] = set()
        self._peak_parameter_retries: set[str] = set()
        # Controller-attested current-message receipts; never model-provided paths.
        self.message_uploads = tuple(message_uploads)

    def _source_state(self, index: int) -> Any:
        from liquidbiopsy_agent.agent.sources import active_sources_from_state
        sources = active_sources_from_state(self.state.active_path, self.state.data_sources)
        if index >= len(sources):
            raise ValueError("Attach a dataset first, or select a valid attached source_index.")
        return replace(self.state, active_path=str(sources[index].path), data_sources=[],
                       assistant_profile=None, assistant_plan=None)

    def artifact_entries(self) -> list[dict[str, str]]:
        return [{"id": "artifact:" + hashlib.sha256(path.encode()).hexdigest()[:16],
                 "name": Path(path).name, "path": path} for path in sorted(self.artifacts)]

    def _restore_figure_exports(self) -> None:
        """Discover this conversation's UI-created export receipts, without raw inputs.

        The workbench can export between model turns. Those bounded output files
        must be visible to list_results without requiring a scientific rerun.
        """
        from .conversations import ConversationStore
        store=ConversationStore()
        record=store.read(self.thread_id)
        if not record or record.get('status')!='active' or not record.get('sources'):return
        owned=Path(record['output_root'])
        try:store._validate_owned(owned,self.thread_id)
        except (ValueError,OSError):return
        for item in record.get('sources',[])[:32]:
            original=str(Path(item['path']).resolve())
            workspace=owned/'sources'/hashlib.sha256(original.encode()).hexdigest()[:20]/'workspace'
            if Path(item['workspace'])!=workspace or workspace.resolve()!=workspace:continue
            root=workspace/'analysis'/'figure_exports'
            if not root.is_dir() or root.resolve()!=root:continue
            for folder in sorted(root.iterdir())[-2048:]:
                if not re.fullmatch(r'[a-f0-9]{32}',folder.name) or not folder.is_dir() or folder.resolve()!=folder:continue
                receipt=folder/'figure-export.json'
                if not receipt.is_file() or receipt.is_symlink() or receipt.stat().st_size>64_000:continue
                try:
                    data=json.loads(receipt.read_text())
                    if not isinstance(data,dict):continue
                    formats=data.get('formats',[])
                    if data.get('version')!=1 or not isinstance(formats,list) or not formats or not set(formats)<={'png','svg','pdf'}:continue
                    files=[folder/('figure.'+extension) for extension in formats]+[receipt,folder/'report.md']
                    if all(path.is_file() and not path.is_symlink() for path in files):
                        self.artifacts.update(str(path) for path in files)
                except (OSError,ValueError,TypeError):continue

    def _execution_diagnostics(self, source_index: int | None = None) -> list[dict[str, Any]]:
        """Read only latest receipts in this conversation's verified workspaces.

        Uploaded/attached ledger files are never consulted. Detailed messages
        remain local; the central privacy projection emits a closed diagnostic.
        A successful later run supersedes the earlier failure in that workspace.
        """
        from .conversations import ConversationStore
        from .privacy import execution_failure_diagnostics
        store = ConversationStore()
        try:
            record = store.read(self.thread_id)
            if not record or record.get("status") != "active":
                return []
            owned = Path(record["output_root"])
            store._validate_owned(owned, self.thread_id)
            sources = record.get("sources") or []
            selected = (str(Path(self._source_state(source_index).active_path).resolve())
                        if source_index is not None else None)
            diagnostics = []
            for source in sources[:32]:
                if not isinstance(source, dict) or not isinstance(source.get("path"), str):
                    continue
                original = str(Path(source["path"]).resolve())
                if selected is not None and original != selected:
                    continue
                expected = owned / "sources" / hashlib.sha256(original.encode()).hexdigest()[:20] / "workspace"
                workspace = Path(source.get("workspace", ""))
                if workspace != expected or any(path.is_symlink() for path in (workspace, *workspace.parents)):
                    continue
                paths = sorted((path for path in (workspace / "assistant" / "ledger").glob("run_*.json")
                                if re.fullmatch(r"run_[0-9]{3,8}\.json", path.name)),
                               key=lambda path: int(path.stem.rsplit("_", 1)[1]))
                if not paths:
                    continue
                path = paths[-1]
                if path.is_symlink() or path.parent.is_symlink() or path.parent.parent.is_symlink():
                    continue
                try:
                    before = path.stat()
                    if not path.is_file() or not 0 < before.st_size <= 256000:
                        continue
                    with path.open("rb") as stream:
                        payload = stream.read(256001)
                    after = path.stat()
                    if len(payload) > 256000 or (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
                        continue
                    row = json.loads(payload)
                    if not isinstance(row, dict):
                        continue
                    summary = row.get("summary")
                    output = {"task_key": row.get("task_key"), "failure": row.get("failure"),
                              "last_result": summary if isinstance(summary, dict) else {}}
                    diagnostics.extend(execution_failure_diagnostics(output))
                except (OSError, ValueError, TypeError):
                    continue
                if len(diagnostics) >= 8:
                    break
            return diagnostics[:8]
        except (OSError, ValueError, TypeError, KeyError):
            return []

    def _artifact_path(self, reference: str) -> Path:
        if reference.startswith("artifact:"):
            # Accept only a sufficiently long, unique prefix of a registered ID.
            # This tolerates a dropped trailing hex digit without fuzzy matching,
            # guessing a different artifact, or weakening conversation ownership.
            matches = [item["path"] for item in self.artifact_entries()
                       if re.fullmatch(r"artifact:[a-f0-9]{12,16}", reference)
                       and item["id"].startswith(reference)]
            if len(matches) > 1:
                raise ValueError("Ambiguous artifact ID prefix. Use the complete registered ID.")
            reference = matches[0] if matches else ""
        if not reference:
            raise ValueError("Unknown artifact ID. Use list_results and select a registered artifact ID.")
        path = Path(reference).expanduser().resolve()
        if str(path) not in self.artifacts or not path.is_file():
            raise ValueError("Artifacts must belong to this conversation. The reference is unregistered or missing; use list_results and select an artifact ID rather than reconstructing a path.")
        return path

    def _catalog(self, args: Inspect) -> tuple[Any, Any]:
        from liquidbiopsy_agent.agent.assistant import scan_project_profile, plan_assistant_tasks
        from liquidbiopsy_agent.shell import _apply_metadata_state_to_profile
        source = self._source_state(args.source_index)
        profile = _apply_metadata_state_to_profile(source, scan_project_profile(source.active_path, fasta_path=source.fasta_path))
        # Deterministic capability/prerequisite inventory, not a second LLM planner.
        goal = args.goal or self.state.assistant_goal
        if isinstance(args, Run) and args.rerun:
            goal += f" Explicitly rerun {args.task_key}"
        # An explicit registered selection is stronger evidence of review intent
        # than keyword matching its free-form (possibly translated) description.
        # Keep prerequisite checks: this hint cannot create reviewable outputs.
        review_selected = (
            isinstance(args, Plan) and "review_results" in args.task_keys
        ) or (isinstance(args, Run) and args.task_key == "review_results")
        catalog_goal = f"{goal} Review existing results." if review_selected else goal
        plan = plan_assistant_tasks(profile, goal=catalog_goal, llm_client=None)
        plan.goal = goal
        return profile, plan

    def call(self, name: str, arguments: Any) -> dict[str, Any]:
        if self.cancel_event.is_set():
            raise InterruptedError("The user stopped this turn.")
        if name not in TOOL_MODELS:
            raise ValueError("Unknown scientific tool.")
        # Tool arguments are JSON. Strict tuple fields intentionally accept
        # JSON arrays without relaxing identity/type validation for Python data.
        peak_input_key = None
        peak_parameters = None
        if name == "configure_cfrna_peaks" and isinstance(arguments, dict) and isinstance(arguments.get("contract"), dict):
            contract = arguments["contract"]
            samples = contract.get("samples") or []
            if isinstance(samples, list):
                sample_inputs = [sample.get("input") for sample in samples if isinstance(sample, dict)]
                identity = [arguments.get("source_index", 0), contract.get("version", 1),
                            contract.get("fasta"), contract.get("reference_table"), sample_inputs]
                peak_input_key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
                peak_parameters = contract.get("parameters")
                if peak_input_key in self._peak_parameter_retries and not peak_parameters:
                    raise PeakRetryParametersRequired("Correct the rejected explicit peak settings before preparing the analysis.")
        try:
            args = TOOL_MODELS[name][0].model_validate_json(json.dumps(arguments, allow_nan=False))
        except ValidationError:
            if peak_input_key is not None and peak_parameters:
                self._peak_parameter_retries.add(peak_input_key)
            raise
        if name == "read_behavior_experience":
            from .behavior_runtime import context_for_turn
            conditions = args.conditions.model_dump(exclude_none=True)
            confirmed = getattr(self, "learning_conditions", {})
            if any(confirmed.get(key) != value for key, value in conditions.items()):
                raise ValueError("Select controller-confirmed conditions; uncertain categories cannot be inferred.")
            conditions = dict(confirmed)
            provider = str(getattr(self.state, "llm_provider", None) or "none")
            return {"experiences": context_for_turn(conditions, provider=provider,
                    limit=args.limit, max_chars=args.max_chars), "advisory_only": True}
        if name == "record_behavior_feedback":
            from .behavior_learning import ISSUE_ACTIONS, has_applicable_scope
            from .behavior_runtime import note_feedback, normalize_conditions
            if args.action not in ISSUE_ACTIONS[args.issue]:
                raise ValueError("Select a maintained issue/action pair.")
            message = str(getattr(self, "user_message", ""))
            # Attachments and quoted source material are not instructions from
            # the user. Use only the direct request section of pasted-file UI.
            if "# My request:" in message:
                message = message.split("# My request:", 1)[1]
            message = re.sub(r"```[\s\S]*?```|~~~[\s\S]*?~~~", "", message)
            message = "\n".join(line for line in message.splitlines() if not line.lstrip().startswith(">"))
            if not args.evidence.strip() or args.evidence not in message:
                raise ValueError("Quote the current user's direct correction, not source material or older context.")
            token = getattr(self, "learning_token", "")
            if not token:
                raise ValueError("No current learning turn is available.")
            conditions = args.conditions.model_dump(exclude_none=True)
            confirmed = normalize_conditions(getattr(self, "learning_conditions", {}))
            if not confirmed.get("stage"):
                return {"feedback_recorded": False, "issue": args.issue,
                        "action": args.action, "advisory_only": True,
                        "scientific_validation": False, "code": "missing_confirmed_scope",
                        "confirmed_conditions": confirmed}
            if not has_applicable_scope(args.action, confirmed):
                return {"feedback_recorded": False, "issue": args.issue, "action": args.action,
                        "advisory_only": True, "scientific_validation": False,
                        "code": "missing_scientific_scope", "confirmed_conditions": confirmed}
            if any(confirmed.get(key) != value for key, value in conditions.items()):
                # A recoverable applicability mismatch is not a storage failure.
                # Do not record or broaden anything; expose only attested enums
                # so the model can correct its arguments in this same turn.
                return {"feedback_recorded": False, "issue": args.issue,
                        "action": args.action, "advisory_only": True,
                        "scientific_validation": False, "code": "unconfirmed_conditions",
                        "confirmed_conditions": confirmed}
            accepted = note_feedback(token, issue=args.issue, action=args.action,
                conditions=conditions, disclosure=args.disclosure)
            return {"feedback_recorded": bool(accepted), "issue": args.issue,
                    "action": args.action, "advisory_only": True, "scientific_validation": False}
        if self.finalizing and name in {"run_analysis", "run_prediction_study", "compare_prediction_studies", "compare_linked_rna", "attach_source", "set_reference", "configure_metadata", "configure_assay", "configure_size_deconvolution", "configure_lcms_features", "configure_lcms_qc", "configure_proteomics_statistics", "configure_cfrna_peaks", "configure_multiomics", "configure_cfrna_targets", "configure_ddpcr_clustering", "configure_fragmentation_origin", "configure_cna_monitoring", "configure_fragment_length_tf", "configure_read_error_model", "configure_exai_representation", "configure_genellm_representation"}:
            raise ValueError("Analysis is finished. This completion pass may only inspect results and publish the scientific report/next plan.")
        if name in {"run_prediction_study", "compare_prediction_studies"} and len(self.runs) >= 6:
            raise ValueError("Six scientific jobs per turn is the safety limit. Review the results before continuing.")
        self.emit({"kind": "agent_step", "message": name.replace("_", " ").capitalize(), "tool": name})
        prediction_studies = []
        source_intake_review = None
        if name == "inspect_workspace":
            if args.attachment_id:
                from .uploaded_attachment_review import inspect_message_upload
                return {"uploaded_attachment_review": inspect_message_upload(
                    self.thread_id, args.attachment_id, self.message_uploads,
                    cancel_event=self.cancel_event), "tasks": [],
                    "analysis_started": False, "source_registered": False}
            from liquidbiopsy_agent.methods.intake_review import review_source_intake
            # Review only the selected attachment. The bounded reader rejects
            # inside-source aliases and neither stages contracts nor derives
            # assay readiness or starts scientific work.
            source_intake_review = review_source_intake(
                self._source_state(args.source_index).active_path,
                cancel_event=self.cancel_event,
            )
            # Explicit prediction contracts take precedence over legacy filename
            # heuristics, which can mistake sample metadata for CNV inputs.
            from liquidbiopsy_agent.analysis.prediction_study import PredictionStudy, load_study, input_issue
            source = Path(self._source_state(args.source_index).active_path).resolve()
            if not source.is_dir(): source = source.parent
            studies = []
            for manifest in sorted(source.glob("*.json"))[:32]:
                if manifest.name.startswith(".") or manifest.is_symlink() or manifest.stat().st_size > 256000:
                    continue
                try:
                    spec = PredictionStudy.model_validate_json(manifest.read_text())
                except (ValueError, OSError):
                    continue
                entry = {"manifest":manifest.name, "assay":spec.assay, "value_kind":spec.value_kind}
                try:
                    _, _, x, xv, m, mv = load_study(manifest)
                    entry.update(validated=True, train_samples=len(x), validation_samples=len(xv),
                                 input_features=x.shape[1], train_positive=int(m[spec.label_column].sum()),
                                 validation_positive=int(mv[spec.label_column].sum()))
                except (ValueError, OSError) as error:
                    entry.update(validated=False, validation_issue=input_issue(error))
                studies.append(entry)
            if studies:
                prediction_studies = studies
                # Prediction tables must not trigger legacy filename guesses,
                # but a co-located explicit assay keeps its existing plan/tools.
                if not any(source.rglob("*.assay.json")):
                    return {"source_index":args.source_index,
                        "evidence":{"schema":"prediction-studies-v1", "prediction_studies":studies,
                                    "source_intake_review": source_intake_review},
                        "tasks":[], "prediction_tools_available":True}
        if name == "compare_prediction_studies":
            from liquidbiopsy_agent.analysis.prediction_study import compare_prediction_studies, load_study, digest
            from .conversations import ConversationStore
            manifests, summaries, issues = [], [], []
            for index, entry in enumerate(args.studies, 1):
                source = Path(self._source_state(entry.source_index).active_path).resolve()
                if not source.is_dir(): source = source.parent
                manifest = (source / entry.manifest).resolve()
                if Path(entry.manifest).is_absolute() or not manifest.is_relative_to(source):
                    raise ValueError("Select contracts inside their attached sources.")
                summary = self._artifact_path(entry.summary_artifact)
                if summary.name != "prediction_study_summary.json":
                    raise ValueError("Select the registered completed prediction summary.")
                _, paths, x, _, _, _ = load_study(manifest)
                saved = json.loads(summary.read_text())
                expected = {k:digest(p) for k,p in {"manifest":manifest, **paths}.items()}
                if saved.get("input_sha256") != expected:
                    issues.append({"study_index":index, "issue":"contract_result_mismatch_or_changed_input",
                                   "contract_input_features":x.shape[1], "result_input_features":saved.get("input_features")})
                manifests.append(manifest); summaries.append(summary)
            if issues:
                return {"completion_status":"input_correction_required", "summary":{"validation_issues":issues},
                        "generated_files":[]}
            source = Path(self._source_state(args.studies[0].source_index).active_path).resolve()
            if not source.is_dir(): source = source.parent
            root = ConversationStore().source_workspace(self.thread_id, source)
            result = compare_prediction_studies(manifests, summaries,
                root / "analysis" / ("prediction_comparison_" + uuid4().hex[:12]), cancel_event=self.cancel_event)
            self.artifacts.update(result["generated_files"]); self.runs.append(result)
            self.emit({"kind":"scientific_result", "result":result})
            return result
        if name in {"inspect_prediction_study", "run_prediction_study"}:
            from liquidbiopsy_agent.analysis.prediction_study import load_study, run_prediction_study, digest, input_issue
            from .conversations import ConversationStore
            source = Path(self._source_state(args.source_index).active_path).resolve()
            if not source.is_dir():
                source = source.parent
            manifest = (source / args.manifest).resolve()
            if Path(args.manifest).is_absolute() or not manifest.is_relative_to(source):
                raise ValueError("Select an existing prediction contract inside the attached source.")
            try:
                spec, _, x, xv, m, mv = load_study(manifest)
            except (ValueError, OSError) as error:
                return {"completion_status": "input_correction_required", "validated": False,
                        "analysis_started": False, "validation_issue": input_issue(error),
                        "generated_files": []}
            if name == "inspect_prediction_study":
                return {"validated": True, "assay": spec.assay, "value_kind": spec.value_kind,
                        "train_samples": len(x), "validation_samples": len(xv), "input_features": x.shape[1],
                        "train_positive": int(m[spec.label_column].sum()), "validation_positive": int(mv[spec.label_column].sum()),
                        "models": spec.models, "specificity_target": spec.specificity_target,
                        "independent_patients_confirmed": spec.independent_patients_confirmed,
                        "limitations": spec.limitations, "analysis_started": False}
            identity = (args.source_index, "prediction:" + digest(manifest))
            if identity in self._executed:
                raise ValueError("This frozen study was already attempted in this turn; inspect its results before continuing.")
            self._executed.add(identity)
            root = ConversationStore().source_workspace(self.thread_id, source)
            result = run_prediction_study(manifest, root / "analysis" / ("prediction_" + uuid4().hex[:12]),
                                          cancel_event=self.cancel_event,
                                          progress_callback=lambda e: self.emit({"kind":"agent_step", **e}))
            self.artifacts.update(result["generated_files"])
            self.runs.append(result)
            self.emit({"kind":"scientific_result", "result":result})
            return result
        if name in {"read_task_memory", "write_task_memory", "remember_user", "read_linked_result"}:
            from . import task_memory as memory
            if name == "read_task_memory":
                result = memory.read_memory(self.thread_id, source_id=args.source_id, offset=args.offset, checkpoint_id=args.checkpoint_id)
                if not hasattr(self, "memory_pages"):
                    self.memory_pages = {}
                if not args.checkpoint_id:
                    self.memory_pages.setdefault(args.source_id, set()).add(args.offset)
                return result
            if name == "write_task_memory":
                summary = args.summary.model_dump()
                if any(len(s) > 2000 for v in summary.values() if isinstance(v,list) for s in v):
                    raise ValueError("Keep each memory statement below 2000 characters.")
                if args.source_id:
                    inventory = memory.read_memory(self.thread_id, source_id=args.source_id)
                    pages = set(range(0, max(1,inventory["context_count"],inventory["artifact_count"],inventory["checkpoint_count"]),24))
                    if not pages.issubset(getattr(self,"memory_pages",{}).get(args.source_id,set())):
                        raise ValueError("Read all pages of this source's handoff context and artifact inventory first.")
                return memory.write_summary(self.thread_id, summary, source_id=args.source_id, complete_link=args.complete_link)
            if name == "remember_user":
                return memory.remember_user(
                    args.key, args.value, args.evidence, getattr(self,"user_message", ""),
                    forget=args.forget, kind=args.kind, scope=args.scope,
                    disclosure=args.disclosure, retention=args.retention,
                    source_task_id=self.thread_id,
                )
            return memory.linked_artifact(self.thread_id,args.source_id,args.artifact_id)
        if name in {"configure_ddpcr_clustering", "configure_fragmentation_origin", "configure_cna_monitoring", "configure_fragment_length_tf", "configure_read_error_model", "configure_exai_representation", "configure_genellm_representation"}:
            from liquidbiopsy_agent.analysis.ddpcr_task_adapter import stage_ddpcr_contract
            from liquidbiopsy_agent.analysis.fragmentation_origin_task_adapter import stage_origin_contract
            from liquidbiopsy_agent.analysis.cna_monitoring_task_adapter import stage_cna_contract
            from liquidbiopsy_agent.analysis.fragle_task_adapter import stage_fragle_contract
            from liquidbiopsy_agent.analysis.dreams_task_adapter import stage_dreams_contract
            from liquidbiopsy_agent.analysis.exai_task_adapter import stage_exai_contract
            from liquidbiopsy_agent.analysis.genellm_task_adapter import stage_genellm_contract
            from .conversations import ConversationStore
            source = self._source_state(args.source_index)
            root = ConversationStore().source_workspace(self.thread_id, source.active_path)
            stages = {"configure_ddpcr_clustering": stage_ddpcr_contract, "configure_fragmentation_origin": stage_origin_contract,
                      "configure_cna_monitoring": stage_cna_contract, "configure_fragment_length_tf": stage_fragle_contract,
                      "configure_read_error_model": stage_dreams_contract, "configure_exai_representation": stage_exai_contract,
                      "configure_genellm_representation": stage_genellm_contract}
            options = {}
            if name == "configure_fragment_length_tf":
                if isinstance(args.contract, IndependentLengthConfiguration):
                    from liquidbiopsy_agent.analysis.independent_length_task_adapter import stage_independent_length_contract
                    from liquidbiopsy_agent.methods.host_resources import trusted_independent_length_resources
                    stages[name] = stage_independent_length_contract
                    options["trusted_resources"] = trusted_independent_length_resources(source.active_path, root, args.contract)
                else:
                    from liquidbiopsy_agent.methods.host_resources import trusted_fragle_resources
                    options["trusted_resources"] = trusted_fragle_resources(source.active_path, root, args.contract)
            elif name == "configure_exai_representation":
                from liquidbiopsy_agent.methods.host_resources import trusted_exai_resources
                options["trusted_resources"] = trusted_exai_resources(source.active_path, root, args.contract)
            elif name == "configure_genellm_representation":
                from liquidbiopsy_agent.methods.host_resources import trusted_genellm_resources
                options["trusted_resources"] = trusted_genellm_resources(root)
            payload = stages[name](source.active_path, root, args.contract, cancel_event=self.cancel_event, **options)
            self.state.assistant_profile = self.state.assistant_plan = None
            self.workspace_changed = self.plan_changed = True
            return payload
        if name == "configure_cfrna_targets":
            from liquidbiopsy_agent.analysis.target_sequence_task_adapter import stage_target_contract
            from .conversations import ConversationStore
            source = self._source_state(args.source_index)
            root = ConversationStore().source_workspace(self.thread_id, source.active_path)
            payload = stage_target_contract(source.active_path, root, args.contract, cancel_event=self.cancel_event)
            self.state.assistant_profile = self.state.assistant_plan = None
            self.workspace_changed = self.plan_changed = True
            return payload
        if name == "configure_multiomics":
            from liquidbiopsy_agent.analysis.multiomics_task_adapter import stage_multiomics_contract
            from .conversations import ConversationStore
            source = self._source_state(args.source_index)
            root = ConversationStore().source_workspace(self.thread_id, source.active_path)
            payload = stage_multiomics_contract(source.active_path, root, args.contract, cancel_event=self.cancel_event)
            self.state.assistant_profile = self.state.assistant_plan = None
            self.workspace_changed = self.plan_changed = True
            return payload
        if name == "configure_cfrna_peaks":
            from liquidbiopsy_agent.analysis.cfrna_peak_task_adapter import stage_peak_contract
            from .conversations import ConversationStore
            source = self._source_state(args.source_index)
            root = ConversationStore().source_workspace(self.thread_id, source.active_path)
            payload = stage_peak_contract(source.active_path, root, args.contract, cancel_event=self.cancel_event)
            self._peak_parameter_retries.discard(peak_input_key)
            self.state.assistant_profile = self.state.assistant_plan = None
            self.workspace_changed = self.plan_changed = True
            return payload
        if name == "configure_proteomics_statistics":
            from liquidbiopsy_agent.analysis.proteomics_task_adapter import stage_proteomics_contract
            from .conversations import ConversationStore
            source = self._source_state(args.source_index)
            root = ConversationStore().source_workspace(self.thread_id, source.active_path)
            payload = stage_proteomics_contract(source.active_path, root, args.contract, cancel_event=self.cancel_event)
            self.state.assistant_profile = self.state.assistant_plan = None
            self.workspace_changed = self.plan_changed = True
            return payload
        if name == "configure_lcms_features":
            from liquidbiopsy_agent.analysis.lcms_task_adapter import stage_lcms_contract
            from .conversations import ConversationStore
            source = self._source_state(args.source_index)
            root = ConversationStore().source_workspace(self.thread_id, source.active_path)
            payload = stage_lcms_contract(source.active_path, root, args.contract, cancel_event=self.cancel_event)
            self.state.assistant_profile = self.state.assistant_plan = None
            self.workspace_changed = self.plan_changed = True
            return payload
        if name == "configure_lcms_qc":
            from liquidbiopsy_agent.analysis.lcms_qc_task_adapter import stage_lcms_qc_policy
            from .conversations import ConversationStore
            source = self._source_state(args.source_index)
            root = ConversationStore().source_workspace(self.thread_id, source.active_path)
            parent = self._artifact_path(args.artifact_id).parent
            payload = stage_lcms_qc_policy(parent, root, args.configuration, cancel_event=self.cancel_event)
            self.state.assistant_profile = self.state.assistant_plan = None
            self.workspace_changed = self.plan_changed = True
            return payload
        if name == "configure_size_deconvolution":
            from liquidbiopsy_agent.analysis.cfdna_size_deconvolution import stage_size_contract
            from .conversations import ConversationStore
            source = self._source_state(args.source_index)
            root = ConversationStore().source_workspace(self.thread_id, source.active_path)
            payload = stage_size_contract(source.active_path, root, args.contract, cancel_event=self.cancel_event)
            self.state.assistant_profile = self.state.assistant_plan = None
            self.workspace_changed = self.plan_changed = True
            return payload
        if name == "configure_assay":
            from .conversations import ConversationStore
            from liquidbiopsy_agent.analysis.assay_tables import stage_assay_contract
            source = self._source_state(args.source_index)
            root = ConversationStore().source_workspace(self.thread_id, source.active_path)
            payload = stage_assay_contract(source.active_path, root, args.contract, cancel_event=self.cancel_event)
            self.state.assistant_profile = self.state.assistant_plan = None
            self.workspace_changed = self.plan_changed = True
            return payload
        if name in {"attach_source", "set_reference", "configure_metadata"}:
            from liquidbiopsy_agent.utils.storage import resolve_data_path
            if name == "attach_source":
                from .sources import active_sources_from_state, source_from_path, source_to_dict, dedupe_sources, joint_workspace_root
                path = resolve_data_path(args.path, path_kind="user-selected data source", must_exist=True)
                sources = dedupe_sources([*active_sources_from_state(self.state.active_path, self.state.data_sources), source_from_path(path)])
                self.state.data_sources = [source_to_dict(source) for source in sources]
                self.state.active_path = str(sources[0].path if len(sources) == 1 else joint_workspace_root(sources))
            elif name == "set_reference":
                self.state.fasta_path = str(resolve_data_path(args.path, path_kind="reference FASTA", must_exist=True)) if args.path else None
            else:
                override = {}
                if args.mode == "use":
                    if not args.table or not args.label_column:
                        raise ValueError("Specify an existing metadata table and label column.")
                    from .assistant import _read_project_table
                    table = resolve_data_path(args.table, path_kind="metadata table", must_exist=True)
                    frame = _read_project_table(table)
                    if frame is None or any(c not in frame.columns for c in (args.sample_column, args.label_column)):
                        raise ValueError("The requested sample/label columns do not exist in that metadata table.")
                    override = {"labels_table": str(table), "labels_sample_col": args.sample_column, "labels_label_col": args.label_column}
                self.state.metadata_ignored = args.mode == "ignore"
                self.state.metadata_override = override
            self.state.assistant_profile = self.state.assistant_plan = None
            self.workspace_changed = self.plan_changed = True
            return {"active_path": self.state.active_path, "sources": self.state.data_sources,
                    "fasta_path": self.state.fasta_path, "metadata_ignored": self.state.metadata_ignored,
                    "metadata_override": self.state.metadata_override, "plan_invalidated": True}
        if name == "lookup_knowledge":
            from .skill_runtime import skill_catalog
            return {"matches": skill_catalog(args.query)[:8], "next": "Use load_skill with a matching key to read full guidance and references."}
        if name == "list_skills":
            from .skill_runtime import skill_catalog
            return {"skills": skill_catalog(args.query)}
        if name == "propose_skill_change":
            from .skill_reviews import propose
            item = propose(self.thread_id, args.key, [{"before":args.before,"after":args.after}], args.reason,
                           args.evidence, getattr(self, "user_message", ""))
            self.emit({"kind":"skill_change_proposed", "proposal_id":item["id"], "key":item["key"]})
            return {"proposal_id":item["id"], "key":item["key"], "status":"pending_user_review", "applied":False}
        if name == "load_skill":
            from .skill_runtime import load_skill
            payload = load_skill(args.key, reference=args.reference)
            self.skill_usage.extend({"key": s["key"], "sha256": s["sha256"]} for s in payload.get("skills", []))
            if args.reference:
                self.skill_usage.append({"key": payload["key"], "reference": args.reference, "sha256": payload["sha256"]})
            self.emit({"kind": "skill_loaded", "key": args.key, "reference": args.reference,
                       "versions": [{"key": s["key"], "sha256": s["sha256"]} for s in payload.get("skills", [])]})
            return payload
        if name == "search_literature":
            from .literature import search_literature
            return search_literature(args.query, since=args.since, limit=args.limit)
        if name == "list_results":
            self._restore_figure_exports()
            return {"artifacts": sorted(self.artifacts), "registered_artifacts": self.artifact_entries(),
                    "execution_failure_diagnostics": self._execution_diagnostics()}
        if name == "analyze_figure_selection":
            from .figure_selections import inspect
            if args.selection_id not in getattr(self, "selection_ids", set()):
                raise ValueError("Select a figure region in this conversation before using its data.")
            result = inspect(self.thread_id,args.selection_id,execute=args.execute)
            self.artifacts.update(result.get("generated_files",[]))
            return result
        if name == "read_artifact":
            path = self._artifact_path(args.path)
            from .privacy import summarize_artifact
            return summarize_artifact(path, registered_artifacts=self.artifacts)
        if name == 'export_figure':
            from .conversations import ConversationStore
            from .figure_selections import _owned
            from liquidbiopsy_agent.visualization.figure_export import export_variant
            image=_owned(self.thread_id,self._artifact_path(args.artifact_id))
            record=ConversationStore().read(self.thread_id)
            workspaces=[Path(item['workspace']).resolve() for item in record.get('sources',[]) if image.is_relative_to(Path(item['workspace']).resolve())]
            if not workspaces:raise ValueError('Select a figure from a registered conversation workspace.')
            workspace=max(workspaces,key=lambda path:len(path.parts))
            result=export_variant(image,workspace/'analysis'/'figure_exports'/uuid4().hex,
                formats=args.formats,width_mm=args.width_mm,height_mm=args.height_mm,dpi=args.dpi,
                font_size=args.font_size,palette=args.palette)
            self.artifacts.update(result['generated_files']);self.workspace_changed=True
            self.reports.append(result['report_path'])
            self.emit({'kind':'scientific_result','result':result})
            return result
        if name == "compare_linked_rna":
            from .conversations import ConversationStore
            from .linked_analysis import compare_rna
            from .ledger import PlanLedger
            if len(self.runs) >= 6:
                raise ValueError("Six scientific jobs per turn is the safety limit. Review the results before continuing.")
            identity = (-1, hashlib.sha256(args.model_dump_json().encode()).hexdigest())
            if identity in self._executed:
                raise ValueError("This comparison was already attempted in this turn. Inspect the results before retrying.")
            self._executed.add(identity)
            source = self._source_state(args.source_index)
            root = ConversationStore().source_workspace(self.thread_id, source.active_path)
            result = compare_rna(self.thread_id, args.left.source_id, args.left.artifact_id,
                                 args.right.source_id, args.right.artifact_id, args.mode, root,
                                 cancel_event=self.cancel_event,
                                 progress_callback=lambda event: self.emit({"kind": "agent_step", **event}))
            self.artifacts.update(result["generated_files"])
            self.runs.append(result)
            PlanLedger(root).write_run(plan_id=None, task_key="linked_rna_" + identity[1][:16],
                title="Matched RNA evidence across linked tasks", status="completed",
                summary={"mode": args.mode, "parent_models_refitted": False},
                generated_files=result["generated_files"])
            self.emit({"kind": "scientific_result", "result": result})
            return result
        if name == "publish_report":
            from liquidbiopsy_agent.shell import _result_figure_sections, _result_table_sections
            from liquidbiopsy_agent.utils.storage import dataset_root_from_path
            source = self._source_state(args.source_index)
            from .conversations import ConversationStore, current_conversation
            root = (ConversationStore().source_workspace(self.thread_id, source.active_path)
                    if current_conversation() else dataset_root_from_path(source.active_path)).resolve()
            if len(args.artifact_paths) + len(args.artifact_ids) > 24:
                raise ValueError("Select at most 24 artifacts for one report.")
            selected = list(dict.fromkeys(str(self._artifact_path(ref)) for ref in [*args.artifact_ids, *args.artifact_paths]))
            labels = {}
            for reference, label in args.artifact_labels.items():
                target = str(self._artifact_path(reference))
                if target not in selected or not label.strip() or len(label) > 160:
                    raise ValueError("Each caption must name a selected artifact and contain 1 to 160 characters.")
                labels[target] = re.sub(r"[\r\n\[\]<>]", " ", label).strip()
            if any(not Path(p).is_relative_to(root) for p in selected):
                raise ValueError("Report artifacts must belong to this conversation and selected source.")
            # The model sees opaque handles, not the image. Bind known prediction
            # figure captions locally so a guessed label cannot swap ROC and calibration.
            from .privacy import prediction_figure_caption
            for target in selected:
                caption = prediction_figure_caption(target)
                if caption:
                    labels[target] = caption
            if any(len(s) > 3000 for s in [*args.findings, *args.limitations, *args.next_steps]):
                raise ValueError("Keep each scientific report statement below 3000 characters.")
            folder = root / "assistant" / "reports"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"autopilot_report_{datetime.now():%Y%m%d_%H%M%S}_{uuid4().hex[:8]}_scientific.md"
            lines = ["# " + args.title.replace("\n", " "), "", "## Findings", ""]
            lines.extend("- " + s for s in args.findings)
            # Execution manifests remain downloadable evidence, not scientific tables.
            table_paths = [p for p in selected if Path(p).suffix.lower() in {".csv", ".tsv", ".parquet", ".xlsx"}
                           and "manifest" not in Path(p).stem.lower()]
            tables = _result_table_sections(table_paths, dataset_root=root, limit=24, labels=labels)
            figures = _result_figure_sections(selected, dataset_root=root, limit=24, labels=labels)
            sections = [("Result tables", tables), ("Result figures", figures)]
            if args.figures_before_tables:
                sections.reverse()
            for heading, content in sections:
                if content:
                    lines.extend(["", "## " + heading, "", *content])
            lines.extend(["", "## Limitations", "", *("- " + s for s in args.limitations)])
            if args.next_steps:
                lines.extend(["", "## Next questions", "", *("- " + s for s in args.next_steps)])
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            from .privacy import REPORT_PROVENANCE_SCHEMA, artifact_id, report_provenance_path
            # This local receipt survives a new controller/session. It is not a
            # registered result, and never includes report prose, rows or paths.
            report_provenance_path(path).write_text(json.dumps({
                "schema": REPORT_PROVENANCE_SCHEMA,
                "report_id": artifact_id(path),
                "embedded_artifact_ids": [artifact_id(p) for p in selected],
            }) + "\n", encoding="utf-8")
            self.artifacts.add(str(path))
            self.reports.append(str(path))
            self.state.last_result_excerpt = "\n".join(args.findings)[:2400]
            self.emit({"kind": "scientific_report", "path": str(path)})
            return {"report_path": str(path), "embedded_artifacts": selected}
        profile, plan = self._catalog(args)
        self.state.assistant_profile = profile
        if name == "inspect_workspace":
            from liquidbiopsy_agent.agent.assistant import build_liquid_biopsy_data_state, _task_completion_status
            evidence = build_liquid_biopsy_data_state(profile)
            evidence["source_intake_review"] = source_intake_review
            if prediction_studies:
                evidence["prediction_studies"] = prediction_studies
            if getattr(profile, "assay_manifests", []):
                evidence["next_safe_actions"] = [t.key for t in plan.tasks if t.ready]
            return {"source_index": args.source_index, "dataset": profile.dataset_name,
                    "prediction_tools_available": bool(prediction_studies),
                    "execution_failure_diagnostics": self._execution_diagnostics(args.source_index),
                    "evidence": evidence,
                    "tasks": [{"key": t.key, "title": t.title, "ready": t.ready,
                               "completion_status": "complete" if _task_completion_status(profile, t) == "complete" else "not_complete",
                               "missing_inputs": t.missing_inputs, "rationale": t.rationale,
                               "notes": [*t.notes, *t.parameters.get("encoding_plan", {}).get("notes", [])]} for t in plan.tasks],
                    "previous_plan": getattr(self.state.assistant_plan, "plan_id", None)}
        if name == "propose_plan":
            from liquidbiopsy_agent.agent.assistant import AssistantWorkflowStep, _task_completion_status
            from liquidbiopsy_agent.shell import _attach_plan_ledger
            catalog = {t.key: t for t in plan.tasks}
            outputs = {s.task_key: s.expected_output for s in plan.workflow_steps}
            if (any(k.startswith("method_invalid_") for k in args.task_keys)
                    or len(set(args.task_keys)) != len(args.task_keys)
                    or any(k not in catalog for k in args.task_keys)):
                raise ValueError("Plan must contain distinct task keys from the available catalog.")
            plan.tasks = [replace(catalog[k], recommended=False) for k in args.task_keys]
            plan.recommended_task_key = next((t.key for t in plan.tasks if t.ready), None)
            plan.tasks = [replace(t, recommended=t.key == plan.recommended_task_key) for t in plan.tasks]
            plan.workflow_steps = [AssistantWorkflowStep(
                index=i + 1, task_key=t.key, title=t.title,
                status="complete" if _task_completion_status(profile, t) == "complete" else
                    "next" if t.key == plan.recommended_task_key else "ready" if t.ready else "blocked",
                rationale=t.rationale, expected_output=outputs.get(t.key, t.title), ready=t.ready,
                missing_inputs=t.missing_inputs) for i, t in enumerate(plan.tasks)]
            plan.why_this_plan_is_new = args.rationale
            plan.notes = [note for note in plan.notes if not note.lower().startswith("result-driven next step:")]
            if args.rationale:
                plan.notes.append(f"Result-driven next step: {args.rationale}")
            _attach_plan_ledger(profile, plan, why_this_plan_is_new=args.rationale)
            self.state.assistant_plan = plan
            self.state.assistant_goal = args.goal or self.state.assistant_goal
            self.plan_changed = True
            self.emit({"kind": "workflow_plan", "plan_id": plan.plan_id, "workflow_steps": asdict(plan)["workflow_steps"]})
            return {"plan": asdict(plan), "executed": False}
        if name == "run_analysis":
            if len(self.runs) >= 6:
                raise ValueError("Six scientific jobs per turn is the safety limit. Review the results before continuing.")
            identity = (args.source_index, args.task_key)
            if identity in self._executed:
                raise ValueError("This task was already attempted in this turn. Inspect its result; do not repeat it.")
            task = next((t for t in plan.tasks if t.key == args.task_key), None)
            if task is None:
                raise ValueError("Unknown task for this source. Inspect the workspace first.")
            if task.key.startswith("method_invalid_") or not task.ready:
                # _catalog has already removed completed-cache suppression for
                # an explicit rerun. Rerun never overrides a current scientific,
                # resource, dependency or permission gate.
                raise ValueError(f"Task not runnable: {task.missing_inputs or task.notes}. Explain the current prerequisite; a rerun cannot bypass it.")
            self._executed.add(identity)
            source = self._source_state(args.source_index)
            source.assistant_goal = args.goal or self.state.assistant_goal
            if args.rerun:
                source.assistant_goal += " Explicitly rerun " + args.task_key
            result = self.graph.run_analysis(
                thread_id=self.thread_id, shell_state=source, task_selector=args.task_key,
                execution_mode="single", max_steps=1, emit=self.emit,
                cancel_event=self.cancel_event, interface="web", isolate_tools=True,
                controller_managed=True,
                register_worker_process=self.register_worker)
            self.runs.append(result)
            self.state.assistant_profile = source.assistant_profile
            # Keep a user-authored plan until the controller explicitly proposes its successor.
            current_plan = self.state.assistant_plan
            completed = task.key in (result.get("completed_task_keys") or []) or result.get("completion_status") == "completed"
            if current_plan and completed:
                planned = any(t.key == task.key for t in current_plan.tasks)
                if planned:
                    current_plan.tasks = [replace(t, ready=False, recommended=False) if t.key == task.key else t
                                          for t in current_plan.tasks]
                    current_plan.workflow_steps = [replace(s, status="completed", ready=False) if s.task_key == task.key else s
                                                   for s in current_plan.workflow_steps]
                    current_plan.recommended_task_key = next((t.key for t in current_plan.tasks if t.ready), None)
                    self.plan_changed = True
            self.state.last_result_excerpt = source.last_result_excerpt
            details = result.get("details") or result
            for value in details.get("generated_files", []):
                path = Path(value).expanduser().resolve()
                if path.is_file() and path.is_relative_to(Path(profile.dataset_root).resolve()):
                    self.artifacts.add(str(path))
            from .ledger import PlanLedger
            PlanLedger(profile.dataset_root).write_run(
                plan_id=getattr(self.state.assistant_plan, "plan_id", None),
                task_key=task.key, title=task.title,
                status=str(result.get("completion_status") or "unknown"),
                summary=result.get("last_result") or {},
                generated_files=details.get("generated_files", []))
            self.emit({"kind": "scientific_result", "result": result})
            return {**result, "registered_artifacts": self.artifact_entries()}
        raise ValueError("Unsupported scientific tool.")
