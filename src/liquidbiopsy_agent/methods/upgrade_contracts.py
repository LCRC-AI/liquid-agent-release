"""Evidence-scoped declarations for implemented upgrade methods only."""
from liquidbiopsy_agent.methods.contracts import InputRequirement, MethodExecutionContract

DREAMS_CONTRACT = MethodExecutionContract(
    method_id="ctdna_read_error_model", implementation_kind="independent_reimplementation",
    supported_scope=("Independent source-derived CPU neural read-error background training and registered SNV likelihood inference.",
                     "Actual indexed cfDNA BAM, assay/panel/FASTA/molecule registration and frozen numeric model contracts."),
    validation_level="V1", minimum_execution_validation="V1",
    validation_evidence=("tests/test_ctdna_read_error_model.py", "tests/test_dreams_network.py", "tests/test_dreams_task_integration.py"),
    inputs=(InputRequirement(field="molecular_material", accepted_values=("cfDNA",), explanation="Matched plasma cfDNA assay and actual registered molecules are required."),),
    interpretation_limits=("V1 source-derived mathematics and synthetic BAM engineering; full original neural/clinical correspondence remains unverified.",
                           "Indels are unavailable; unsampled background calibration does not establish clinical specificity or MRD LoD.",
                           "The source-model mixture parameter is not a clinical tumour fraction or cancer probability."),
)

EXAI_CONTRACT = MethodExecutionContract(
    method_id="cfrna_exai", implementation_kind="original_adapter",
    supported_scope=("Unchanged original CPU Exai smRNA conditioning, embedding and no-mask reconstruction.",
                     "Exact 7349-feature original log1p-CPM namespace; bounded reference tasks within reviewed host scope."),
    validation_level="V1", minimum_execution_validation="V1",
    validation_evidence=("tests/test_cfrna_exai.py", "tests/test_exai_task_integration.py"),
    inputs=(InputRequirement(field="molecular_material", accepted_values=("cell_free_RNA",), explanation="Exact original smRNA features and physical assay/overlap declarations are required."),),
    interpretation_limits=("NC-ND original resources remain blocked by default; source, interpreter and rights are not supplied by task JSON.",
                           "Known or unknown training overlap and unknown physical assay remain reference-only, without independent validation claims.",
                           "Embeddings and reconstruction errors are not cancer scores, diagnosis, clinical calibration or performance."),
)

GENELLM_CONTRACT = MethodExecutionContract(
    method_id="cfrna_genellm", implementation_kind="original_adapter",
    supported_scope=("Bounded unchanged original CPU GeneLLM encoder and cluster representation from explicitly selected cfRNA FASTQ reads.",
                     "Host-reviewed exact vocabulary/encoder/centroids/classifier resources; default classifier output is withheld."),
    validation_level="V1", minimum_execution_validation="V1",
    validation_evidence=("tests/test_cfrna_genellm.py", "tests/test_genellm_task_integration.py"),
    inputs=(InputRequirement(field="molecular_material", accepted_values=("plasma_cfRNA",), explanation="Actual human plasma cfRNA stream selection and mapping/preprocessing review are required."),),
    interpretation_limits=("Original resources remain blocked by default; paper/archive license discrepancy is not resolved by a JSON acknowledgement.",
                           "A bounded selected prefix is not a whole-sample assay; container qualities are not measured Phred QC.",
                           "Optional qualified research scores use an explicit aggregation repair, are uncalibrated and never clinical probabilities."),
)

CNA_MONITORING_CONTRACT = MethodExecutionContract(
    method_id="tumor_informed_cna_monitoring", implementation_kind="independent_reimplementation",
    supported_scope=("Independent patient-matched CNA similarity, explicit neutral-anchor normalization and chromosome-local segmentation.",
                     "Conditional fraction only when an assessed baseline fraction is declared; no original informCNA SVM."),
    validation_level="V1", minimum_execution_validation="V1",
    validation_evidence=("tests/test_tumor_informed_cna_monitoring.py", "tests/test_cna_monitoring_task_integration.py"),
    inputs=(InputRequirement(field="molecular_material", accepted_values=("cfDNA",), explanation="Queries require separately drawn plasma cfDNA with an explicitly matched baseline."),),
    interpretation_limits=("Independent V1 mathematics; original dilution payload, trained SVM and positivity calibration unavailable.",
                           "Unknown identity, normalization, batch, depth or clone evolution remains an execution gate.",
                           "Similarity and conditional fraction are not cancer probabilities, positivity or clinical MRD LoD."),
)

FRAGMENT_LENGTH_TF_CONTRACT = MethodExecutionContract(
    method_id="fragment_length_tumor_fraction", implementation_kind="original_adapter",
    supported_scope=("Non-default unchanged Fragle research resources and actual assembly-region-filtered 51–400 bp molecular fragment lengths.",
                     "Exact HT/LT networks and selector; original resources require separately reviewed host scope.",
                     "Separate independent V1 train/save/restart/infer branch with bounded inert arrays, owner-bound provenance and reviewed host scope; synthetic engineering only."),
    validation_level="V1", minimum_execution_validation="V1",
    validation_evidence=("tests/test_fragment_length_tumor_fraction.py", "tests/test_fragle_task_integration.py"),
    inputs=(InputRequirement(field="molecular_material", accepted_values=("cell_free_DNA",), explanation="Explicit plasma cfDNA and compatible region-filtered paired alignments are required."),),
    interpretation_limits=("Restricted original resources remain blocked by default; task JSON cannot supply a trusted host grant.",
                           "Low coverage withholds the primary fraction; raw conformity values are not qualified TF estimates.",
                           "Independent model persistence is available at synthetic V1 only; independent real TF labels, calibrated uncertainty and MRD LoD remain unavailable."),
)

DDPCR_CLUSTERING_CONTRACT = MethodExecutionContract(
    method_id="ddpcr_clustering", implementation_kind="independent_reimplementation",
    supported_scope=("Experimental CPU density, spectral and peak-ensemble two-channel amplitude classification for explicit Bio-Rad QX100/QX200 exports.",
                     "Actual controls and target-pattern declarations; automatic suggestions, rain and ambiguity remain unaccepted."),
    validation_level="V1", minimum_execution_validation="V1",
    validation_evidence=("tests/test_ddpcr_clustering.py", "tests/test_ddpcr_task_integration.py"),
    inputs=(InputRequirement(field="representation", accepted_values=("two_channel_droplet_amplitudes",), explanation="Actual two-channel amplitudes and ordered channel identities are required."),),
    interpretation_limits=("V1 mathematical/engineering scope. Original expert labels, assay-specific sensitivity and real clinical performance remain unverified.",
                           "Human review is required before accepted partition counts; volumes and dilution cannot be inferred.",
                           "A review record does not authenticate a reviewer or establish MRD status."),
)

FRAGMENTATION_ORIGIN_CONTRACT = MethodExecutionContract(
    method_id="fragmentation_cell_origin", implementation_kind="independent_reimplementation",
    supported_scope=("Actual cfDNA WPS-to-FFT gene-window intensities and explicit expression-reference correlation ranks.",
                     "Build/annotation/scale/transform/sample/reference partitions remain declared; conditional gene resampling is separate from patient validation."),
    validation_level="V1", minimum_execution_validation="V1",
    validation_evidence=("tests/test_fragmentation_cell_origin.py", "tests/test_fragmentation_origin_task_integration.py"),
    inputs=(InputRequirement(field="molecular_material", accepted_values=("cfDNA",), explanation="Qualified molecular cfDNA fragments are required, not RNA matrices or coverage-width surrogates."),
            InputRequirement(field="representation", accepted_values=("molecular_fragment_bed", "proper_paired_bam"), explanation="Actual intervals or declared paired WGS alignments, gene windows and a matching expression reference are required.")),
    interpretation_limits=("V1 source-derived independent mathematics; original full WGS and 456-cell reference correspondence remain conditional.",
                           "Negative correlation support ranks are not calibrated cell fractions, tumour primary site, contamination diagnosis or metastasis.",
                           "Coverage, reference collinearity and missing genes can limit stability; gene bootstrap is not independent patient performance."),
)

TARGET_SEQUENCE_CONTRACT = MethodExecutionContract(
    method_id="cfrna_target_sequence_detection", implementation_kind="port",
    supported_scope=("Source-derived Python stranded paired cfRNA nullomer selection and bounded native mapping.",
                     "Explicit epitope/fusion sequence libraries, legacy coordinate duplicate removal and separate read/pair evidence."),
    validation_level="V1", minimum_execution_validation="V1",
    validation_evidence=("tests/test_cfrna_target_sequence_detection.py", "tests/test_target_sequence_task_integration.py"),
    inputs=(InputRequirement(field="specimen_type", accepted_values=("plasma", "serum"), explanation="Actual cfRNA material must be declared."),
            InputRequirement(field="molecular_material", accepted_values=("cfRNA",), explanation="DNA and gene abundance matrices are incompatible."),
            InputRequirement(field="representation", accepted_values=("paired_fastq_reads",), explanation="Actual stranded paired FASTQ reads and versioned target/index references are required.")),
    interpretation_limits=("Final published candidate columns match the tested fixture; historical stage counts differ and full original conformity remains unproven.",
                           "No independent-molecule, HLA binding, antigen presentation, immunogenicity, cancer diagnosis or treatment inference.",
                           "Original database resources retain separate rights; local access does not authorize redistribution."),
)

MOFA_CONTRACT = MethodExecutionContract(
    method_id="multiomics_factor_model", implementation_kind="original_adapter",
    supported_scope=("Original mofapy2 0.7.5 CPU Gaussian single-group train-only paired-view discovery.",
                     "Explicit patient/draw/aliquot joins; missing cells/views remain missing, never zero-filled.",
                     "Optional independent V1 frozen Gaussian inference for declared held-out subjects using fixed training preprocessing, posterior weight moments and noise precision."),
    validation_level="V2", minimum_execution_validation="V2",
    validation_evidence=("tests/test_multiomics_factor_model.py", "tests/test_multiomics_frozen_mofa.py", "tests/test_multiomics_new_branch_tasks.py"),
    inputs=(InputRequirement(field="specimen_type", accepted_values=("plasma", "serum"), explanation="All views must share an explicitly declared specimen matrix."),
            InputRequirement(field="representation", accepted_values=("paired_assay_feature_matrices",), explanation="Independent molecular feature axes and actual patient/draw/aliquot pairing are required.")),
    interpretation_limits=("Native numerical conformity is scoped to two Gaussian single-group reference branches, not real-assay or clinical validation.",
                           "Explicit frozen held-out Gaussian inference is a separate V1 extension: no held-out refitting, multi-group or non-Gaussian execution, causal mechanism or cancer probability. Assay QC and batch review must be explicit."),
)

DIABLO_CONTRACT = MethodExecutionContract(
    method_id="multiomics_supervised_integration", implementation_kind="independent_reimplementation",
    supported_scope=("CPU complete paired-view block sparse PLS-DA: explicit design/keepX, Horst updates, regression deflation and frozen centroid majority votes.",
                     "Optional bounded patient-group training-only tuning; external labels never select features or parameters.",
                     "Explicit mixomics_6_32_spectra_0_16_k1_no_restart_v1 has scoped V2 correspondence for the complete no-restart route; legacy_numpy_positive_svd_v1 remains the V1 default."),
    validation_level="V1", minimum_execution_validation="V1",
    validation_evidence=("tests/test_multiomics_supervised_integration.py", "tests/test_multiomics_task_integration.py",
                         "tests/test_multiomics_source_initialization.py", "tests/test_multiomics_source_profile_integration.py", "tests/test_multiomics_weighted_vote.py"),
    inputs=(InputRequirement(field="specimen_type", accepted_values=("plasma", "serum"), explanation="All views must share an explicitly declared specimen matrix."),
            InputRequirement(field="representation", accepted_values=("paired_assay_feature_matrices",), explanation="Complete paired molecular views and categorical training labels are required.")),
    interpretation_limits=("Legacy default remains V1; its full-design distance mismatches are retained. The explicit source-compatible profile has scoped original mixOmics 6.32.0 V2 comparisons on two/three-view, two-component references, not clinical validation.",
                           "Source-compatible initialization withholds restart, breakdown and nonunique directions. Ties abstain; missing blocks and other distances are unsupported. Explicit training-correlation weights have independent V1 scope, not full original parity.",
                           "Actual 35-subject paired-RNA study-reference execution and matched baselines do not establish integration superiority or complete physical/batch provenance.",
                           "No missing-block prediction or calibrated probability; tuning errors are not external held-out performance."),
)

CFRNA_PEAK_CONTRACT = MethodExecutionContract(
    method_id="cfrna_peak_calling", implementation_kind="independent_reimplementation",
    supported_scope=("Independent CPU transcript-aligned single-end cfRNA peak discovery, recurrence and frozen-region quantification.",
                     "Explicit half-open intervals; supervised discovery uses training patients only; historical v1 optional independent local-bin EM remains unchanged.",
                     "Explicit version2 cfpeak_source_core_2525d38_v2 uses separately compared source-convention core and optional complete-candidate clam_source_window_2525d38_v2; exact interval freezing is not author consensus."),
    validation_level="V1", minimum_execution_validation="V1",
    validation_evidence=("tests/test_cfrna_peak_calling.py", "tests/test_cfrna_peak_task_integration.py",
                         "tests/test_cfrna_peak_source_core.py", "tests/test_cfrna_peak_clam_reassignment.py"),
    inputs=(InputRequirement(field="molecular_material", accepted_values=("cfRNA",), explanation="cfRNA is required; DNA fragments and gene matrices are incompatible."),
            InputRequirement(field="representation", accepted_values=("transcript_aligned_fragments", "transcript_aligned_bam", "transcript_aligned_complete_candidates"), explanation="Declared transcript-forward single-end alignments, reference FASTA and annotation are required; complete candidates require explicit version2 source assignment scope.")),
    interpretation_limits=("Submitted assays remain V1 experimental. Fixed source-function core/CLAM comparisons are scoped V2 evidence, not complete cfPeak, CLIPper, CNN, library preprocessing or author consensus correspondence.",
                           "Source CLAM independently realizes rounded Bernoulli assignments; expected probability and selected unit records are distinct, not necessarily one selected record per read.",
                           "CNN weights remain separately gated by external rights and cannot be enabled through a model-supplied permission flag.",
                           "Peak significance/counts are not cancer probabilities or diagnostic validation."),
)


SIZE_DECONVOLUTION_CONTRACT = MethodExecutionContract(
    method_id="cfdna_size_deconvolution", implementation_kind="port",
    supported_scope=("CPU Lorentzian fits to explicit adjacent 1 bp molecular-fragment length histograms.",
                     "Ordinary, paired-width constrained and the author's residual-offset L2 variant."),
    validation_level="V2", minimum_execution_validation="V2",
    validation_evidence=("tests/test_cfdna_size_deconvolution.py",),
    inputs=(InputRequirement(field="molecular_material", accepted_values=("cfDNA",), explanation="Declared cfDNA material is required."),
            InputRequirement(field="representation", accepted_values=("molecular_fragment_length_histogram",), explanation="Molecular fragment lengths are required; coverage, centers and transcripts are incompatible."),
            InputRequirement(field="units", accepted_values=("bp",), explanation="Length units must be bp with explicit 1 bp bins."),
            InputRequirement(field="value_scale", accepted_values=("counts", "frequency"), explanation="Declare integer fragment counts or per-bin frequency; arbitrary signal values are incompatible.")),
    interpretation_limits=("V2 numerical correspondence covers pinned author examples. The ordinary fit was also checked on one published pooled-plasma histogram. Independent-patient and broader-assay validation remain pending.",
                           "Fitted areas are not tumour fractions, cell proportions or a cancer/MRD diagnostic result."),
)

LCMS_EXTRACTION_CONTRACT = MethodExecutionContract(
    method_id="lcms_feature_extraction", implementation_kind="original_adapter",
    supported_scope=("Original asari 1.18.5 CPU LC-MS MS1 extraction and retention-time alignment.",
                     "Explicit centroid mzML injections of one polarity, chromatography method and batch."),
    validation_level="V1", minimum_execution_validation="V1",
    validation_evidence=("tests/test_lcms_feature_extraction.py",),
    inputs=(InputRequirement(field="specimen_type", accepted_values=("plasma", "serum"), explanation="Declare plasma or serum; the adapter cannot infer sample material."),
            InputRequirement(field="molecular_material", accepted_values=("small_molecules",), explanation="Metabolomics input is required; this is not proteomic peptide extraction."),
            InputRequirement(field="representation", accepted_values=("centroid_mzml",), explanation="Centroid mzML MS1 spectra are required; vendor RAW conversion is unsupported."),
            InputRequirement(field="value_scale", accepted_values=("raw_detector_intensity",), explanation="Unprocessed detector intensity is required."),
            InputRequirement(field="units", accepted_values=("instrument_intensity",), explanation="Instrument intensity is not a concentration measurement.")),
    interpretation_limits=("Native asari 1.18.5 numerical correspondence and real pooled-plasma/QC technical material have separate scoped receipts. Independent-patient and broader-platform validation remain pending.",
                           "Unidentified MS1 features; no chemical confirmation, blank filtering, drift correction or clinical classification."),
)

PROTEOMICS_STATISTICS_CONTRACT = MethodExecutionContract(
    method_id="proteomics_feature_statistics", implementation_kind="port",
    supported_scope=("Python feature-level MaxQuant DDA/Spectronaut DIA/bounded OpenSWATH transition-area conversion and explicitly selected complete/observed-only/censored-AFT statistics.",
                     "Declared independent, paired or categorical time-course random-intercept designs; controlled-mixture scope is technical validation only."),
    validation_level="V1", minimum_execution_validation="V1",
    validation_evidence=("tests/test_proteomics_feature_statistics.py", "tests/test_proteomics_task_integration.py", "tests/test_openswath_conversion.py"),
    inputs=(InputRequirement(field="specimen_type", accepted_values=("plasma", "serum"), explanation="Declare plasma or serum; material is not inferred."),
            InputRequirement(field="molecular_material", accepted_values=("proteins",), explanation="Protein/peptide features are required; this is not small-molecule LC-MS extraction."),
            InputRequirement(field="representation", accepted_values=("feature_quantification_table",), explanation="Declared MaxQuant/Spectronaut/OpenSWATH feature-level tables, not a protein matrix, native OSW or RAW file."),
            InputRequirement(field="value_scale", accepted_values=("linear_intensity",), explanation="Positive linear feature intensity must be declared; log values are incompatible."),
            InputRequirement(field="units", accepted_values=("relative_instrument_intensity",), explanation="Relative feature intensity is not absolute concentration.")),
    interpretation_limits=("Submitted assays remain experimental V1. Scoped V2 references cover eight unchanged-default MSstats 4.0.1/Convert 1.2.2 cases including converters, AFT and complete contrasts; two paired/time technical designs match the same original model with separately declared sharper native optimizer controls.",
                           "The two original-default p/q precision failures remain retained; sharper-control comparisons do not establish unchanged-default parity. Unbalanced and whole-condition-missing policy branches, canonical real-plasma features and independent-patient validation remain outside this numerical claim.",
                           "Bounded OpenSWATH transition-area conversion is a new independent V1 subset, outside the earlier converter V2 references; filtered/missing observations stay NA. It does not run upstream search or identification.",
                           "No silent design or missingness fallback. Non-estimable contrasts remain missing, not discoveries.",
                           "Controlled-mixture technical differences do not support biological population inference; categorical time effects are not continuous slopes."),
)
