from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from liquidbiopsy_agent.utils.storage import resolve_data_path
from liquidbiopsy_agent.methods.contracts import MethodExecutionContract
from liquidbiopsy_agent.methods.upgrade_contracts import LCMS_EXTRACTION_CONTRACT, SIZE_DECONVOLUTION_CONTRACT, PROTEOMICS_STATISTICS_CONTRACT, CFRNA_PEAK_CONTRACT, MOFA_CONTRACT, DIABLO_CONTRACT, TARGET_SEQUENCE_CONTRACT, DDPCR_CLUSTERING_CONTRACT, FRAGMENTATION_ORIGIN_CONTRACT
from liquidbiopsy_agent.methods.upgrade_contracts import CNA_MONITORING_CONTRACT, FRAGMENT_LENGTH_TF_CONTRACT
from liquidbiopsy_agent.methods.upgrade_contracts import DREAMS_CONTRACT, EXAI_CONTRACT, GENELLM_CONTRACT


@dataclass(frozen=True)
class ToolRequirement:
    name: str
    kind: str
    install_hint: str
    optional: bool = False


@dataclass(frozen=True)
class Reference:
    label: str
    url: str


@dataclass(frozen=True)
class MethodSpec:
    key: str
    title: str
    signal_family: str
    modality: str
    maturity: str
    summary: str
    use_when: str
    input_requirements: tuple[str, ...]
    output_expectations: tuple[str, ...]
    requirements: tuple[ToolRequirement, ...] = ()
    internal_fallback: str | None = None
    command_templates: tuple[str, ...] = ()
    references: tuple[Reference, ...] = ()
    notes: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    execution_contract: MethodExecutionContract | None = None


@dataclass(frozen=True)
class RequirementStatus:
    name: str
    kind: str
    available: bool
    detail: str
    install_hint: str
    optional: bool = False


@dataclass(frozen=True)
class MethodAdvice:
    method: MethodSpec
    score: int
    reasons: tuple[str, ...]
    requirement_status: tuple[RequirementStatus, ...]

    @property
    def availability(self) -> str:
        if self.method.execution_contract is not None:
            contract = self.method.execution_contract
            if contract.validation_level == "V0" or contract.implementation_kind is None:
                return "guidance_only"
            return "execution_contract_check_required"
        required = [item for item in self.requirement_status if not item.optional]
        optional = [item for item in self.requirement_status if item.optional]
        if required and all(item.available for item in required):
            if optional and not all(item.available for item in optional):
                return "ready_with_optional_gaps"
            return "ready"
        if any(item.available for item in self.requirement_status):
            return "partial"
        if not self.requirement_status:
            return "internal_or_guidance_only"
        return "missing_external_tools"


_METHODS: tuple[MethodSpec, ...] = (
    MethodSpec(
        key="ctdna_read_error_model", title="DREAMS read-error background and SNV research",
        signal_family="ctDNA variants", modality="Indexed registered cfDNA BAM and matched assay references",
        maturity="implemented_experimental", summary="Independent CPU neural background error model, unsampled validation and source-model SNV likelihoods.",
        use_when="Study explicitly registered cfDNA read errors with separated training/validation patients and an exact frozen model contract.",
        input_requirements=("Controller-owned explicit BAM/FASTA/panel/molecule contract", "Actual matched assay and background exclusions", "Numeric frozen trained model for inference"),
        output_expectations=("Read features/error probabilities and coverage QC", "Background calibration and numeric model or SNV likelihood evidence", "Scientific report and provenance"),
        requirements=(ToolRequirement("torch", "python_module", "Install the ctdna-error-model extra."), ToolRequirement("pysam", "python_module", "Install pysam for indexed BAM/FASTA inspection.")),
        command_templates=("liquid-agent dreams-research <input.method.json> --output <new-run-directory>",),
        references=(Reference("Audited DREAMS source", "https://github.com/JakobSkouPedersenLab/dreams/tree/7b71930bc013a848977f35c5d345316414b94de7"),),
        notes=DREAMS_CONTRACT.interpretation_limits, tags=("DREAMS", "read error", "ctDNA", "SNV", "background"), execution_contract=DREAMS_CONTRACT,
    ),
    MethodSpec(
        key="cfrna_exai", title="Exai original smRNA research representations",
        signal_family="cell-free RNA", modality="Exact original smRNA log1p-CPM matrix and conditioning declarations",
        maturity="implemented_experimental", summary="Unchanged original Exai embeddings and reconstruction diagnostics within a separately reviewed internal host scope.",
        use_when="Inspect compatible 7349-feature original representations with explicit assay and author training-overlap declarations.",
        input_requirements=("Controller-owned exact original feature/scale contract", "Reviewed unchanged architecture, weights and original GPL source", "Explicit physical assay and nullable identity/overlap metadata"),
        output_expectations=("Embedding and reconstruction tables", "Feature coverage and sample reconstruction QC", "Scientific report and provenance"),
        requirements=(ToolRequirement("torch", "python_module", "Install the cfrna-exai extra with verified Torch/Lightning versions."),),
        command_templates=("liquid-agent exai-reference <owned-input.method.json> --output <new-owned-run-directory>",),
        references=(Reference("Original resource record", "https://doi.org/10.5281/zenodo.16943244"),),
        notes=EXAI_CONTRACT.interpretation_limits, tags=("Exai", "smRNA", "cfRNA", "embedding", "representation"), execution_contract=EXAI_CONTRACT,
    ),
    MethodSpec(
        key="cfrna_genellm", title="GeneLLM bounded cfRNA read representations",
        signal_family="cell-free RNA", modality="Declared selected human plasma cfRNA FASTQ stream",
        maturity="implemented_experimental", summary="Original CPU encoder/cluster representations with exact resource provenance and classifier output withheld by default.",
        use_when="Explore bounded read representations after explicit human mapping, preprocessing and assay review; selected prefixes do not establish whole-assay performance.",
        input_requirements=("Controller-owned explicit selected read/mate contract", "Separately reviewed original four-resource host scope", "Actual assay metadata or explicit author-reference limitations"),
        output_expectations=("Cluster occupancy representation and read QC", "Per-sample QC figures", "Scientific report and provenance"),
        requirements=(ToolRequirement("torch", "python_module", "Install the cfrna-genellm extra; original resource scope is separate."),),
        command_templates=("liquid-agent genellm-research <owned-input.method.json> --output <new-owned-run-directory>",),
        references=(Reference("GeneLLM study", "https://doi.org/10.1038/s41467-026-74411-3"),),
        notes=GENELLM_CONTRACT.interpretation_limits, tags=("GeneLLM", "cfRNA", "read representation", "embedding"), execution_contract=GENELLM_CONTRACT,
    ),
    MethodSpec(
        key="tumor_informed_cna_monitoring", title="Independent patient-matched CNA research monitoring",
        signal_family="cfDNA copy number", modality="Matched baseline and separately drawn plasma WGS profiles",
        maturity="implemented_experimental", summary="Independent explicit normalization, segmentation and CNA similarity; conditional fraction inherits an assessed baseline fraction.",
        use_when="Research patient-matched CNA signals with real identity, genome/bin/normalization references and reviewed clone stability. Positivity and original SVM are unavailable.",
        input_requirements=("Controller-owned *.method.json baseline/query contract", "Explicit reference, identity, protocol, batch and depth", "Informative baseline and reviewed clone evolution"),
        output_expectations=("Similarity and conditional fraction table", "Independent mathematical and execution records", "Scientific report and provenance"),
        requirements=(ToolRequirement("scipy", "python_module", "Install the cna-monitoring extra; BAM additionally requires pysam."),),
        command_templates=("liquid-agent cna-monitoring <input.method.json> --output <new-run-directory>",),
        references=(Reference("Tumour-informed CNA study", "https://doi.org/10.1038/s44321-026-00399-4"),),
        notes=CNA_MONITORING_CONTRACT.interpretation_limits, tags=("CNA", "CNV", "tumor informed", "similarity", "longitudinal"),
        execution_contract=CNA_MONITORING_CONTRACT,
    ),
    MethodSpec(
        key="fragment_length_tumor_fraction", title="Non-default Fragle fragment-length TF research",
        signal_family="cfDNA fragmentomics", modality="Actual assembly-region-filtered 51–400 bp paired fragment lengths",
        maturity="implemented_experimental", summary="Bounded original-resource HT/LT and selector research with exact provenance and withheld low-coverage estimates.",
        use_when="Inspect qualified plasma cfDNA lengths within a separately reviewed host research scope. Default resources remain blocked, and internal reference conformity does not validate clinical TF accuracy.",
        input_requirements=("Controller-owned exact original-resource contract", "Actual compatible assembly-filtered paired BAM or declared histogram provenance", "Separately reviewed host scope outside scientific JSON"),
        output_expectations=("Filtered length counts and selected features", "Qualified research estimate or explicit withholding status", "QC figure, report and provenance"),
        requirements=(ToolRequirement("torch", "python_module", "Install the fragment-length-tf extra; original resources also require host review."),
                      ToolRequirement("pysam", "python_module", "Install pysam for real indexed BAM extraction.")),
        command_templates=("liquid-agent fragle-research <owned-input.method.json> --output <new-owned-run-directory>",),
        references=(Reference("Fragle source", "https://github.com/skandlab/FRAGLE/tree/3212220151e4250cd8eeb5f26f50c17b878a55da"),),
        notes=FRAGMENT_LENGTH_TF_CONTRACT.interpretation_limits, tags=("Fragle", "fragment length", "TF research", "cfDNA"),
        execution_contract=FRAGMENT_LENGTH_TF_CONTRACT,
    ),
    MethodSpec(
        key="ddpcr_clustering", title="Two-channel ddPCR clustering with pending human review",
        signal_family="digital PCR", modality="Declared Bio-Rad QX100/QX200 droplet amplitudes",
        maturity="implemented_experimental", summary="Three independent clustering families produce explicit target suggestions, rain/ambiguity, QC plots and unsigned review templates.",
        use_when="Inspect actual two-channel amplitudes with known device, ordered channels and target patterns. Human review must precede accepted quantitative partition counts.",
        input_requirements=("Explicit *.method.json amplitudes/control contract", "Actual platform/run/channel/target identities", "Declared specimen, volumes and dilution where known"),
        output_expectations=("Droplet classification and rain/ambiguity diagnostics", "Per-well amplitude figures and unsigned review template", "Scientific report, hashes and provenance"),
        requirements=(ToolRequirement("scipy", "python_module", "Install the ddpcr-clustering extra."),),
        command_templates=("liquid-agent ddpcr-clustering <input.method.json> --output <new-run-directory>",),
        references=(Reference("Audited ddPCRclust source", "https://github.com/bgbrink/ddPCRclust/tree/24dbdce3b357a2863a1e281a8cc35bbe84343f09"),),
        notes=DDPCR_CLUSTERING_CONTRACT.interpretation_limits, tags=("ddpcr", "dpcr", "digital pcr", "droplet", "amplitude", "rain", "clustering"),
        execution_contract=DDPCR_CLUSTERING_CONTRACT,
    ),
    MethodSpec(
        key="fragmentation_cell_origin", title="cfDNA fragmentation cell-reference ranking",
        signal_family="cfDNA fragmentomics", modality="Qualified molecular fragments and gene-window expression references",
        maturity="implemented_experimental", summary="Source-derived WPS/FFT gene intensities, reference-expression correlation ranks and coverage/collinearity/stability diagnostics.",
        use_when="Compare actual paired cfDNA WGS fragments with a declared compatible gene-window and expression reference; no composition percentage or primary-site classifier.",
        input_requirements=("Explicit *.method.json proper-pair/BED and reference contract", "Matched genome build and gene annotation", "Explicit reference scale, transform and donor partition"),
        output_expectations=("Gene-window intensities and coverage", "Conditional cell-reference correlation ranks", "Per-sample QC figures, scientific report and provenance"),
        requirements=(ToolRequirement("scipy", "python_module", "Install the fragmentation-origin extra; BAM additionally requires pysam."),),
        command_templates=("liquid-agent fragmentation-origin <input.method.json> --output <new-run-directory>",),
        references=(Reference("Fragmentation cell-origin study", "https://doi.org/10.1038/s41467-024-46435-0"),),
        notes=FRAGMENTATION_ORIGIN_CONTRACT.interpretation_limits, tags=("fragmentomics", "wps", "fft", "cell origin", "nucleosome", "cfDNA"),
        execution_contract=FRAGMENTATION_ORIGIN_CONTRACT,
    ),
    MethodSpec(
        key="cfrna_target_sequence_detection", title="cfRNA target sequence evidence (experimental FastNeo port)",
        signal_family="cell-free RNA", modality="Stranded paired cfRNA FASTQ reads",
        maturity="implemented_experimental", summary="Source-derived Python nullomer scanning, fixed native alignment and candidate evidence with separate read/pair support and explicit library diagnostics.",
        use_when="Search actual declared cfRNA reads against supplied versioned target libraries. This does not establish somatic status, antigen presentation or treatment utility.",
        input_requirements=("Explicit *.method.json paired-read contract", "Actual stranded cfRNA FASTQ mates", "Mate-specific libraries, annotations and matching Bowtie2 indices"),
        output_expectations=("Candidate and mapped-read evidence tables", "Input/library/filter QC and candidate figure", "Scientific report and hash-verified provenance"),
        requirements=(ToolRequirement("pysam", "python_module", "Install pysam in the main Python runtime."),
                      ToolRequirement("bowtie2", "executable", "Configure host Bowtie2 or LIQUID_AGENT_BOWTIE2; scientific manifests cannot provide commands.")),
        command_templates=("liquid-agent cfrna-targets <input.method.json> --output <new-run-directory>",),
        references=(Reference("Audited FastNeo source", "https://github.com/yashumayank/FastNeo/tree/57556da3c64eaeb8037df822a142fb0caf475435"),),
        notes=TARGET_SEQUENCE_CONTRACT.interpretation_limits,
        tags=("cfrna", "cfRNA", "fastneo", "nullomer", "fusion", "target sequence", "neoepitope"),
        execution_contract=TARGET_SEQUENCE_CONTRACT,
    ),
    MethodSpec(
        key="finaletoolkit_fragmentomics",
        title="FinaleToolkit cfDNA fragmentomics",
        signal_family="cfDNA fragmentomics",
        modality="paired-end cfDNA WGS / fragment files",
        maturity="mature_optional_external",
        summary="High-speed cfDNA fragmentation toolkit covering fragment length, coverage, end motifs, WPS, DELFI, and cleavage profiles.",
        use_when="Use for aligned paired-end cfDNA WGS BAM/CRAM or indexed fragment files when the question is fragmentomics, DELFI-style features, WPS, end motifs, or cleavage profiles.",
        input_requirements=("coordinate-sorted BAM/CRAM with index", "or bgzipped/tabix-indexed fragment files"),
        output_expectations=("fragment feature tables", "DELFI/WPS/end-motif/coverage outputs", "CLI or Python API outputs"),
        requirements=(
            ToolRequirement("finaletoolkit", "executable", "pip install finaletoolkit or conda install -c bioconda -c conda-forge finaletoolkit"),
            ToolRequirement("finaletoolkit", "python_module", "pip install finaletoolkit", optional=True),
        ),
        internal_fallback="Use run_cfdna_raw_signal_analysis_suite for fragment-length histograms and end-motif tables already materialized by this project.",
        command_templates=(
            "finaletoolkit --help",
            "python scripts/run_cfdna_raw_signal_analysis_suite.py --frag_dir <frag_dir> --end_motif_table <motif_table> --output_dir <output_dir>",
        ),
        references=(
            Reference("FinaleToolkit GitHub", "https://github.com/epifluidlab/FinaleToolkit"),
            Reference("FinaleToolkit PyPI", "https://pypi.org/project/FinaleToolkit/"),
            Reference("FinaleToolkit features", "https://finaletoolkit.readthedocs.io/en/latest/documentation/user_guide/features.html"),
        ),
        notes=("Best treated as optional acceleration/deep feature extraction, not a mandatory dependency.",),
        tags=("fragmentomics", "delfi", "wps", "end motif", "cleavage", "cfDNA", "wgs"),
    ),
    MethodSpec(
        key="delfi_fragmentome_features",
        title="DELFI-style genome-wide fragmentome features",
        signal_family="cfDNA fragmentomics",
        modality="low-pass cfDNA WGS",
        maturity="validated_method_external_or_internal_proxy",
        summary="Genome-wide fragmentation abnormality framework using regional coverage and fragment-size imbalance, often implemented through dedicated pipelines or FinaleToolkit features.",
        use_when="Use for low-pass cfDNA WGS cancer detection/monitoring studies where genome-wide fragment patterns are the primary signal.",
        input_requirements=("low-pass paired-end WGS fragments", "bin/region definitions", "case/control or monitoring metadata for supervised interpretation"),
        output_expectations=("regional short/long fragment ratios", "genome-wide feature matrix", "grouped summaries or classifier-ready table"),
        requirements=(),
        internal_fallback="Use the existing BED cohort pipeline plus cfdna_raw_signal_analysis to produce fragment-length and genomewide-signal summaries; use FinaleToolkit if installed for full DELFI feature extraction.",
        command_templates=(
            "python scripts/run_pipeline.py --input <bed_or_frag_dir> --output <run_dir>",
            "python scripts/run_cfdna_raw_signal_analysis_suite.py --frag_dir <frag_dir> --cnv_dir <cnv_dir> --labels_table <labels.csv> --output_dir <output_dir>",
        ),
        references=(
            Reference("DELFI Nature paper", "https://pmc.ncbi.nlm.nih.gov/articles/PMC6774252/"),
            Reference("FinaleToolkit DELFI feature docs", "https://finaletoolkit.readthedocs.io/en/latest/documentation/user_guide/features.html"),
        ),
        notes=("Do not present a clinical classifier unless an explicitly trained and validated model is provided.",),
        tags=("fragmentomics", "delfi", "low-pass", "cancer detection", "cfDNA"),
    ),
    MethodSpec(
        key="cfdnapro_fragmentomics",
        title="cfDNAPro robust fragmentomic feature extraction",
        signal_family="cfDNA fragmentomics",
        modality="paired-end cfDNA WGS BAM",
        maturity="mature_optional_external",
        summary="R/Bioconductor framework for standardized cfDNA fragment curation and robust fragmentomic feature extraction.",
        use_when="Use when the priority is reproducible fragment definition, fragment-length statistics, motif-oriented summaries, and cross-feature cfDNA fragmentomics in an R/Bioconductor workflow.",
        input_requirements=("paired-end BAM", "genome label/resources", "R/Bioconductor environment"),
        output_expectations=("curated fragment objects", "fragment-length metrics", "motif/CNV-related feature tables", "R analysis objects"),
        requirements=(
            ToolRequirement("Rscript", "executable", "Install R and Bioconductor cfDNAPro"),
            ToolRequirement("cfDNAPro", "r_package", "BiocManager::install('cfDNAPro')"),
        ),
        internal_fallback="Use the internal raw-signal suite for fragment-length and motif summaries; use cfDNAPro when strict fragment curation and Bioconductor interoperability are required.",
        command_templates=(
            "Rscript -e \"library(cfDNAPro); packageVersion('cfDNAPro')\"",
            "Rscript -e \"library(cfDNAPro); result <- readBam('<sample.bam>', genome_label='hg38') |> callLength(genome_label='hg38')\"",
        ),
        references=(
            Reference("cfDNAPro GitHub", "https://github.com/hw538/cfDNAPro"),
            Reference("cfDNAPro Bioconductor vignette", "https://www.bioconductor.org/packages/release/bioc/vignettes/cfDNAPro/inst/doc/cfDNAPro.html"),
            Reference("cfDNAPro Genome Biology paper", "https://genomebiology.biomedcentral.com/articles/10.1186/s13059-025-03607-5"),
        ),
        notes=("Best positioned as a careful feature-extraction route, not as a replacement for all downstream interpretation.",),
        tags=("fragmentomics", "cfdnapro", "fragment length", "motif", "bioconductor", "cfDNA", "wgs"),
    ),
    MethodSpec(
        key="griffin_nucleosome_profiling",
        title="Griffin nucleosome profiling",
        signal_family="cfDNA fragmentomics",
        modality="cfDNA WGS around genomic loci",
        maturity="research_optional_external",
        summary="Nucleosome profiling framework using cfDNA WGS coverage/fragmentation around predefined loci with GC-bias correction.",
        use_when="Use when the biological question is nucleosome positioning, tissue-of-origin, or expression-linked accessibility around known loci.",
        input_requirements=("aligned cfDNA WGS", "locus/region set", "reference genome and GC/bias resources"),
        output_expectations=("nucleosome profiles", "locus-level feature matrix", "classification/regression-ready summaries"),
        requirements=(
            ToolRequirement("snakemake", "executable", "conda install -c bioconda snakemake", optional=True),
        ),
        internal_fallback="Use region_signal_table metaprofiles and raw region summaries when a Griffin-compatible workflow is not installed.",
        command_templates=(
            "# Follow Griffin repository/wiki configuration for cohort-scale runs.",
            "python scripts/run_cfdna_raw_signal_analysis_suite.py --region_signal_table <region_signal_table> --output_dir <output_dir>",
        ),
        references=(
            Reference("Griffin paper", "https://pmc.ncbi.nlm.nih.gov/articles/PMC9719521/"),
            Reference("Griffin GitHub", "https://github.com/adoebley/Griffin"),
        ),
        notes=("Treat as a specialized follow-up, not the first default for shallow or sparse data.",),
        tags=("fragmentomics", "nucleosome", "wps", "gc correction", "tissue of origin"),
    ),
    MethodSpec(
        key="liquorice_region_coverage",
        title="LIQUORICE region-centered cfDNA coverage",
        signal_family="cfDNA regional coverage / epigenetic signal",
        modality="cfDNA WGS region-of-interest coverage",
        maturity="mature_optional_external",
        summary="Bias-corrected quantification of cfDNA coverage changes around user-provided regions of interest.",
        use_when="Use for region sets such as promoters, enhancers, open chromatin, transcription-factor sites, or custom panels in cfDNA WGS.",
        input_requirements=("cfDNA WGS BAM", "BED regions of interest", "mappability/GC/reference resources"),
        output_expectations=("bias-corrected region coverage tables", "region metaprofiles", "summary plots"),
        requirements=(
            ToolRequirement("liquorice", "executable", "pip install LIQUORICE or follow https://liquorice.readthedocs.io/"),
        ),
        internal_fallback="Use epigenomic preprocessing region summaries and cfdna_raw_signal region metaprofiles for lightweight local inspection.",
        command_templates=(
            "liquorice --help",
            "python scripts/run_cfdna_raw_signal_suite.py --region_signal_table <region_signal_table> --output_dir <output_dir>",
        ),
        references=(
            Reference("LIQUORICE docs", "https://liquorice.readthedocs.io/"),
            Reference("LIQUORICE paper", "https://academic.oup.com/bioinformaticsadvances/article/2/1/vbac017/6553061"),
        ),
        tags=("region coverage", "fragmentomics", "epigenetic", "liquorice", "promoter", "enhancer"),
    ),
    MethodSpec(
        key="lbfextract_fragmentomics",
        title="LBFextract regulatory-region fragmentomics",
        signal_family="cfDNA fragmentomics",
        modality="cfDNA WGS BAM plus region/BED sets",
        maturity="research_optional_external",
        summary="Python CLI/API for coverage-based and fragmentomics-based feature extraction around regulatory regions and transcription-factor binding site sets.",
        use_when="Use as a specialized follow-up when the user asks about regulatory footprints, transcription-factor occupancy proxies, region-centered fragment length distributions, or coverage profiles from cfDNA WGS.",
        input_requirements=("BAM files", "BED region sets", "reference-compatible coordinates", "Python environment"),
        output_expectations=("coverage signals", "fragment-length distribution heatmaps", "per-region feature tables", "summary plots"),
        requirements=(
            ToolRequirement("lbfextract", "executable", "pip install lbfextract or follow https://lbf.readthedocs.io/"),
            ToolRequirement("lbfextract", "python_module", "pip install lbfextract", optional=True),
        ),
        internal_fallback="Use internal region metaprofiles and raw-signal region summaries when LBFextract is not installed.",
        command_templates=(
            "lbfextract --help",
            "lbfextract feature_extraction_commands --help",
            "python scripts/run_cfdna_raw_signal_suite.py --region_signal_table <region_signal_table> --output_dir <output_dir>",
        ),
        references=(
            Reference("LBFextract documentation", "https://lbf.readthedocs.io/en/latest/"),
            Reference("LBFextract tutorial", "https://lbf.readthedocs.io/en/latest/tutorial.html"),
        ),
        notes=("Treat as a biologically focused follow-up after basic fragmentomics QC has passed.",),
        tags=("fragmentomics", "lbfextract", "regulatory", "tfbs", "coverage", "fragment length", "footprint", "cfDNA"),
    ),
    MethodSpec(
        key="cfdnapipe_wgs_wgbs_workflow",
        title="cfDNApipe integrated WGS/WGBS workflow",
        signal_family="cfDNA integrated WGS/WGBS",
        modality="cfDNA WGS / WGBS FASTQ or BAM",
        maturity="mature_optional_external",
        summary="Python pipeline for cfDNA WGS/WGBS QC and analysis, including CNV, DMR, and fragment-size alteration modules.",
        use_when="Use when the user wants a broad external workflow for cfDNA WGS/WGBS from raw or intermediate files rather than a single specialized module.",
        input_requirements=("FASTQ or BAM", "reference resources", "Unix/conda-style environment", "assay metadata"),
        output_expectations=("QC reports", "CNV outputs", "DMR outputs", "fragment-size alteration summaries", "pipeline graph outputs"),
        requirements=(
            ToolRequirement("cfDNApipe", "python_module", "pip install cfdnapipe or follow https://github.com/XWangLabTHU/cfDNApipe"),
        ),
        internal_fallback="Use Liquid Agent's modular preprocessing, raw-signal, CNV, and methylation-summary routes when a full external pipeline is unnecessary or not installed.",
        command_templates=(
            "python -c \"import cfDNApipe; print(cfDNApipe.__file__)\"",
            "# Follow cfDNApipe preset WGS/WGBS workflows when raw FASTQ-to-report execution is needed.",
        ),
        references=(
            Reference("cfDNApipe GitHub", "https://github.com/XWangLabTHU/cfDNApipe"),
            Reference("cfDNApipe documentation", "https://cfdnapipe-doc.readthedocs.io/en/latest/index.html"),
            Reference("cfDNApipe paper", "https://academic.oup.com/bioinformatics/article/37/22/4251/6286958"),
        ),
        notes=("Useful as an external broad workflow, but Liquid Agent should still prefer focused internal modules for quick local inspection.",),
        tags=("cfdnapipe", "integrated workflow", "dmr", "wgbs", "wgs", "workflow", "cfDNA"),
    ),
    MethodSpec(
        key="cfdna_uniflow_wgs_workflow",
        title="cfDNA UniFlow WGS preprocessing and signal workflow",
        signal_family="cfDNA integrated WGS workflow",
        modality="cfDNA WGS FASTQ/BAM preprocessing, QC, CNV, and coverage-derived signals",
        maturity="mature_optional_external",
        summary="Snakemake workflow for standardized cfDNA WGS preprocessing, QC reporting, GC-bias correction, ichorCNA-style copy-number estimation, and region-centered signal extraction.",
        use_when="Use when raw or intermediate cfDNA WGS data need a reproducible external preprocessing/reporting workflow before Liquid Agent summarizes downstream fragmentomics or CNV outputs.",
        input_requirements=("FASTQ or BAM", "Snakemake/conda environment", "reference genome resources", "sample configuration"),
        output_expectations=("processed BAMs", "QC/MultiQC-style report", "copy-number state estimates", "GC-corrected coverage-derived signals"),
        requirements=(
            ToolRequirement("snakemake", "executable", "conda install -c bioconda snakemake"),
            ToolRequirement("conda", "executable", "Install Miniconda/Mambaforge for cfDNA UniFlow per-rule environments", optional=True),
            ToolRequirement("cfDNA UniFlow workflow", "manual_resource", "Clone/configure https://github.com/kircherlab/cfDNA-UniFlow before execution"),
        ),
        internal_fallback="Use Liquid Agent's internal preprocessing, raw-signal analysis, CNV summaries, and method report when a full Snakemake workflow is unnecessary or not configured.",
        command_templates=(
            "git clone https://github.com/kircherlab/cfDNA-UniFlow.git",
            "snakemake --use-conda --configfile <config.yaml> --snakefile <Snakefile> --cores <n>",
        ),
        references=(
            Reference("cfDNA UniFlow GitHub", "https://github.com/kircherlab/cfDNA-UniFlow"),
            Reference("cfDNA UniFlow paper", "https://pmc.ncbi.nlm.nih.gov/articles/PMC11659977/"),
        ),
        notes=("Best treated as an external workflow choice; do not duplicate its full Snakemake execution inside quick local agent tests.",),
        tags=("cfdna-uniflow", "uniflow", "wgs", "workflow", "preprocessing", "qc", "gc bias", "cnv", "fragmentomics", "cfDNA"),
    ),
    MethodSpec(
        key="cfdnafe_multiomics_features",
        title="cfDNAFE multi-omics feature extraction",
        signal_family="cfDNA fragmentomics / methylation / CNV feature extraction",
        modality="cfDNA WGS/WGBS feature tables",
        maturity="research_optional_external",
        summary="Python package for extracting cfDNA WGS/WGBS features spanning fragmentation, breakpoint/end motifs, WPS, orientation-aware fragmentation, mutation signatures, CNV, and methylation-derived features.",
        use_when="Use when a user wants a broad feature-extraction layer from cfDNA WGS or WGBS rather than one narrowly scoped fragmentomics metric.",
        input_requirements=("BED.GZ-style fragment files or supported WGS/WGBS intermediate files", "genome annotation resources", "Python environment"),
        output_expectations=("multi-signal feature matrices", "fragmentation/WPS/OCF tables", "CNV and methylation-associated feature summaries"),
        requirements=(
            ToolRequirement("cfDNAFE", "executable", "Install cfDNAFE from https://github.com/Cuiwanxin1998/cfDNAFE"),
        ),
        internal_fallback="Use internal raw-signal analysis modules for fragment length, motifs, WPS-like region summaries, CNV burden, and methylation-proxy tables when cfDNAFE is not installed.",
        command_templates=(
            "cfDNAFE --help",
            "cfDNAFE wps -p <fragments.bed.gz> -o <output_dir>",
        ),
        references=(
            Reference("cfDNAFE GitHub", "https://github.com/Cuiwanxin1998/cfDNAFE"),
            Reference("cfDNAFE paper", "https://pubmed.ncbi.nlm.nih.gov/40472984/"),
        ),
        notes=("Good broad research feature extractor; downstream clinical classification still requires separately validated models.",),
        tags=("cfdnafe", "feature extraction", "fragmentomics", "wps", "ocf", "end motif", "cnv", "methylation", "wgbs", "wgs"),
    ),
    MethodSpec(
        key="cfdnaanalyzer_feature_suite",
        title="cfDNAanalyzer genomic and fragmentomic feature suite",
        signal_family="cfDNA fragmentomics / CNV feature extraction",
        modality="cfDNA sequencing BAM-derived feature matrices",
        maturity="research_optional_external",
        summary="Comprehensive cfDNA feature toolkit that can generate and visualize CNA, end-motif, footprinting, nucleosome, WPS, OCF, end-motif-ratio, fragment-ratio, and promoter-fragmentation-entropy features.",
        use_when="Use when a user asks for a broad feature landscape from cfDNA sequencing and wants matrix outputs suitable for later visualization or machine-learning review.",
        input_requirements=("BAM list or toolkit-specific sample manifest", "reference resources", "shell/R/Python dependencies"),
        output_expectations=("feature matrices such as CNA.csv, EM.csv, WPS.csv, OCF.csv, PFE.csv", "example visualization scripts", "classification-ready matrices"),
        requirements=(
            ToolRequirement("bash", "executable", "Install cfDNAanalyzer and run its shell workflow from project documentation"),
            ToolRequirement("Rscript", "executable", "Install R for cfDNAanalyzer visualization examples", optional=True),
            ToolRequirement("cfDNAanalyzer workflow", "manual_resource", "Install/configure cfDNAanalyzer and its reference resources from https://liymlab.github.io/cfDNAanalyzer/Tutorial/"),
        ),
        internal_fallback="Use Liquid Agent raw-signal suites and feature-store analysis for quick local review; use cfDNAanalyzer when the full published feature family is required.",
        command_templates=(
            "bash cfDNAanalyzer.sh -I <bam_input.txt> -o <output_dir> -F CNA,EM,FP,NOF,NP,WPS,OCF,EMR,FPR,PFE",
        ),
        references=(Reference("cfDNAanalyzer tutorial", "https://liymlab.github.io/cfDNAanalyzer/Tutorial/"),),
        notes=("Treat as an external feature-generation suite; Liquid Agent can consume the generated matrices after they exist.",),
        tags=("cfdnaanalyzer", "fragmentomics", "cna", "cnv", "end motif", "wps", "ocf", "pfe", "feature extraction"),
    ),
    MethodSpec(
        key="emit_end_motif_transformer",
        title="EMIT end-motif Transformer",
        signal_family="cfDNA fragmentomics",
        modality="cfDNA end-motif sequences / fragment ends",
        maturity="research_optional_external",
        summary="Self-supervised Transformer for cfDNA end-motif representation learning, followed by linear probing for cancer-detection-style tasks.",
        use_when="Use as an exploratory deep-learning follow-up when end-motif patterns are central and the user has enough samples for training or transfer evaluation.",
        input_requirements=("end-motif training table in EMIT format", "GPU recommended", "Python/PyTorch/transformers environment"),
        output_expectations=("pretrained end-motif representations", "linear-probe predictions", "checkpoint/log outputs"),
        requirements=(
            ToolRequirement("torch", "python_module", "pip install torch", optional=True),
            ToolRequirement("transformers", "python_module", "pip install transformers", optional=True),
            ToolRequirement("EMIT code/model", "manual_resource", "Clone https://github.com/nglaz0v/EMIT and prepare EMIT-format input files"),
        ),
        internal_fallback="Use internal end-motif summary tables and metadata-aware plots before attempting deep end-motif representation learning.",
        command_templates=(
            "git clone https://github.com/nglaz0v/EMIT.git",
            "bash linear_probe.sh  # after preparing EMIT-format data per repository instructions",
        ),
        references=(
            Reference("EMIT GitHub", "https://github.com/nglaz0v/EMIT"),
            Reference("EMIT paper", "https://doi.org/10.1038/s41698-024-00635-5"),
        ),
        notes=("Research-level deep model; do not make it the default over simple motif summaries on small cohorts.",),
        tags=("emit", "transformer", "end motif", "fragmentomics", "deep learning", "cfDNA", "cancer detection"),
    ),
    MethodSpec(
        key="deepfrag_fragmentomics_detection",
        title="DeepFRAG fragment-size deep-learning model",
        signal_family="cfDNA fragmentomics",
        modality="cfDNA WGS fragment-size probability profiles",
        maturity="research_watchlist_external",
        summary="Deep-learning framework using cfDNA fragment-size probability mass functions and wavelet-derived features for cancer-detection-style modeling.",
        use_when="Use only as a research comparison when the user explicitly asks for deep fragment-size classifiers and has a cohort design suitable for supervised modeling.",
        input_requirements=("cfDNA fragment sizes from WGS", "case/control labels", "model-training environment", "careful train/test separation"),
        output_expectations=("fragment-size profile features", "trained classifier outputs", "model performance metrics"),
        requirements=(
            ToolRequirement("DeepFRAG code/resources", "manual_resource", "Clone https://github.com/andreykoch/DeepFRAG and follow the paper repository instructions"),
        ),
        internal_fallback="Use internal fragment-length distribution summaries and grouped effect tables as the stable first-pass route.",
        command_templates=("# Follow the DeepFRAG repository after validating cohort size, labels, and train/test separation.",),
        references=(
            Reference("DeepFRAG paper", "https://pmc.ncbi.nlm.nih.gov/articles/PMC12973171/"),
            Reference("DeepFRAG GitHub", "https://github.com/andreykoch/DeepFRAG"),
        ),
        notes=("Very new and model-heavy; keep as watchlist/research rather than a default production route.",),
        tags=("deepfrag", "fragmentomics", "deep learning", "fragment size", "wavelet", "cancer detection"),
    ),
    MethodSpec(
        key="ichorcna_tumor_fraction",
        title="ichorCNA ULP-WGS tumor fraction and CNA",
        signal_family="copy number variation",
        modality="ULP-WGS / LPWGS cfDNA",
        maturity="mature_optional_external",
        summary="R-based probabilistic model for ULP-WGS cfDNA tumor fraction estimation, segmentation, and broad copy-number alteration calling.",
        use_when="Use for ultra-low-pass cfDNA WGS when tumor fraction and broad copy-number alteration burden are central outputs.",
        input_requirements=("WIG/read-count bins", "panel of normals or normal correction resources", "genome build resources"),
        output_expectations=("tumor fraction estimate", "copy-number segments", "genome-wide CNA plots"),
        requirements=(
            ToolRequirement("Rscript", "executable", "Install R, then install ichorCNA from https://github.com/broadinstitute/ichorCNA"),
            ToolRequirement("ichorCNA", "r_package", "Install the ichorCNA R package from GitHub/Broad instructions"),
        ),
        internal_fallback="Use LPWGS preprocessing plus cfdna_raw_signal_analysis arm-level/genomewide burden summaries when ichorCNA resources are not configured.",
        command_templates=(
            "Rscript <ichorCNA>/scripts/runIchorCNA.R --id <sample_id> --WIG <sample.wig> --gcWig <gc.wig> --mapWig <map.wig> --outDir <out_dir>",
            "python scripts/preprocess_lpwgs_signal.py --input <input> --output_dir <preprocessed_dir>",
        ),
        references=(
            Reference("ichorCNA GitHub", "https://github.com/broadinstitute/ichorCNA"),
            Reference("ULP-WGS cfDNA ichorCNA application", "https://www.nature.com/articles/s41467-017-00965-y"),
        ),
        notes=("Requires assay/build-specific reference resources; do not interpret proxy CNV burden as tumor fraction.",),
        tags=("cnv", "copy number", "tumor fraction", "ichor", "lpwgs", "ulpwgs", "cfDNA"),
    ),
    MethodSpec(
        key="qdnaseq_shallow_wgs_cnv",
        title="QDNAseq shallow-WGS copy-number workflow",
        signal_family="copy number variation",
        modality="shallow WGS / LPWGS",
        maturity="mature_optional_external",
        summary="Bioconductor workflow for binning, correcting, segmenting, and calling CNAs from shallow whole-genome sequencing.",
        use_when="Use for low-coverage whole-genome sequencing where an R/Bioconductor CNA workflow is acceptable and reference bins are available.",
        input_requirements=("BAM files", "genome/bin annotations", "R/Bioconductor environment"),
        output_expectations=("corrected bins", "segments", "copy-number calls", "QC plots"),
        requirements=(
            ToolRequirement("Rscript", "executable", "Install R and Bioconductor QDNAseq"),
            ToolRequirement("QDNAseq", "r_package", "BiocManager::install('QDNAseq')"),
        ),
        internal_fallback="Use project LPWGS preprocessing, segmentation, and arm-burden summaries for lightweight local runs.",
        command_templates=(
            "Rscript -e \"library(QDNAseq); packageVersion('QDNAseq')\"",
            "python scripts/preprocess_lpwgs_signal.py --input <input> --output_dir <preprocessed_dir>",
        ),
        references=(
            Reference("QDNAseq Bioconductor", "https://bioconductor.org/packages/QDNAseq/"),
            Reference("QDNAseq shallow WGS paper", "https://pmc.ncbi.nlm.nih.gov/articles/PMC4248318/"),
        ),
        tags=("cnv", "copy number", "shallow wgs", "lpwgs", "qdnaseq"),
    ),
    MethodSpec(
        key="wisecondorx_shallow_wgs_cnv",
        title="WisecondorX shallow-WGS CNV detection",
        signal_family="copy number variation",
        modality="shallow WGS / cfDNA low-pass WGS",
        maturity="mature_optional_external",
        summary="Evolved WISECONDOR implementation for shallow WGS copy-number detection with reference creation and prediction stages.",
        use_when="Use for shallow-WGS CNV workflows where a reference set is available and the question is broad CNA detection rather than tumor-fraction estimation.",
        input_requirements=("BAM/CRAM", "matched reference cohort or reference npz", "reference FASTA for CRAM", "Python/R dependencies"),
        output_expectations=("npz intermediate files", "segments/aberrations BED files", "statistics tables", "CNV plots"),
        requirements=(
            ToolRequirement("WisecondorX", "executable", "conda install -c conda-forge -c bioconda wisecondorx or pip install from GitHub"),
        ),
        internal_fallback="Use LPWGS preprocessing, segmentation, and arm-burden summaries when a WisecondorX reference is not available.",
        command_templates=(
            "WisecondorX convert input.bam output.npz",
            "WisecondorX newref reference_input_dir/*.npz reference_output.npz",
            "WisecondorX predict test_input.npz reference_input.npz output_id --bed --plot",
        ),
        references=(
            Reference("WisecondorX GitHub", "https://github.com/CenterForMedicalGeneticsGhent/WisecondorX"),
            Reference("WisecondorX paper", "https://pmc.ncbi.nlm.nih.gov/articles/PMC6393301/"),
        ),
        notes=("Do not treat WisecondorX output as tumor fraction; use ichorCNA for tumor-fraction-oriented ULP-WGS work.",),
        tags=("cnv", "copy number", "wisecondor", "wisecondorx", "shallow wgs", "lpwgs", "ulpwgs", "cfDNA"),
    ),
    MethodSpec(
        key="hmmcopy_readcount_cnv_preprocessing",
        title="HMMcopy readcount correction for CNV preprocessing",
        signal_family="copy number variation",
        modality="WGS readcount windows",
        maturity="mature_supporting_external",
        summary="Bioconductor package for GC and mappability bias correction of readcounts in fixed windows before copy-number analysis.",
        use_when="Use as a supporting route when the user needs corrected bins/readcounts for ichorCNA-like or custom low-pass WGS CNV workflows.",
        input_requirements=("windowed readcounts", "GC and mappability tracks", "R/Bioconductor environment"),
        output_expectations=("GC/mappability-corrected readcount tables", "copy-number-ready windows", "QC plots"),
        requirements=(
            ToolRequirement("Rscript", "executable", "Install R and Bioconductor HMMcopy"),
            ToolRequirement("HMMcopy", "r_package", "BiocManager::install('HMMcopy')"),
        ),
        internal_fallback="Use Liquid Agent's LPWGS preprocessing for lightweight corrected bins and arm-burden summaries.",
        command_templates=(
            "Rscript -e \"library(HMMcopy); packageVersion('HMMcopy')\"",
            "python scripts/preprocess_lpwgs_signal.py --input <input> --output_dir <preprocessed_dir>",
        ),
        references=(
            Reference("HMMcopy Bioconductor", "https://bioconductor.org/packages/release/bioc/html/HMMcopy.html"),
            Reference("ichorCNA GitHub", "https://github.com/broadinstitute/ichorCNA"),
        ),
        notes=("This is a supporting preprocessing method, not a complete tumor-fraction caller by itself.",),
        tags=("cnv", "copy number", "hmmcopy", "readcounter", "gccounter", "mapcounter", "lpwgs", "bias correction"),
    ),
    MethodSpec(
        key="cnvkit_copy_number",
        title="CNVkit copy-number detection",
        signal_family="copy number variation",
        modality="targeted DNA / WES / WGS read-depth CNV",
        maturity="mature_optional_external",
        summary="Python command-line/library toolkit for genome-wide copy-number inference and visualization from high-throughput sequencing.",
        use_when="Use for targeted panels, exomes, or WGS where CNVkit's target/off-target or WGS modes fit the assay design.",
        input_requirements=("BAM files", "reference FASTA", "target/off-target BED or WGS mode", "normal/reference strategy"),
        output_expectations=("cnr/cns tables", "copy-number plots", "segment summaries"),
        requirements=(
            ToolRequirement("cnvkit.py", "executable", "pip install cnvkit or conda install cnvkit"),
            ToolRequirement("cnvlib", "python_module", "pip install cnvkit", optional=True),
        ),
        internal_fallback="Use LPWGS/CNV proxy summaries for broad burden; use CNVkit when assay design needs target/off-target modeling.",
        command_templates=(
            "cnvkit.py batch <tumor.bam> -n <normal.bam> -m wgs -f <reference.fa> --output-dir <out_dir>",
            "python scripts/run_cfdna_raw_signal_analysis_suite.py --cnv_dir <cnv_dir> --output_dir <output_dir>",
        ),
        references=(
            Reference("CNVkit docs", "https://cnvkit.readthedocs.io/"),
            Reference("CNVkit PyPI", "https://pypi.org/project/CNVkit/"),
            Reference("CNVkit paper", "https://pmc.ncbi.nlm.nih.gov/articles/PMC4839673/"),
        ),
        tags=("cnv", "copy number", "targeted", "wes", "wgs", "cnvkit"),
    ),
    MethodSpec(
        key="control_freec_cnv_loh",
        title="Control-FREEC copy-number and LOH calling",
        signal_family="copy number variation",
        modality="WGS / WES / targeted sequencing read depth plus BAF",
        maturity="mature_optional_external",
        summary="Copy-number and allelic-imbalance caller that normalizes, segments, and calls copy-number alterations and LOH from sequencing data.",
        use_when="Use for higher-coverage WGS/WES/targeted liquid-biopsy datasets where BAF/LOH and ploidy-aware copy-number interpretation are needed.",
        input_requirements=("BAM or pileup", "reference FASTA/mappability resources", "matched normal for WES/targeted designs", "FREEC config"),
        output_expectations=("gain/loss/LOH regions", "copy-number profiles", "BAF profiles", "segmented calls"),
        requirements=(
            ToolRequirement("freec", "executable", "Build Control-FREEC from https://github.com/BoevaLab/FREEC or install a packaged build if available"),
        ),
        internal_fallback="Use CNVkit for target/exome-style CNV if installed, or internal CNV burden summaries for first-pass review.",
        command_templates=(
            "freec -conf <freec_config.txt> -sample <sample.bam> -control <control.bam>",
            "python scripts/run_cfdna_raw_signal_analysis_suite.py --cnv_dir <cnv_dir> --output_dir <output_dir>",
        ),
        references=(
            Reference("Control-FREEC GitHub", "https://github.com/BoevaLab/FREEC"),
            Reference("Control-FREEC paper", "https://pubmed.ncbi.nlm.nih.gov/22155870/"),
        ),
        notes=("For ultra-low-pass cfDNA tumor fraction, ichorCNA remains the more specific first recommendation.",),
        tags=("cnv", "copy number", "freec", "control-freec", "loh", "baf", "wgs", "wes", "targeted"),
    ),
    MethodSpec(
        key="copywriter_offtarget_cnv",
        title="CopywriteR off-target copy-number profiling",
        signal_family="copy number variation",
        modality="targeted sequencing / exome off-target reads",
        maturity="mature_legacy_optional_external",
        summary="R/Bioconductor-era method that extracts genome-wide copy-number profiles from off-target reads in targeted, exome, ChIP-seq, or similar enrichment data.",
        use_when="Use when a liquid-biopsy targeted panel or exome has enough off-target reads and the user needs a broad CNV screen without dedicated LPWGS.",
        input_requirements=("BAM files", "target/peak intervals to exclude", "genome build and bin resources", "R/Bioconductor-compatible environment"),
        output_expectations=("off-target read-count bins", "copy-number profiles", "segmented CNA summaries"),
        requirements=(
            ToolRequirement("Rscript", "executable", "Install R and an archived-compatible CopywriteR environment"),
            ToolRequirement("CopywriteR", "r_package", "Install CopywriteR from Bioconductor archive or GitHub/PeeperLab instructions"),
        ),
        internal_fallback=(
            "Use CNVkit/PureCN/FACETS when the assay fits, or run Liquid Agent's internal "
            "CopywriteR-like CNV proxy for first-pass off-target/bin-count screening when the archived "
            "Bioconductor dependency stack is impractical."
        ),
        command_templates=(
            "Rscript -e \"library(CopywriteR); packageVersion('CopywriteR')\"",
            "liquid-agent copywriter-proxy --input <interval_or_bin_dir> --output-dir <output_dir> --exclude-regions <targets_or_peaks.bed>",
        ),
        references=(
            Reference("CopywriteR paper", "https://genomebiology.biomedcentral.com/articles/10.1186/s13059-015-0617-1"),
            Reference("CopywriteR GitHub", "https://github.com/PeeperLab/CopywriteR"),
        ),
        notes=(
            "Useful conceptually, but archived dependency compatibility means CNVkit/PureCN/FACETS may be easier for modern targeted panels.",
            "Liquid Agent includes a conservative Python compatibility proxy for first-pass bin-count CNV screening; it is not a full CopywriteR port.",
        ),
        tags=("copywriter", "copywriter", "copy number", "cnv", "off-target", "targeted", "wes", "panel"),
    ),
    MethodSpec(
        key="facets_allele_specific_cnv",
        title="FACETS / facetsSuite allele-specific CNV",
        signal_family="copy number variation",
        modality="paired tumor-normal WGS/WES/targeted DNA sequencing",
        maturity="mature_optional_external",
        summary="Allele-specific copy-number framework for paired tumor-normal sequencing, with facetsSuite wrappers for execution and post-hoc summaries.",
        use_when="Use for higher-coverage ctDNA/panel/exome designs when allele-specific CNV, purity, ploidy, and loss-of-heterozygosity interpretation are required.",
        input_requirements=("tumor-normal SNP pileup", "matched normal or validated normal strategy", "R environment", "snp-pileup executable"),
        output_expectations=("allele-specific segments", "purity/ploidy estimates", "LOH and copy-number profile plots"),
        requirements=(
            ToolRequirement("Rscript", "executable", "Install R plus FACETS/facetsSuite"),
            ToolRequirement("facetsSuite", "r_package", "devtools::install_github('mskcc/facets-suite')"),
            ToolRequirement("snp-pileup", "executable", "Install FACETS snp-pileup or use the facetsSuite Docker image", optional=True),
        ),
        internal_fallback="Use Control-FREEC/CNVkit-style guidance or internal CNV burden summaries when matched-normal allele-specific inputs are unavailable.",
        command_templates=(
            "Rscript -e \"library(facetsSuite); packageVersion('facetsSuite')\"",
            "# Generate SNP pileups, then run facetsSuite::run_facets or wrapper scripts per repository instructions.",
        ),
        references=(
            Reference("facetsSuite GitHub", "https://github.com/mskcc/facets-suite"),
            Reference("FACETS paper", "https://pmc.ncbi.nlm.nih.gov/articles/PMC5027494/"),
        ),
        notes=("Not a first choice for ultra-low-pass cfDNA; it expects allele-aware tumor-normal style inputs.",),
        tags=("facets", "facets-suite", "copy number", "cnv", "allele-specific", "loh", "purity", "ploidy", "targeted", "wes"),
    ),
    MethodSpec(
        key="purecn_targeted_copy_number",
        title="PureCN targeted-panel copy number and purity",
        signal_family="copy number variation",
        modality="targeted short-read DNA sequencing / WES",
        maturity="mature_optional_external",
        summary="Bioconductor package for copy-number calling, purity/ploidy modeling, LOH, and SNV classification from targeted or exome short-read sequencing.",
        use_when="Use for targeted ctDNA or WES-style inputs when panel design, off-target coverage, and variant information need joint copy-number interpretation.",
        input_requirements=("BAM files", "coverage intervals", "matched normal or normal database when possible", "VCF optional but useful", "R/Bioconductor environment"),
        output_expectations=("copy-number segments", "purity/ploidy model", "LOH calls", "SNV classification support"),
        requirements=(
            ToolRequirement("Rscript", "executable", "Install R and Bioconductor PureCN"),
            ToolRequirement("PureCN", "r_package", "BiocManager::install('PureCN')"),
        ),
        internal_fallback="Use CNVkit for simpler targeted CNV output or internal CNV burden summaries when PureCN resources are not configured.",
        command_templates=(
            "Rscript -e \"library(PureCN); packageVersion('PureCN')\"",
            "# Run PureCN after interval coverage and normalDB resources are prepared per package documentation.",
        ),
        references=(
            Reference("PureCN Bioconductor", "https://www.bioconductor.org/packages/release/bioc/html/PureCN.html"),
            Reference("PureCN GitHub mirror", "https://github.com/bioc/PureCN"),
        ),
        notes=("Useful for targeted panels; for low-pass WGS tumor fraction, ichorCNA remains more assay-specific.",),
        tags=("purecn", "copy number", "cnv", "targeted", "wes", "loh", "purity", "ploidy", "ctdna"),
    ),
    MethodSpec(
        key="bayescnv_targeted_panel_cnv",
        title="BayesCNV targeted cfDNA copy-number model",
        signal_family="copy number variation",
        modality="targeted cfDNA panel copy-number amplification detection",
        maturity="research_watchlist_external",
        summary="Bayesian copy-number model designed for sensitive somatic amplification detection in cfDNA targeted-panel settings with low tumor content.",
        use_when="Use as a research comparison when a targeted panel is the main assay and standard CNV callers underperform at low tumor fraction.",
        input_requirements=("targeted-panel coverage/features in BayesCNV format", "Python/JAX environment", "panel-specific validation data"),
        output_expectations=("Bayesian CNV/amplification calls", "posterior-style model outputs", "performance summaries"),
        requirements=(
            ToolRequirement("jax", "python_module", "pip install jax jaxlib numpyro"),
            ToolRequirement("numpyro", "python_module", "pip install numpyro", optional=True),
            ToolRequirement("BayesCNV code", "manual_resource", "Clone https://github.com/Pillar-Biosciences-Inc/BayesCNV and install from source"),
        ),
        internal_fallback="Use PureCN/CNVkit/FACETS guidance for mature targeted-panel CNV work; use internal summaries only for broad first-pass burden review.",
        command_templates=(
            "git clone https://github.com/Pillar-Biosciences-Inc/BayesCNV.git",
            "python -m pip install -e BayesCNV",
        ),
        references=(
            Reference("BayesCNV GitHub", "https://github.com/Pillar-Biosciences-Inc/BayesCNV"),
            Reference("BayesCNV paper", "https://www.mdpi.com/2075-4418/16/2/280"),
        ),
        notes=("Very new; require independent validation before treating calls as production results.",),
        tags=("bayescnv", "bayesian", "copy number", "cnv", "targeted", "panel", "amplification", "ctdna"),
    ),
    MethodSpec(
        key="qsea_cfmedip_methylation",
        title="QSEA cfMeDIP/MeDIP methylation enrichment modeling",
        signal_family="methylation",
        modality="MeDIP-seq / cfMeDIP-seq enrichment",
        maturity="mature_optional_external",
        summary="Bioconductor model that transforms MeDIP enrichment counts into methylation-level estimates using CpG density and calibration assumptions.",
        use_when="Use for cfMeDIP/MeDIP enrichment assays when absolute or comparable methylation-level modeling is needed.",
        input_requirements=("aligned enrichment reads", "genome windows", "CpG density/reference data", "optional calibration/control data"),
        output_expectations=("window-level methylation estimates", "differential/enrichment summaries", "QC outputs"),
        requirements=(
            ToolRequirement("Rscript", "executable", "Install R and Bioconductor qsea"),
            ToolRequirement("qsea", "r_package", "BiocManager::install('qsea')"),
        ),
        internal_fallback="Use this project's cfMeDIP/MeDIP epigenomic preprocessing, region_signal_table summaries, and EpiBERT/region-level encoding until QSEA resources are configured.",
        command_templates=(
            "Rscript -e \"library(qsea); packageVersion('qsea')\"",
            "python scripts/preprocess_epigenomic_signal.py --input <input> --signal cfmedip_seq --output_dir <preprocessed_dir>",
        ),
        references=(
            Reference("QSEA paper", "https://pmc.ncbi.nlm.nih.gov/articles/PMC5389680/"),
            Reference("QSEA tutorial", "https://bioconductor.org/packages/release/bioc/vignettes/qsea/inst/doc/qsea_tutorial.html"),
        ),
        tags=("methylation", "cfmedip", "medip", "qsea", "enrichment"),
    ),
    MethodSpec(
        key="medips_cfmedip_qc",
        title="MEDIPS cfMeDIP/MeDIP QC and enrichment analysis",
        signal_family="methylation",
        modality="MeDIP-seq / cfMeDIP-seq enrichment",
        maturity="mature_optional_external",
        summary="Bioconductor tooling commonly used for enrichment, coverage saturation, CpG coverage, and QC metrics in MeDIP/cfMeDIP workflows.",
        use_when="Use when the immediate need is cfMeDIP/MeDIP assay QC, CpG enrichment, saturation, and region/window-level enrichment summaries.",
        input_requirements=("BAM files", "reference genome/CpG annotations", "R/Bioconductor environment"),
        output_expectations=("QC metrics", "window count/enrichment summaries", "saturation/CpG coverage outputs"),
        requirements=(
            ToolRequirement("Rscript", "executable", "Install R and Bioconductor MEDIPS"),
            ToolRequirement("MEDIPS", "r_package", "BiocManager::install('MEDIPS')"),
        ),
        internal_fallback="Use epigenomic preprocessing region summaries and scale-aware cfMeDIP routes for a lightweight local QC path.",
        command_templates=(
            "Rscript -e \"library(MEDIPS); packageVersion('MEDIPS')\"",
            "python scripts/preprocess_epigenomic_signal.py --input <input> --signal cfmedip_seq --output_dir <preprocessed_dir>",
        ),
        references=(
            Reference("MEDIPIPE cfMeDIP pipeline paper", "https://pmc.ncbi.nlm.nih.gov/articles/PMC10348834/"),
            Reference("QSEA/MEDIPS context", "https://pmc.ncbi.nlm.nih.gov/articles/PMC5389680/"),
        ),
        tags=("methylation", "cfmedip", "medip", "medips", "qc"),
    ),
    MethodSpec(
        key="bismark_bisulfite_methylation",
        title="Bismark bisulfite methylation alignment/calling",
        signal_family="methylation",
        modality="WGBS / RRBS / bisulfite sequencing",
        maturity="mature_optional_external",
        summary="Established bisulfite-seq aligner and methylation caller for directional and non-directional bisulfite libraries.",
        use_when="Use for bisulfite-treated cfDNA or blood DNA methylation sequencing starting from FASTQ/BAM-compatible workflows.",
        input_requirements=("FASTQ", "bisulfite-prepared reference genome", "Bowtie2/HISAT2 backend"),
        output_expectations=("aligned BAM", "CpG methylation calls", "coverage/methylation reports"),
        requirements=(
            ToolRequirement("bismark", "executable", "conda install -c bioconda bismark"),
            ToolRequirement("bowtie2", "executable", "conda install -c bioconda bowtie2", optional=True),
        ),
        internal_fallback="No equivalent internal bisulfite caller exists; use region/table summaries only after external methylation calls are generated.",
        command_templates=(
            "bismark --genome <bisulfite_genome_dir> -1 <R1.fastq.gz> -2 <R2.fastq.gz> -o <out_dir>",
            "bismark_methylation_extractor --bedGraph --gzip <aligned.bam>",
        ),
        references=(
            Reference("Bismark paper", "https://pmc.ncbi.nlm.nih.gov/articles/PMC3102221/"),
            Reference("nf-core methylseq", "https://github.com/nf-core/methylseq"),
        ),
        tags=("methylation", "bisulfite", "wgbs", "rrbs", "bismark"),
    ),
    MethodSpec(
        key="methyldackel_extraction",
        title="MethylDackel methylation extraction",
        signal_family="methylation",
        modality="bisulfite/EM-seq methylation extraction",
        maturity="mature_optional_external",
        summary="Universal methylation extractor from coordinate-sorted BS-seq/EM-seq BAM/CRAM alignments.",
        use_when="Use when aligned methylation BAM/CRAM already exists and per-base/bedGraph methylation metrics are needed.",
        input_requirements=("coordinate-sorted indexed BAM/CRAM", "reference FASTA"),
        output_expectations=("CpG methylation bedGraph/coverage files", "per-base methylation tables"),
        requirements=(
            ToolRequirement("MethylDackel", "executable", "conda install -c bioconda methyldackel"),
        ),
        internal_fallback="No internal base-resolution methylation extractor exists; summarize exported bedGraph/table outputs after extraction.",
        command_templates=("MethylDackel extract <reference.fa> <aligned.bam>",),
        references=(Reference("MethylDackel GitHub", "https://github.com/dpryan79/MethylDackel"),),
        tags=("methylation", "bisulfite", "em-seq", "methyldackel"),
    ),
    MethodSpec(
        key="nfcore_methylseq_workflow",
        title="nf-core/methylseq workflow",
        signal_family="methylation",
        modality="bisulfite / EM-seq FASTQ-to-report workflow",
        maturity="mature_workflow_optional_external",
        summary="Reproducible Nextflow methylation pipeline using Bismark or bwa-meth plus MethylDackel-style extraction and QC.",
        use_when="Use for production-style FASTQ-to-QC methylation workflows when Nextflow/container execution is acceptable.",
        input_requirements=("FASTQ samplesheet", "reference or igenomes config", "Nextflow plus container runtime"),
        output_expectations=("aligned BAM", "methylation calls", "MultiQC report", "pipeline trace"),
        requirements=(
            ToolRequirement("nextflow", "executable", "Install Nextflow and a container runtime, then run nf-core/methylseq"),
        ),
        internal_fallback="Use Liquid Agent only after methylation call tables or region summaries are available locally.",
        command_templates=("nextflow run nf-core/methylseq -profile docker --input <samplesheet.csv> --outdir <out_dir>",),
        references=(Reference("nf-core/methylseq GitHub", "https://github.com/nf-core/methylseq"),),
        tags=("methylation", "bisulfite", "nextflow", "nf-core", "workflow"),
    ),
    MethodSpec(
        key="finaleme_fragmentation_methylation",
        title="FinaleMe methylation prediction from cfDNA fragmentation",
        signal_family="methylation",
        modality="cfDNA WGS fragmentation-derived methylation",
        maturity="research_optional_external",
        summary="Java program that predicts CpG-level methylation and tissue-of-origin signals from cfDNA WGS fragmentation patterns.",
        use_when="Use when WGS is available but methylation-specific assays are not, and the user explicitly wants fragmentation-derived methylation inference.",
        input_requirements=("cfDNA WGS fragments/BAM-derived features", "CpG/reference resources", "Java runtime", "FinaleMe code/model resources"),
        output_expectations=("predicted CpG methylation levels", "fragment-level methylation estimates", "tissue-of-origin-oriented outputs"),
        requirements=(
            ToolRequirement("java", "executable", "Install Java and download FinaleMe from https://github.com/epifluidlab/FinaleMe"),
            ToolRequirement("FinaleMe code/resources", "manual_resource", "Download FinaleMe code/model resources from https://github.com/epifluidlab/FinaleMe"),
        ),
        internal_fallback="Use direct methylation summaries when methylation data exist; otherwise keep fragmentation-derived methylation as an exploratory external follow-up.",
        command_templates=(
            "java -jar <FinaleMe.jar> --help",
            "# Follow FinaleMe repository instructions for WGS-derived methylation prediction.",
        ),
        references=(
            Reference("FinaleMe GitHub", "https://github.com/epifluidlab/FinaleMe"),
            Reference("FinaleMe paper", "https://pmc.ncbi.nlm.nih.gov/articles/PMC10981715/"),
        ),
        notes=("Do not present predicted methylation as equivalent to measured bisulfite/cfMeDIP methylation.",),
        tags=("methylation", "finaleme", "tissue of origin", "wgs", "cfDNA", "cpg"),
    ),
    MethodSpec(
        key="cftools_methylation_deconvolution",
        title="cfTools methylation deconvolution and cfSort",
        signal_family="methylation",
        modality="cfDNA WGBS / cfMethyl-Seq methylation call outputs",
        maturity="mature_optional_external",
        summary="R/Bioconductor package for cfDNA methylation tissue-of-origin, tumor-burden, CancerDetector, cfDeconvolve, and cfSort analyses.",
        use_when="Use after Bismark-style methylation processing when the user asks for tissue-of-origin, tumor-derived fraction, or methylation deconvolution rather than only DMR/QC outputs.",
        input_requirements=("Bismark-aligned paired-end read outputs", "CpG methylation calls", "marker/reference files", "R/Bioconductor environment"),
        output_expectations=("fragment-level methylation states", "tumor/tissue fractions", "cfSort tissue composition", "deconvolution summaries"),
        requirements=(
            ToolRequirement("Rscript", "executable", "Install R and Bioconductor cfTools"),
            ToolRequirement("cfTools", "r_package", "BiocManager::install('cfTools')"),
        ),
        internal_fallback="Use internal methylation summary tables and metadata-aware review until cfTools-compatible fragment-level methylation inputs are generated.",
        command_templates=(
            "Rscript -e \"library(cfTools); packageVersion('cfTools')\"",
            "# Run cfTools after Bismark methylation extraction creates the required fragment-level inputs.",
        ),
        references=(
            Reference("cfTools Bioconductor", "https://www.bioconductor.org/packages/release/bioc/html/cfTools.html"),
            Reference("cfTools paper", "https://pmc.ncbi.nlm.nih.gov/articles/PMC12124914/"),
            Reference("cfTools GitHub", "https://github.com/jasminezhoulab/cfTools"),
        ),
        notes=("Requires compatible methylation preprocessing; it is not a raw FASTQ aligner.",),
        tags=("methylation", "cftools", "cfsort", "cancerdetector", "cfdeconvolve", "deconvolution", "tissue of origin", "wgbs", "cfmethyl"),
    ),
    MethodSpec(
        key="methylbert_read_level_deconvolution",
        title="MethylBERT read-level methylation Transformer",
        signal_family="methylation",
        modality="read-level WGBS / Dorado-called nanopore methylation patterns",
        maturity="research_optional_external",
        summary="Transformer model for read-level DNA methylation pattern classification, tumor-read identification, and tumor-fraction/deconvolution-style analysis.",
        use_when="Use when methylation calls preserve read-level patterns and the user asks for Transformer-based tumor deconvolution or read-level methylome representation learning.",
        input_requirements=("BAM or derived read-level methylation table", "DMR/marker regions", "reference genome", "MethylBERT-compatible preprocessing", "GPU recommended for fine-tuning"),
        output_expectations=("read-level classifications", "tumor fraction estimates", "fine-tuned model/checkpoint outputs", "deconvolution result tables"),
        requirements=(
            ToolRequirement("methylbert", "executable", "pip install methylbert in a Python 3.11 environment"),
            ToolRequirement("methylbert", "python_module", "pip install methylbert", optional=True),
        ),
        internal_fallback="Use Bismark/MethylDackel/cfTools-style summaries first; use MethylBERT only when read-level inputs and validation design are compatible.",
        command_templates=(
            "methylbert --help",
            "methylbert deconvolute -i <methylbert_input.txt> -m <model_dir> -o <output_dir>",
        ),
        references=(
            Reference("MethylBERT GitHub", "https://github.com/CompEpigen/methylbert"),
            Reference("MethylBERT paper", "https://pmc.ncbi.nlm.nih.gov/articles/PMC11742067/"),
        ),
        notes=("Strong modern Transformer candidate, but not a drop-in replacement for methylation calling or assay QC.",),
        tags=("methylation", "methylbert", "transformer", "bert", "read-level", "deconvolution", "tumor fraction", "wgbs", "dorado", "nanopore"),
    ),
    MethodSpec(
        key="cfdecon_deep_methylation_deconvolution",
        title="cfDecon deep methylation deconvolution",
        signal_family="methylation",
        modality="read-level cfDNA methylation deconvolution",
        maturity="research_optional_external",
        summary="Deep-learning cfDNA deconvolution framework using a multichannel autoencoder and iterative refinement to estimate cell-type fractions and condition-aware methylation profiles.",
        use_when="Use when the question is cell-type composition from cfDNA methylation and the user accepts a newer deep-learning research method rather than a conservative standalone deconvolution baseline.",
        input_requirements=("cfDNA methylation reads or method-specific feature tables", "reference methylation profiles", "Python/deep-learning environment"),
        output_expectations=("cell-type fraction estimates", "condition-aware methylation profile outputs", "simulation/validation summaries"),
        requirements=(
            ToolRequirement("cfDecon code/resources", "manual_resource", "Clone https://github.com/Susanxuan/cfDecon and follow project instructions"),
        ),
        internal_fallback="Use cfTools, CelFEER, UXM, MethAtlas, or internal methylation summaries when a more established executable route is preferred.",
        command_templates=("# Follow cfDecon repository instructions after preparing compatible methylation and reference inputs.",),
        references=(
            Reference("cfDecon preprint overview", "https://sciety.org/articles/activity/10.1101/2025.02.11.637663"),
            Reference("cfDecon GitHub", "https://github.com/Susanxuan/cfDecon"),
        ),
        notes=("Promising and recent; present as research-ready, not yet the conservative default.",),
        tags=("methylation", "cfdecon", "deep learning", "autoencoder", "deconvolution", "cell type", "cfDNA"),
    ),
    MethodSpec(
        key="celfie_ish_haplotype_deconvolution",
        title="CelFiE-ISH single-molecule haplotype deconvolution",
        signal_family="methylation",
        modality="single-molecule/read-haplotype WGBS methylation",
        maturity="validated_research_external",
        summary="Probabilistic model extending CelFiE to use within-read methylation haplotype information for multi-cell-type deconvolution and rare-cell-type sensitivity.",
        use_when="Use when reads span multiple CpGs and within-read haplotype structure is expected to improve cfDNA cell-type deconvolution.",
        input_requirements=("read-level WGBS methylation haplotypes", "reference methylation atlas", "CelFiE-ISH code/resources"),
        output_expectations=("cell-type fraction estimates", "rare cell-type detection metrics", "model diagnostics"),
        requirements=(
            ToolRequirement("CelFiE-ISH code/resources", "manual_resource", "Follow code availability instructions from the CelFiE-ISH publication"),
        ),
        internal_fallback="Use CelFEER/UXM/MethAtlas/cfTools or internal methylation summaries if haplotype-aware inputs are unavailable.",
        command_templates=("# Prepare single-molecule methylation haplotypes and follow CelFiE-ISH publication code instructions.",),
        references=(Reference("CelFiE-ISH paper", "https://genomebiology.biomedcentral.com/articles/10.1186/s13059-024-03275-x"),),
        notes=("Requires read-level haplotype information; not suitable for summarized methylation arrays or coarse region tables.",),
        tags=("methylation", "celfie-ish", "celfie", "haplotype", "single-molecule", "deconvolution", "cell type", "wgbs"),
    ),
    MethodSpec(
        key="celfeer_read_level_deconvolution",
        title="CelFEER read-level methylation deconvolution",
        signal_family="methylation",
        modality="read-level cfDNA WGBS methylation",
        maturity="validated_research_external",
        summary="Read-level adaptation of CelFiE for cfDNA methylation deconvolution, highlighted in systematic benchmark studies as a top-performing default under multiple simulated scenarios.",
        use_when="Use for WGBS/cfDNA methylation deconvolution when read-level methylation information and a reference atlas are available.",
        input_requirements=("read-level methylation ratios", "marker regions", "reference methylation atlas", "Python/R dependencies from repository"),
        output_expectations=("cell-type proportion estimates", "marker-region outputs", "benchmark-compatible deconvolution tables"),
        requirements=(
            ToolRequirement("CelFEER code/resources", "manual_resource", "Clone https://github.com/pi-zz-a/CelFEER and prepare marker/reference resources"),
        ),
        internal_fallback="Use cfTools or internal methylation summaries when CelFEER-format inputs and reference markers are unavailable.",
        command_templates=(
            "git clone https://github.com/pi-zz-a/CelFEER.git",
            "# Run CelFEER scripts after preparing read-level methylation and marker-region inputs.",
        ),
        references=(
            Reference("CelFEER GitHub", "https://github.com/pi-zz-a/CelFEER"),
            Reference("Methylation deconvolution benchmark", "https://genomebiology.biomedcentral.com/articles/10.1186/s13059-024-03456-8"),
        ),
        notes=("Good advanced deconvolution candidate, but still requires compatible preprocessing and atlas resources.",),
        tags=("methylation", "celfeer", "celfie", "read-level", "deconvolution", "cell type", "wgbs", "benchmark"),
    ),
    MethodSpec(
        key="uxm_fragment_level_deconvolution",
        title="UXM fragment-level methylation deconvolution",
        signal_family="methylation",
        modality="fragment-level cfDNA methylation sequencing",
        maturity="validated_research_external",
        summary="Reference-based deconvolution method using the percentage of unmethylated fragments across marker regions, with strong benchmark performance especially in constrained cfDNA-like mixtures.",
        use_when="Use when fragment-level methylation states can be produced and sequencing depth/reference atlas completeness make UXM appropriate.",
        input_requirements=("fragment-level methylation states", "wgbstools", "reference atlas/marker regions", "Python environment"),
        output_expectations=("cell-type fractions", "unmethylated-fragment marker matrix", "deconvolution summaries"),
        requirements=(
            ToolRequirement("wgbstools", "executable", "Install wgbstools per UXM instructions"),
            ToolRequirement("UXM code/resources", "manual_resource", "Clone https://github.com/nloyfer/UXM_deconv and prepare reference resources"),
        ),
        internal_fallback="Use cfTools/cfSort or internal methylation summaries until fragment-level methylation inputs are prepared.",
        command_templates=(
            "git clone https://github.com/nloyfer/UXM_deconv.git",
            "export PATH=$PATH:<UXM_deconv_dir>",
        ),
        references=(
            Reference("UXM GitHub", "https://github.com/nloyfer/UXM_deconv"),
            Reference("Methylation deconvolution benchmark", "https://genomebiology.biomedcentral.com/articles/10.1186/s13059-024-03456-8"),
        ),
        notes=("Benchmark-supported, but all deconvolution methods degrade with low depth and incomplete references.",),
        tags=("methylation", "uxm", "fragment-level", "unmethylated fragments", "deconvolution", "cell type", "wgbs", "wgbstools"),
    ),
    MethodSpec(
        key="methatlas_tissue_deconvolution",
        title="MethAtlas tissue-origin methylation deconvolution",
        signal_family="methylation",
        modality="WGBS/array-style methylation ratio deconvolution",
        maturity="validated_research_external",
        summary="Reference-atlas deconvolution route based on cell-type-specific methylation ratios and NNLS-style mixture fitting.",
        use_when="Use when a stable atlas-based baseline is preferred, especially when fast execution and interpretable marker ratios are more important than read-level modeling.",
        input_requirements=("methylation ratio matrix", "MethAtlas reference atlas", "Python/R-compatible environment"),
        output_expectations=("tissue/cell-type fractions", "atlas-aligned marker tables", "baseline deconvolution outputs"),
        requirements=(
            ToolRequirement("MethAtlas code/resources", "manual_resource", "Clone https://github.com/nloyfer/meth_atlas and use bundled/compatible atlas resources"),
        ),
        internal_fallback="Use cfTools/cfSort or internal methylation summary tables when MethAtlas atlas alignment is not prepared.",
        command_templates=(
            "git clone https://github.com/nloyfer/meth_atlas.git",
            "python <meth_atlas>/deconvolve.py --help",
        ),
        references=(
            Reference("MethAtlas GitHub", "https://github.com/nloyfer/meth_atlas"),
            Reference("Methylation deconvolution benchmark", "https://genomebiology.biomedcentral.com/articles/10.1186/s13059-024-03456-8"),
        ),
        notes=("Fast and interpretable baseline; not always the highest-accuracy method in recent benchmarks.",),
        tags=("methylation", "methatlas", "meth_atlas", "atlas", "tissue of origin", "deconvolution", "nnls", "wgbs"),
    ),
    MethodSpec(
        key="cfnome_tissue_and_nucleosome_workflow",
        title="cfNOMe methylation and nucleosome toolkit",
        signal_family="methylation",
        modality="cfNOMe / NOMe-style methylation plus nucleosome occupancy",
        maturity="validated_research_external",
        summary="Toolkit for cfDNA tissue-of-origin deconvolution with NOMe-style methylation and nucleosome occupancy analysis.",
        use_when="Use when the assay is cfNOMe/NOMe-like or when the user specifically asks to combine methylation deconvolution with nucleosome occupancy information.",
        input_requirements=("cfNOMe/NOMe-compatible methylation outputs", "reference markers", "toolkit-specific scripts/resources"),
        output_expectations=("tissue-of-origin fractions", "nucleosome occupancy summaries", "methylation deconvolution outputs"),
        requirements=(
            ToolRequirement("cfNOMe code/resources", "manual_resource", "Clone https://github.com/FlorianErger/cfNOMe and prepare assay-specific resources"),
        ),
        internal_fallback="Use internal methylation and fragmentomics summaries separately when cfNOMe-compatible inputs are unavailable.",
        command_templates=("git clone https://github.com/FlorianErger/cfNOMe.git",),
        references=(
            Reference("cfNOMe GitHub", "https://github.com/FlorianErger/cfNOMe"),
            Reference("cfNOMe paper", "https://genomemedicine.biomedcentral.com/articles/10.1186/s13073-020-00750-5"),
            Reference("Methylation deconvolution benchmark", "https://genomebiology.biomedcentral.com/articles/10.1186/s13059-024-03456-8"),
        ),
        notes=("Use only when assay chemistry and input files really match NOMe/cfNOMe assumptions.",),
        tags=("methylation", "cfnome", "nome", "nucleosome", "occupancy", "deconvolution", "tissue of origin"),
    ),
    MethodSpec(
        key="metdecode_multicancer_deconvolution",
        title="MetDecode multicancer methylation deconvolution",
        signal_family="methylation",
        modality="cfDNA methylation marker-region deconvolution",
        maturity="research_optional_external",
        summary="Python package for reference-based methylation deconvolution of cfDNA for non-invasive multi-cancer typing.",
        use_when="Use when the user asks for methylation-based tissue/cancer typing and can prepare MetDecode-compatible marker-region methylated/total CpG count inputs.",
        input_requirements=("marker-region methylated CpG counts", "total CpG counts", "reference panel", "Python 3.11 environment"),
        output_expectations=("cell/tissue/cancer-type proportion estimates", "deconvolution tables", "simulation outputs when requested"),
        requirements=(
            ToolRequirement("metdecode", "python_module", "Install MetDecode from https://github.com/JorisVermeeschLab/MetDecode"),
        ),
        internal_fallback="Use cfTools/cfSort, MethAtlas, or internal methylation summaries when MetDecode-compatible marker tables are unavailable.",
        command_templates=(
            "git clone https://github.com/JorisVermeeschLab/MetDecode.git",
            "python -m pip install -r MetDecode/requirements.txt",
        ),
        references=(
            Reference("MetDecode GitHub", "https://github.com/JorisVermeeschLab/MetDecode"),
            Reference("MetDecode preprint", "https://www.medrxiv.org/content/10.1101/2023.12.29.23300371v1"),
        ),
        notes=("Low repository adoption but directly relevant to cfDNA methylation typing; keep as research optional.",),
        tags=("methylation", "metdecode", "deconvolution", "multi-cancer", "tissue of origin", "cfDNA"),
    ),
    MethodSpec(
        key="cpgpt_methylation_foundation_model",
        title="CpGPT methylation foundation model",
        signal_family="methylation",
        modality="methylation beta/value matrices and CpG-context embeddings",
        maturity="research_watchlist_external",
        summary="Foundation model for DNA methylation with published small and large pretrained checkpoints, intended for sample embedding, phenotype prediction, imputation, and methylation reconstruction.",
        use_when="Use as a research feature-embedding or transfer-learning candidate for methylation matrices, not as a default cfDNA methylation caller.",
        input_requirements=("CpGPT-compatible methylation matrix", "model checkpoint", "GPU recommended for fine-tuning"),
        output_expectations=("sample embeddings", "imputed/reconstructed methylation values", "task-specific predictions if fine-tuned model exists"),
        requirements=(
            ToolRequirement("cpgpt", "python_module", "Install CpGPT from https://github.com/lucascamillomd/CpGPT", optional=True),
            ToolRequirement("CpGPT checkpoints", "manual_resource", "Download CpGPT checkpoints from the project model table"),
        ),
        internal_fallback="Use classical methylation summaries and deconvolution methods until a validated cfDNA-specific CpGPT workflow is configured.",
        command_templates=(
            "git clone https://github.com/lucascamillomd/CpGPT.git",
            "# Use CpGPT tutorials for embedding, imputation, or task-specific prediction after preparing compatible matrices.",
        ),
        references=(
            Reference("CpGPT GitHub", "https://github.com/lucascamillomd/CpGPT"),
            Reference("CpGPT preprint overview", "https://labs.sciety.org/articles/by?article_doi=10.1101%2F2024.10.24.619766"),
        ),
        notes=("Pretrained model sizes include roughly 30MB small and 1.1GB large checkpoints; fine-tuned task weights may vary in availability.",),
        tags=("methylation", "cpgpt", "foundation model", "transformer", "embedding", "imputation", "methylome", "transfer learning"),
    ),
    MethodSpec(
        key="methylgpt_methylome_foundation_model",
        title="MethylGPT methylome foundation model",
        signal_family="methylation",
        modality="human methylation profiles / curated CpG panels",
        maturity="research_watchlist_external",
        summary="Transformer-based foundation model trained on large-scale human methylation profiles to learn methylome representations and support prediction with missing data.",
        use_when="Use as a watchlist method for methylation representation learning or downstream embedding experiments when pretrained resources are available.",
        input_requirements=("MethylGPT-compatible methylation profile", "pretrained code/model resources", "Python/deep-learning environment"),
        output_expectations=("methylation-profile embeddings", "methylation value predictions", "downstream task representations"),
        requirements=(
            ToolRequirement("MethylGPT code/resources", "manual_resource", "Clone https://github.com/albert-ying/MethylGPT and obtain model/data resources"),
        ),
        internal_fallback="Use established methylation deconvolution and summary workflows until a cfDNA-specific MethylGPT route is validated.",
        command_templates=("git clone https://github.com/albert-ying/MethylGPT.git",),
        references=(
            Reference("MethylGPT GitHub", "https://github.com/albert-ying/MethylGPT"),
            Reference("MethylGPT paper", "https://pmc.ncbi.nlm.nih.gov/articles/PMC11580859/"),
        ),
        notes=("Not cfDNA-specific by default; useful to track, but not a production default yet.",),
        tags=("methylation", "methylgpt", "foundation model", "transformer", "methylome", "embedding", "imputation"),
    ),
    MethodSpec(
        key="methformer_methylation_transformer",
        title="MethFormer methylation Transformer",
        signal_family="methylation",
        modality="regional 5mC/5hmC methylation patterns",
        maturity="research_watchlist_external",
        summary="Masked-regression Transformer model for learning local and long-range DNA methylation patterns across genomic regions.",
        use_when="Use as a model watchlist item when the user asks broadly about methylation Transformers and wants representation-learning candidates beyond cfDNA-specific deconvolution tools.",
        input_requirements=("MethFormer-compatible methylation region tensors", "Hugging Face model/resources", "PyTorch/transformers environment"),
        output_expectations=("regional methylation embeddings", "masked-regression predictions", "fine-tuned downstream outputs if trained"),
        requirements=(
            ToolRequirement("transformers", "python_module", "pip install transformers", optional=True),
            ToolRequirement("MethFormer model", "manual_resource", "Review https://huggingface.co/CChahrour/Methformer and download compatible model resources"),
        ),
        internal_fallback="Prefer MethylBERT for read-level cfDNA deconvolution questions and classical methylation methods for routine analysis.",
        command_templates=("# Load MethFormer from Hugging Face only after confirming input tensor format and task compatibility.",),
        references=(Reference("MethFormer Hugging Face", "https://huggingface.co/CChahrour/Methformer"),),
        notes=("Model-page-level evidence is weaker than peer-reviewed cfDNA tools; keep as watchlist.",),
        tags=("methylation", "methformer", "transformer", "foundation model", "5mc", "5hmc", "regional methylation"),
    ),
    MethodSpec(
        key="cfmethylpre_transfer_learning_detection",
        title="cfMethylPre transfer-learning methylation model",
        signal_family="methylation",
        modality="cfDNA methylation profiles plus DNA-language-model sequence embeddings",
        maturity="research_watchlist_external",
        summary="Deep transfer-learning framework for multi-cancer prediction from cfDNA methylation profiles by integrating methylation data with pretrained DNA sequence embeddings.",
        use_when="Use only as a research watchlist option when the user asks about cancer-detection models that combine methylation with DNA-language-model representations.",
        input_requirements=("cfDNA methylation profile", "sequence-derived embeddings", "trained model resources if available", "cohort labels for validation"),
        output_expectations=("multi-cancer prediction scores", "transfer-learning feature representations", "model-evaluation outputs"),
        requirements=(),
        internal_fallback="Use project methylation summaries, deconvolution outputs, and explicit supervised modeling only when a validated local training/evaluation design exists.",
        command_templates=("# No stable project-level command is registered; treat cfMethylPre as literature guidance until code/resources are configured.",),
        references=(Reference("cfMethylPre paper", "https://pmc.ncbi.nlm.nih.gov/articles/PMC12206449/"),),
        notes=("Do not expose as a runnable tool unless code/checkpoints and evaluation data are configured.",),
        tags=("methylation", "cfmethylpre", "transfer learning", "dna language model", "cancer detection", "deep learning"),
    ),
    MethodSpec(
        key="dorado_modkit_nanopore_methylation",
        title="Dorado + modkit nanopore cfDNA methylation route",
        signal_family="methylation",
        modality="Oxford Nanopore cfDNA modified-base calling",
        maturity="mature_optional_external",
        summary="Oxford Nanopore route using Dorado modified-base calling followed by alignment and modkit methylation-coordinate extraction/adjustment.",
        use_when="Use for nanopore cfDNA methylation datasets with POD5/FAST5/raw read inputs or modified-base BAMs.",
        input_requirements=("POD5/FAST5 or modified-base BAM", "Dorado model compatible with chemistry", "reference genome", "minimap2 and modkit"),
        output_expectations=("modified-base BAM", "methylation BED/table outputs", "read-end methylation adjustment outputs", "QC-ready methylation calls"),
        requirements=(
            ToolRequirement("dorado", "executable", "Install Oxford Nanopore Dorado"),
            ToolRequirement("modkit", "executable", "Install modkit from Oxford Nanopore"),
            ToolRequirement("minimap2", "executable", "conda install -c bioconda minimap2", optional=True),
        ),
        internal_fallback="If modified-base tables already exist, Liquid Agent can summarize them; raw nanopore basecalling remains external.",
        command_templates=(
            "dorado basecaller <model> <pod5_dir> --modified-bases 5mCG_5hmCG > calls.bam",
            "modkit pileup <mod_bam> <methylation.bed>",
        ),
        references=(
            Reference("Oxford Nanopore cfDNA methylation protocol note", "https://nanoporetech.com/document/requirements/cfDNA-methyl-profile"),
            Reference("Dorado GitHub", "https://github.com/nanoporetech/dorado"),
            Reference("modkit GitHub", "https://github.com/nanoporetech/modkit"),
        ),
        notes=("Use chemistry/model-specific ONT guidance; do not mix nanopore modified-base calls with bisulfite calls without explicit normalization.",),
        tags=("methylation", "nanopore", "dorado", "modkit", "5mc", "5hmc", "modified bases", "cfDNA"),
    ),
    MethodSpec(
        key="fgbio_umi_consensus",
        title="fgbio UMI consensus preprocessing",
        signal_family="ctDNA variants",
        modality="UMI-tagged targeted sequencing",
        maturity="mature_optional_external",
        summary="Consensus-read construction for UMI-tagged libraries before low-VAF ctDNA variant calling.",
        use_when="Use for targeted ctDNA panels with UMIs before Mutect2/LoFreq/VarDict or vendor-like variant calling.",
        input_requirements=("UMI-tagged BAM/FASTQ", "known UMI layout", "reference FASTA"),
        output_expectations=("single/duplex consensus BAM", "family-size metrics", "error-suppressed reads"),
        requirements=(ToolRequirement("fgbio", "executable", "conda install -c bioconda fgbio"),),
        internal_fallback="Use variant-table preprocessing only after a caller or upstream pipeline has produced VCF/MAF/tabular variants.",
        command_templates=(
            "fgbio GroupReadsByUmi -i <input.bam> -o <grouped.bam> -s adjacency",
            "fgbio CallMolecularConsensusReads -i <grouped.bam> -o <consensus.bam>",
        ),
        references=(
            Reference("cfDNA UMI caller benchmark", "https://pmc.ncbi.nlm.nih.gov/articles/PMC11370058/"),
            Reference("Somatic variant callers review", "https://pmc.ncbi.nlm.nih.gov/articles/PMC5852328/"),
        ),
        tags=("ctdna", "variant", "umi", "fgbio", "low vaf", "consensus"),
    ),
    MethodSpec(
        key="mutect2_lofreq_vardict_low_vaf",
        title="Low-VAF ctDNA variant calling stack",
        signal_family="ctDNA variants",
        modality="targeted / WES / cfDNA sequencing",
        maturity="mature_optional_external",
        summary="Common open-source low-frequency variant callers and filters, usually after UMI or high-depth preprocessing when available.",
        use_when="Use for SNV/indel calling from ctDNA BAMs when VCFs do not already exist and assay-specific validation is planned.",
        input_requirements=("BAM/CRAM", "reference FASTA", "panel/target BED or genome intervals", "matched normal or PoN when possible"),
        output_expectations=("VCF", "filtered variants", "VAF table", "QC metrics"),
        requirements=(
            ToolRequirement("gatk", "executable", "Install GATK for Mutect2"),
            ToolRequirement("lofreq", "executable", "conda install -c bioconda lofreq", optional=True),
            ToolRequirement("vardict-java", "executable", "conda install -c bioconda vardict-java", optional=True),
        ),
        internal_fallback="Use preprocess_variant_signal.py and run_cfdna_raw_signal_analysis_suite once VCF/MAF/variant tables exist.",
        command_templates=(
            "gatk Mutect2 -R <reference.fa> -I <tumor.bam> -I <normal.bam> -O <calls.vcf.gz>",
            "python scripts/preprocess_variant_signal.py --input <vcf_or_table> --output_dir <preprocessed_dir>",
        ),
        references=(
            Reference("cfDNA low-frequency caller benchmark", "https://pmc.ncbi.nlm.nih.gov/articles/PMC11370058/"),
            Reference("Somatic variant caller review", "https://pmc.ncbi.nlm.nih.gov/articles/PMC5852328/"),
            Reference("MobiCT UMI ctDNA workflow", "https://pmc.ncbi.nlm.nih.gov/articles/PMC12770973/"),
        ),
        notes=("The project should not claim clinical variant calls without assay validation and matched-normal/CHIP considerations.",),
        tags=("ctdna", "variant", "vaf", "mutect2", "lofreq", "vardict", "low vaf"),
    ),
    MethodSpec(
        key="cfrna_salmon_star_quantification",
        title="cfRNA quantification with Salmon / STAR-style workflows",
        signal_family="cell-free RNA",
        modality="cfRNA-seq / plasma RNA-seq",
        maturity="mature_optional_external",
        summary="RNA quantification route using fast transcript-level quantification or genome alignment plus gene counts, depending on protocol and reference quality.",
        use_when="Use for plasma/cfRNA sequencing when expression abundance, tissue-of-origin RNA signatures, or gene-level differential summaries are the focus.",
        input_requirements=("FASTQ", "transcriptome or genome reference", "sample metadata"),
        output_expectations=("transcript/gene abundance matrices", "QC summaries", "differential-expression-ready tables"),
        requirements=(
            ToolRequirement("salmon", "executable", "conda install -c bioconda salmon"),
            ToolRequirement("STAR", "executable", "conda install -c bioconda star", optional=True),
            ToolRequirement("featureCounts", "executable", "conda install -c bioconda subread", optional=True),
        ),
        internal_fallback="Liquid Agent currently records cfRNA as method guidance unless count matrices are supplied for generic table analysis.",
        command_templates=(
            "salmon quant -i <salmon_index> -l A -1 <R1.fastq.gz> -2 <R2.fastq.gz> -o <sample_out>",
            "STAR --genomeDir <index> --readFilesIn <R1.fastq.gz> <R2.fastq.gz> --readFilesCommand zcat --outFileNamePrefix <prefix>",
        ),
        references=(
            Reference("cfDNA/cfRNA liquid biopsy review", "https://www.annualreviews.org/content/journals/10.1146/annurev-bioeng-110222-111259"),
            Reference("featureCounts paper", "https://arxiv.org/abs/1305.3347"),
        ),
        tags=("cfrna", "rna", "rna-seq", "salmon", "star", "featurecounts"),
    ),
    MethodSpec(
        key="ev_mirna_srna_profiling",
        title="EV-miRNA / small-RNA profiling",
        signal_family="extracellular vesicle RNA / small RNA",
        modality="EV-miRNA / plasma small-RNA sequencing",
        maturity="mature_optional_external",
        summary="Small-RNA profiling route using sRNAbench/sRNAtoolbox, miRge, or miRDeep-style quantification and annotation.",
        use_when="Use for extracellular-vesicle or plasma small-RNA datasets where miRNA abundance, reference-normalization, or biomarker panels are the focus.",
        input_requirements=("small-RNA FASTQ", "adapter/UMI trimming strategy", "miRNA/sncRNA reference database"),
        output_expectations=("miRNA count matrix", "QC metrics", "differential-expression-ready table"),
        requirements=(
            ToolRequirement("sRNAbench", "executable", "Install sRNAtoolbox/sRNAbench following project docs", optional=True),
            ToolRequirement("miRge3.0", "python_module", "pip install mirge3", optional=True),
        ),
        internal_fallback="Liquid Agent can advise and summarize supplied count matrices; raw small-RNA FASTQ processing remains external for now.",
        command_templates=(
            "# Run sRNAbench/sRNAtoolbox or miRge3.0 to produce miRNA count matrices, then attach the count table for downstream review.",
        ),
        references=(
            Reference("sRNAbench/sRNAtoolbox update", "https://pmc.ncbi.nlm.nih.gov/articles/PMC9252802/"),
            Reference("EVmiRNA2.0", "https://pmc.ncbi.nlm.nih.gov/articles/PMC12807601/"),
        ),
        tags=("ev", "exosome", "mirna", "small rna", "srna", "plasma rna"),
    ),
    MethodSpec(
        key="ctc_single_cell_rna_workflow",
        title="CTC single-cell RNA workflow guidance",
        signal_family="circulating tumor cells",
        modality="CTC enumeration / CTC scRNA-seq",
        maturity="guidance_external",
        summary="CTC analysis usually depends on platform-specific enumeration or single-cell RNA outputs, then Scanpy/Seurat/CellTypist-style downstream analysis.",
        use_when="Use for CTC count tables, marker expression matrices, or single-cell objects from liquid-biopsy CTC assays.",
        input_requirements=("CTC count/marker table or scRNA matrix/h5ad/rds", "sample metadata", "platform-specific QC outputs"),
        output_expectations=("CTC count trends", "marker summaries", "single-cell clusters/annotations when scRNA data exist"),
        requirements=(
            ToolRequirement("python", "executable", "Use scanpy/celltypist in Python for h5ad-style scRNA outputs", optional=True),
            ToolRequirement("Rscript", "executable", "Use Seurat/CTCeek-style workflows for R objects", optional=True),
        ),
        internal_fallback="Liquid Agent can summarize supplied CTC count/marker tables; image-based CTC detection remains outside current product scope.",
        command_templates=("# Attach CTC count/marker tables or h5ad/RDS outputs; do not send raw image detection into this liquid-biopsy-only agent layer.",),
        references=(
            Reference("CTCeek", "https://singlecell.unife.it/CTCeek/"),
            Reference("singleCellTK overview", "https://camplab.net/sctk/current/index.html"),
        ),
        tags=("ctc", "single cell", "scrna", "celltypist", "scanpy", "seurat"),
    ),
    MethodSpec(
        key="plasma_proteomics_mass_spec",
        title="Plasma / EV proteomics analysis guidance",
        signal_family="proteomics",
        modality="LC-MS/MS plasma or extracellular-vesicle proteomics",
        maturity="guidance_external",
        summary="Mass-spectrometry liquid-biopsy proteomics usually uses DIA-NN, MaxQuant, or OpenMS upstream, then matrix-level biomarker analysis.",
        use_when="Use for protein/peptide abundance matrices or raw MS data from plasma/EV biomarker studies.",
        input_requirements=("mzML/raw vendor files or protein abundance matrices", "sample metadata", "protein annotation database"),
        output_expectations=("protein abundance matrix", "QC summaries", "differential/prognostic biomarker table"),
        requirements=(
            ToolRequirement("OpenMSInfo", "executable", "conda install -c bioconda openms", optional=True),
        ),
        internal_fallback="Liquid Agent can summarize supplied abundance matrices; raw MS processing stays in dedicated proteomics tools.",
        command_templates=("# Use DIA-NN/MaxQuant/OpenMS upstream, then attach protein abundance tables for metadata-aware summaries.",),
        references=(
            Reference("OpenMS", "https://www.openms.org/"),
            Reference("Mass spectrometry liquid biopsy review", "https://www.sciencedirect.com/science/article/pii/S0165993625001591"),
        ),
        tags=("proteomics", "plasma", "ev", "mass spec", "dia-nn", "maxquant", "openms"),
    ),
    MethodSpec(
        key="cfdna_size_deconvolution", title="cfDNA molecular fragment-length decomposition",
        signal_family="cfDNA fragmentomics", modality="Adjacent 1 bp molecular-fragment length histogram",
        maturity="implemented_experimental", summary="CPU Python port of the author's Lorentzian size decomposition, with parameter, curve and objective correspondence on pinned reference histograms.",
        use_when="Use an explicit molecular-length histogram to fit ordinary, width-constrained or author L2 components. This does not calculate DELFI-TF or infer tumour fraction.",
        input_requirements=("Explicit *.method.json histogram contract", "CSV/TSV length_bp and value columns", "Declared cfDNA, bp units, counts/frequency and 1 bp bins"),
        output_expectations=("Component parameters and local standard errors", "Binwise fitted curves and residuals", "Scientific Markdown report and figure", "Input hashes, objective and package provenance"),
        requirements=(ToolRequirement("lmfit", "python_module", "Install the size-deconvolution extra in the agent's Python runtime."),),
        command_templates=("liquid-agent size-deconvolution <input.method.json> --output <new-run-directory>",),
        references=(Reference("Pinned MIT author method", "https://github.com/nrlab-CRUK/cfDNA_size_deconvolution/tree/4222ad723fcd4cc8e9f805ae83ce6677931ade66"),),
        notes=(SIZE_DECONVOLUTION_CONTRACT.interpretation_limits[0],),
        tags=("fragmentomics", "molecular length", "lorentzian", "cauchy", "size deconvolution", "cfDNA"),
        execution_contract=SIZE_DECONVOLUTION_CONTRACT,
    ),
    MethodSpec(
        key="lcms_feature_extraction", title="LC-MS MS1 feature extraction with asari",
        signal_family="plasma metabolomics", modality="Centroid mzML MS1 spectra",
        maturity="implemented_experimental",
        summary="CPU adapter to the original asari 1.18.5 LC extraction/alignment API, retaining unidentified feature tables, traces, acquisition QC and provenance.",
        use_when="Extract descriptive MS1 m/z/retention-time features from explicit compatible centroid mzML injections. This does not convert vendor RAW or identify metabolites.",
        input_requirements=("Explicit *.method.json LC-MS contract", "One polarity, chromatography method and batch", "mzML SHA256, biological/blank/pooled QC roles and injection order"),
        output_expectations=("Full/preferred MS1 feature tables", "TIC/EIC and QC figures/tables", "Alignment failure flags", "Scientific report and input/parameter provenance"),
        requirements=(ToolRequirement("asari", "python_module", "Install the metabolomics extra; the adapter requires asari-metabolomics==1.18.5."),),
        command_templates=("liquid-agent lcms-features <input.method.json> --output <new-run-directory>",),
        references=(Reference("Original asari method", "https://github.com/shuzhao-li/asari"),),
        notes=(LCMS_EXTRACTION_CONTRACT.interpretation_limits[0],
               "MS1 signals are unidentified. Missing controls are reported; no blank filtering, drift correction or supervised feature selection is implied."),
        tags=("metabolomics", "lc-ms", "mzml", "asari", "ms1", "plasma", "serum"),
        execution_contract=LCMS_EXTRACTION_CONTRACT,
    ),
    MethodSpec(
        key="cfrna_peak_calling", title="cfRNA peak analysis (experimental independent core)",
        signal_family="cell-free RNA", modality="Transcript-aligned single-end cfRNA fragments",
        maturity="implemented_experimental",
        summary="Independent CPU interval depth, permutation/background tails, recurrent-region discovery and frozen quantification with declared coordinate and assignment policies.",
        use_when="Inspect explicit transcript-forward single-end cfRNA alignments and matched transcript FASTA/annotation; freeze supervised discovery on training patients only.",
        input_requirements=("Explicit *.method.json alignment contract", "Matched transcript FASTA/reference table", "Library, strand, coordinates, duplicate/multi-map policies and sample roles"),
        output_expectations=("Frozen recurrent regions and sample counts", "Sample peaks and QC figure", "Scientific report, feature freeze and input provenance"),
        requirements=(ToolRequirement("scipy", "python_module", "Install the cfpeak extra; BAM additionally needs pysam."),),
        command_templates=("liquid-agent cfrna-peaks <input.method.json> --output <new-run-directory>",),
        references=(Reference("Audited cfPeak source", "https://github.com/lulab/cfPeak"),),
        notes=CFRNA_PEAK_CONTRACT.interpretation_limits,
        tags=("cfrna", "cfRNA", "cfpeak", "peak", "transcript", "recurrent regions"),
        execution_contract=CFRNA_PEAK_CONTRACT,
    ),
    MethodSpec(
        key="proteomics_feature_statistics", title="Feature-level proteomics statistics (experimental Python subset)",
        signal_family="plasma proteomics", modality="MaxQuant DDA/Spectronaut DIA/OpenSWATH peptide or transition feature tables",
        maturity="implemented_experimental",
        summary="Evidence-scoped Python feature conversion, including a bounded OpenSWATH transition-ID subset, declared missingness, median normalization/polish and named independent/paired/categorical time-course contrasts inspired by MSstats 4.0.1.",
        use_when="Use declared linear feature-level measurements with physical-run and biological-subject identities. This is not upstream spectrum identification or a generic protein matrix differential test.",
        input_requirements=("Explicit *.method.json feature-level contract", "Canonical or selected MaxQuant/Spectronaut/bounded OpenSWATH exports and physical-run annotation", "Explicit missingness/design/scope, linear intensity and named contrasts; numeric Time/unit for time-course"),
        output_expectations=("Normalized features and physical-run protein summaries", "Contrast estimates, SE/DF/CI and per-contrast BH adjustment", "Feature QC figure with run lookup", "Model diagnostics, scientific report and hashes"),
        requirements=(),
        command_templates=("liquid-agent proteomics-statistics <input.method.json> --output <new-run-directory>",),
        references=(Reference("MSstats 4.0.1 source", "https://github.com/Vitek-Lab/MSstats/tree/afa9e582440e4f400953e760d8e7a1e6e0cd7435"),),
        notes=PROTEOMICS_STATISTICS_CONTRACT.interpretation_limits + (
            "Bounded OpenSWATH transition-area conversion is an independent V1 extension, outside the listed original converter comparisons. Source transition IDs are preserved; unknown product charge and score-filtered/missing cells remain NA. No native OSW, TraML reconstruction or spectrum identification.",),
        tags=("proteomics", "plasma", "serum", "msstats", "maxquant", "spectronaut", "openswath", "dda", "dia", "peptide", "feature statistics"),
        execution_contract=PROTEOMICS_STATISTICS_CONTRACT,
    ),
    MethodSpec(
        key="multiomics_factor_model", title="Paired molecular discovery with native MOFA+",
        signal_family="multi-analyte liquid biopsy", modality="Explicitly paired molecular feature matrices",
        maturity="implemented_experimental", summary="Original mofapy2 0.7.5 CPU Gaussian single-group factors, loadings, variance and reconstruction with training-only preprocessing; optional independent V1 frozen held-out factor inference uses the saved training posterior without refitting.",
        use_when="Discover shared/view-specific variation in actually paired QC-reviewed plasma or serum views. Missing views remain missing; factors are not disease mechanisms or probabilities.",
        input_requirements=("Explicit *.method.json view contract", "Actual patient/draw/aliquot join with train/held-out roles", "Declared per-assay QC, batch review and scale/transform"),
        output_expectations=("Training factors, loadings, reconstruction and variance explained", "Convergence/ELBO and missingness audit", "Numeric NPZ model archive, QC figure and scientific report", "Optional frozen Gaussian archive, held-out factors, conditional mean-field variance and observation coverage"),
        requirements=(ToolRequirement("mofapy2", "python_module", "Install multiomics-mofa; the native adapter requires mofapy2==0.7.5."),),
        command_templates=("liquid-agent multiomics <input.method.json> --output <new-run-directory>",),
        references=(Reference("MOFA+", "https://doi.org/10.1186/s13059-020-02015-1"), Reference("mofapy2", "https://github.com/bioFAM/mofapy2")),
        notes=MOFA_CONTRACT.interpretation_limits,
        tags=("multiomics", "multi-omics", "mofa", "paired", "factor", "liquid biopsy"), execution_contract=MOFA_CONTRACT,
    ),
    MethodSpec(
        key="multiomics_supervised_integration", title="Paired molecular integration (experimental DIABLO implementation)",
        signal_family="multi-analyte liquid biopsy", modality="Complete paired molecular matrices and categorical labels",
        maturity="implemented_experimental", summary="Independent block sparse PLS-DA with explicit design/keepX, regression deflation, frozen projections and centroid majority votes; optional training-correlation-weighted votes are independent V1. Source-compatible initialization has scoped V2 correspondence for its tested majority-vote route; the legacy default remains V1.",
        use_when="Analyze complete patient-paired views under explicit supervision; optional parameter/feature tuning stays within patient-group training folds. Votes and distances are not probabilities.",
        input_requirements=("Explicit *.method.json complete-view contract", "Actual patient/draw/aliquot joins and train/held-out roles", "Declared assay QC, training labels, design and keepX"),
        output_expectations=("Selected features, loadings and training components", "Frozen held-out components, votes, distances and confusion", "Optional training-only tuning/selection stability", "Optional training-derived correlation weights and conservative weighted votes", "Pairing/preprocessing audits, QC figure and scientific report"),
        requirements=(ToolRequirement("scipy", "python_module", "Install the multiomics-diablo extra and threadpoolctl."),),
        command_templates=("liquid-agent multiomics <input.method.json> --output <new-run-directory>",),
        references=(Reference("DIABLO", "https://doi.org/10.1093/bioinformatics/bty1054"), Reference("Audited mixOmics source", "https://github.com/mixOmicsTeam/mixOmics")),
        notes=DIABLO_CONTRACT.interpretation_limits,
        tags=("multiomics", "multi-omics", "diablo", "spls-da", "paired", "supervised", "liquid biopsy"), execution_contract=DIABLO_CONTRACT,
    ),
)

_QUERY_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("fragmentomics", ("fragment", "fragmentomics", "delfi", "wps", "nucleosome", "motif", "cleavage", "cfdnapro", "lbfextract", "cfdnapipe", "cfdna-uniflow", "uniflow", "cfdnafe", "cfdnaanalyzer", "emit", "deepfrag", "finaleme", "pfe", "ocf", "片段")),
    ("cnv", ("cnv", "copy number", "copy-number", "cna", "lpwgs", "ulpwgs", "ichor", "qdnaseq", "cnvkit", "wisecondor", "wisecondorx", "hmmcopy", "freec", "control-freec", "readcounter", "copywriter", "facets", "purecn", "bayescnv", "拷贝数")),
    ("low_pass_wgs", ("low-pass", "low pass", "lowpass", "shallow wgs", "shallow-wgs", "ultra-low", "ultra low", "ulp-wgs", "ulp wgs", "lpwgs", "ulpwgs", "wisecondor", "wisecondorx", "ichor", "qdnaseq", "hmmcopy", "uniflow")),
    ("methylation", ("methyl", "methylation", "medip", "cfmedip", "bisulfite", "wgbs", "rrbs", "em-seq", "finaleme", "cftools", "cfsort", "cancerdetector", "cfdeconvolve", "cfdecon", "celfie", "celfie-ish", "celfeer", "uxm", "methatlas", "meth_atlas", "cfnome", "metdecode", "methylbert", "cpgpt", "methylgpt", "methformer", "cfmethylpre", "dorado", "modkit", "nanopore", "cfdnapipe", "甲基化")),
    ("methylation_transformer", ("methylation transformer", "methylation foundation", "methylome foundation", "methylbert", "cpgpt", "methylgpt", "methformer", "cfmethylpre", "dna language model", "foundation model")),
    ("medip_enrichment", ("medip", "cfmedip", "me-dip", "cfme-dip", "methylated dna immunoprecipitation")),
    ("bisulfite_methylation", ("bisulfite", "wgbs", "rrbs", "em-seq", "em seq", "bismark", "methyldackel", "methylseq")),
    ("nanopore_methylation", ("nanopore", "ont", "dorado", "modkit", "pod5", "fast5", "5mc", "5hmc", "modified base")),
    ("variant", ("variant", "mutation", "vaf", "ctdna", "umi", "mutect", "lofreq", "vardict", "变异")),
    ("cfrna", ("cfrna", "rna-seq", "rna seq", "transcript", "salmon", "star", "表达", "转录")),
    ("small_rna", ("mirna", "small rna", "srna", "ev", "exosome", "extracellular vesicle", "外泌体", "小rna")),
    ("ctc", ("ctc", "circulating tumor cell", "single cell", "scrna", "循环肿瘤细胞", "单细胞")),
    ("proteomics", ("proteomics", "protein", "peptide", "mass spec", "lc-ms", "ms/ms", "蛋白")),
    ("methods", ("method", "methods", "tool", "tools", "model", "models", "algorithm", "algorithms", "pipeline", "workflow", "方法", "工具", "模型", "算法")),
)

_DISTINCT_METHOD_ALIASES = (
    "finaletoolkit",
    "delfi",
    "griffin",
    "liquorice",
    "cfdnapro",
    "lbfextract",
    "cfdnapipe",
    "cfdna-uniflow",
    "uniflow",
    "cfdnafe",
    "cfdnaanalyzer",
    "emit",
    "deepfrag",
    "ichorcna",
    "qdnaseq",
    "wisecondorx",
    "wisecondor",
    "hmmcopy",
    "cnvkit",
    "control-freec",
    "freec",
    "copywriter",
    "facets",
    "purecn",
    "bayescnv",
    "qsea",
    "medips",
    "bismark",
    "methyldackel",
    "nf-core",
    "methylseq",
    "finaleme",
    "cftools",
    "cfsort",
    "cancerdetector",
    "cfdeconvolve",
    "methylbert",
    "cfdecon",
    "celfie-ish",
    "celfie",
    "celfeer",
    "uxm",
    "methatlas",
    "meth_atlas",
    "cfnome",
    "metdecode",
    "cpgpt",
    "methylgpt",
    "methformer",
    "cfmethylpre",
    "dorado",
    "modkit",
    "fgbio",
    "mutect2",
    "mutect",
    "lofreq",
    "vardict",
    "salmon",
    "star",
    "featurecounts",
    "srnabench",
    "mirge",
    "openms",
    "dia-nn",
    "maxquant",
)

_HINT_SUFFIXES = {
    "fastq": (".fastq", ".fastq.gz", ".fq", ".fq.gz"),
    "alignment": (".bam", ".cram"),
    "interval": (".bed", ".bed.gz", ".frag.gz"),
    "coverage": (".bedgraph", ".bedgraph.gz", ".wig", ".wig.gz", ".bigwig", ".bw"),
    "variant": (".vcf", ".vcf.gz", ".maf", ".maf.gz", ".maf.tsv", ".maf.tsv.gz"),
    "matrix": (".csv", ".tsv", ".txt", ".parquet", ".pq", ".mtx", ".h5ad", ".rds"),
    "proteomics": (".mzml", ".mzxml", ".raw", ".mgf"),
}


def list_liquid_biopsy_methods() -> list[MethodSpec]:
    return list(_METHODS)


def _command_status(name: str) -> RequirementStatus:
    path = shutil.which(name)
    return RequirementStatus(
        name=name,
        kind="executable",
        available=path is not None,
        detail=path or "not found on PATH",
        install_hint="",
    )


def _python_module_status(name: str) -> RequirementStatus:
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ModuleNotFoundError, ValueError) as exc:
        return RequirementStatus(
            name=name,
            kind="python_module",
            available=False,
            detail=f"not importable: {exc}",
            install_hint="",
        )
    return RequirementStatus(
        name=name,
        kind="python_module",
        available=spec is not None,
        detail="importable" if spec is not None else "not importable",
        install_hint="",
    )


def _r_package_status(name: str) -> RequirementStatus:
    if shutil.which("Rscript") is None:
        return RequirementStatus(name=name, kind="r_package", available=False, detail="Rscript not found", install_hint="")
    try:
        result = subprocess.run(
            ["Rscript", "-e", f"suppressPackageStartupMessages(library({name})); cat(as.character(packageVersion('{name}')))"],
            check=False,
            capture_output=True,
            text=True,
            timeout=4,
        )
    except Exception as exc:
        return RequirementStatus(name=name, kind="r_package", available=False, detail=str(exc), install_hint="")
    available = result.returncode == 0
    detail = result.stdout.strip() if available else (result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "not loadable")
    return RequirementStatus(name=name, kind="r_package", available=available, detail=detail, install_hint="")


def requirement_status(requirement: ToolRequirement) -> RequirementStatus:
    if requirement.kind == "executable":
        if requirement.name == "bowtie2":
            from liquidbiopsy_agent.analysis.target_sequence_task_adapter import native_bowtie2
            executable = native_bowtie2()
            base = RequirementStatus(requirement.name, "executable", executable is not None,
                                     str(executable) if executable else "host Bowtie2 capability unavailable", "")
        else:
            base = _command_status(requirement.name)
    elif requirement.kind == "python_module":
        base = _python_module_status(requirement.name)
    elif requirement.kind == "r_package":
        base = _r_package_status(requirement.name)
    elif requirement.kind == "manual_resource":
        base = RequirementStatus(
            requirement.name,
            requirement.kind,
            False,
            "manual download/configuration required",
            "",
        )
    else:
        base = RequirementStatus(requirement.name, requirement.kind, False, f"unknown requirement kind: {requirement.kind}", "")
    return RequirementStatus(
        name=base.name,
        kind=base.kind,
        available=base.available,
        detail=base.detail,
        install_hint=requirement.install_hint,
        optional=requirement.optional,
    )


def method_requirement_status(method: MethodSpec) -> tuple[RequirementStatus, ...]:
    return tuple(requirement_status(req) for req in method.requirements)


def _safe_iter_files(path: Path, *, max_files: int = 2500) -> list[Path]:
    if not path.exists():
        return []
    if path.is_file():
        return [path]
    out: list[Path] = []
    for item in path.rglob("*"):
        if not item.is_file() or item.name.startswith((".", "._")):
            continue
        out.append(item)
        if len(out) >= max_files:
            break
    return out


def infer_liquid_biopsy_input_hints(input_path: str | Path | None) -> dict[str, Any]:
    if input_path is None:
        return {"file_counts": {}, "name_hints": [], "signal_hints": []}
    try:
        path = resolve_data_path(input_path, path_kind="method advisor input", must_exist=True)
    except Exception:
        path = Path(input_path)
    files = _safe_iter_files(path)
    file_counts = {key: 0 for key in _HINT_SUFFIXES}
    name_hits: set[str] = set()
    signal_hits: set[str] = set()
    for item in files:
        lower = item.name.lower()
        for key, suffixes in _HINT_SUFFIXES.items():
            if lower.endswith(suffixes):
                file_counts[key] += 1
        for group, tokens in _QUERY_GROUPS:
            if any(token in lower for token in tokens if len(token) >= 3):
                name_hits.add(group)
    if file_counts["interval"] or file_counts["alignment"] or file_counts["coverage"]:
        signal_hits.add("fragmentomics")
        signal_hits.add("cnv")
    if file_counts["variant"]:
        signal_hits.add("variant")
    if file_counts["fastq"]:
        signal_hits.add("fastq_raw")
    if file_counts["proteomics"]:
        signal_hits.add("proteomics")
    if any(token in name_hits for token in ("methylation", "fragmentomics", "cnv", "variant", "cfrna", "small_rna", "ctc", "proteomics")):
        signal_hits.update(name_hits)
    return {
        "input_path": str(path),
        "n_files_scanned": len(files),
        "file_counts": {key: value for key, value in file_counts.items() if value},
        "name_hints": sorted(name_hits),
        "signal_hints": sorted(signal_hits),
    }


def _profile_hints(profile: Any | None) -> set[str]:
    hints: set[str] = set()
    if profile is None:
        return hints
    if getattr(profile, "frag_dirs", None):
        hints.add("fragmentomics")
    if getattr(profile, "end_motif_tables", None):
        hints.add("fragmentomics")
    if getattr(profile, "cnv_dirs", None) or getattr(profile, "coverage_inputs", None) or getattr(profile, "preprocessed_bin_dirs", None):
        hints.add("cnv")
    if getattr(profile, "meth_summary_files", None) or getattr(profile, "region_signal_tables", None):
        hints.add("methylation")
    if getattr(profile, "variant_inputs", None):
        hints.add("variant")
    for candidate in getattr(profile, "blood_candidates", []) or []:
        for signal in getattr(candidate, "signal_candidates", []) or []:
            value = str(signal.get("signal") or "").lower()
            if value in {"cfmedip_seq", "medip_seq"}:
                hints.add("methylation")
            if value in {"lpwgs", "ulpwgs"}:
                hints.add("cnv")
            if value in {"ctdna_variant", "variant"}:
                hints.add("variant")
            if value in {"cfchip_seq", "cfmedip_seq", "medip_seq", "lpwgs", "ulpwgs"}:
                hints.add("fragmentomics")
    return hints


def _query_hints(query: str) -> set[str]:
    lowered = str(query or "").lower()
    hits: set[str] = set()
    for group, tokens in _QUERY_GROUPS:
        if any(token in lowered for token in tokens):
            hits.add(group)
    return hits


def _method_group_matches(method: MethodSpec, group: str) -> bool:
    blob = " ".join((method.key, method.title, method.signal_family, method.modality, *method.tags)).lower()
    if group == "methods":
        return True
    if group == "low_pass_wgs":
        return any(token in blob for token in ("low-pass", "low pass", "lowpass", "shallow", "lpwgs", "ulpwgs", "ulp-wgs", "ulp wgs"))
    if group == "medip_enrichment":
        return any(token in blob for token in ("medip", "cfmedip", "enrichment", "qsea", "medips"))
    if group == "bisulfite_methylation":
        return any(token in blob for token in ("bisulfite", "rrbs", "em-seq", "bismark", "methyldackel", "methylseq"))
    if group == "methylation_transformer":
        return any(token in blob for token in ("methylbert", "cpgpt", "methylgpt", "methformer", "cfmethylpre", "transformer", "foundation model", "dna language model"))
    if group == "nanopore_methylation":
        return any(token in blob for token in ("nanopore", "dorado", "modkit", "pod5", "fast5", "modified bases"))
    if group == "small_rna":
        return any(token in blob for token in ("mirna", "small rna", "srna", "extracellular", "ev"))
    return group in blob or any(token in blob for token in group.split("_"))


def _score_method(
    method: MethodSpec,
    *,
    query: str,
    query_groups: set[str],
    profile_groups: set[str],
    input_groups: set[str],
) -> tuple[int, list[str]]:
    score = 0
    reasons: list[str] = []
    lowered_query = str(query or "").lower()
    method_blob = " ".join((method.key, method.title, method.signal_family, method.modality, *method.tags)).lower()
    for alias in _DISTINCT_METHOD_ALIASES:
        if alias in lowered_query and alias in method_blob:
            score += 45
            reasons.append(f"explicitly names `{alias}`")
    for group in query_groups:
        if _method_group_matches(method, group):
            score += 40 if group != "methods" else 6
            reasons.append(f"matches requested topic `{group}`")
    for group in profile_groups:
        if _method_group_matches(method, group):
            score += 24
            reasons.append(f"matches detected profile signal `{group}`")
    for group in input_groups:
        if _method_group_matches(method, group):
            score += 16
            reasons.append(f"matches file/name hint `{group}`")
    if not query_groups and not profile_groups and not input_groups:
        if method.signal_family in {"cfDNA fragmentomics", "copy number variation", "methylation", "ctDNA variants"}:
            score += 5
            reasons.append("core liquid-biopsy method family")
    if method.maturity.startswith("mature"):
        score += 5
    elif method.maturity.startswith("validated"):
        score += 4
    elif method.maturity.startswith("research"):
        score += 1
    return score, reasons


def _explicit_method_aliases(query: str) -> set[str]:
    lowered = str(query or "").lower()
    return {alias for alias in _DISTINCT_METHOD_ALIASES if alias in lowered}


def _primary_query_groups(query_groups: set[str]) -> list[str]:
    secondary = {"methods", "low_pass_wgs", "medip_enrichment", "bisulfite_methylation", "methylation_transformer", "nanopore_methylation"}
    return [group for group, _tokens in _QUERY_GROUPS if group in query_groups and group not in secondary]


def _diversify_method_advice(scored: list[MethodAdvice], *, query_groups: set[str], limit: int | None) -> list[MethodAdvice]:
    if limit is None:
        return scored
    max_items = max(1, int(limit))
    primary_groups = _primary_query_groups(query_groups)
    if len(primary_groups) <= 1 or max_items < len(primary_groups):
        return scored[:max_items]

    selected: list[MethodAdvice] = []
    seen: set[str] = set()
    per_group = 2 if max_items >= len(primary_groups) * 2 else 1
    for group in primary_groups:
        added = 0
        for item in scored:
            if item.method.key in seen:
                continue
            if not _method_group_matches(item.method, group):
                continue
            selected.append(item)
            seen.add(item.method.key)
            added += 1
            if added >= per_group or len(selected) >= max_items:
                break
        if len(selected) >= max_items:
            break

    for item in scored:
        if len(selected) >= max_items:
            break
        if item.method.key in seen:
            continue
        selected.append(item)
        seen.add(item.method.key)
    return selected[:max_items]


def recommend_liquid_biopsy_methods(
    *,
    query: str = "",
    input_path: str | Path | None = None,
    profile: Any | None = None,
    limit: int | None = 12,
) -> dict[str, Any]:
    input_hints_payload = infer_liquid_biopsy_input_hints(input_path)
    query_groups = _query_hints(query)
    profile_groups = _profile_hints(profile)
    input_groups = set(input_hints_payload.get("signal_hints") or []) | set(input_hints_payload.get("name_hints") or [])
    scored: list[MethodAdvice] = []
    for method in _METHODS:
        score, reasons = _score_method(
            method,
            query=query,
            query_groups=query_groups,
            profile_groups=profile_groups,
            input_groups=input_groups,
        )
        if score <= 0:
            continue
        statuses = method_requirement_status(method)
        scored.append(MethodAdvice(method=method, score=score, reasons=tuple(dict.fromkeys(reasons)), requirement_status=statuses))
    scored.sort(key=lambda item: (-item.score, item.method.signal_family, item.method.key))
    if limit is not None:
        if _explicit_method_aliases(query):
            scored = scored[: max(1, int(limit))]
        else:
            scored = _diversify_method_advice(scored, query_groups=query_groups, limit=limit)
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "query": query,
        "input_path": str(input_path) if input_path is not None else None,
        "detected_groups": {
            "query": sorted(query_groups),
            "profile": sorted(profile_groups),
            "input": sorted(input_groups),
        },
        "input_hints": input_hints_payload,
        "methods": [_advice_to_dict(item) for item in scored],
        "internal_defaults": _internal_default_notes(query_groups | profile_groups | input_groups),
    }


def _internal_default_notes(groups: set[str]) -> list[str]:
    notes = []
    if not groups or "fragmentomics" in groups:
        notes.append("Internal fragmentomics fallback: BED cohort pipeline and cfdna_raw_signal_analysis fragment summaries.")
    if not groups or "cnv" in groups:
        notes.append("Internal CNV fallback: LPWGS preprocessing, corrected bins, segmentation, arm burden, and genomewide raw-signal summaries.")
    if not groups or "methylation" in groups:
        notes.append("Internal methylation fallback: cfMeDIP/MeDIP preprocessing, region summaries, and EpiBERT/region-signal encoding where inputs permit.")
    if "variant" in groups:
        notes.append("Internal ctDNA variant fallback: VCF/MAF/table preprocessing, matched-normal overlap filtering, VAF summaries, and longitudinal VAF summaries.")
    if any(group in groups for group in ("cfrna", "small_rna", "ctc", "proteomics")):
        notes.append("Non-cfDNA liquid-biopsy fallback: attach upstream count/abundance/marker matrices for local metadata-aware summaries; raw upstream processing remains external.")
    return notes


def _advice_to_dict(item: MethodAdvice) -> dict[str, Any]:
    method = item.method
    payload = asdict(method)
    payload.pop("execution_contract")
    if method.execution_contract is not None:
        payload["execution_contract"] = method.execution_contract.model_dump(mode="json")
    external_status = None
    try:
        from liquidbiopsy_agent.methods.external_tools import external_tool_status, get_external_tool_spec_for_method

        external_spec = get_external_tool_spec_for_method(method.key)
        if external_spec is not None:
            external_status = asdict(external_tool_status(external_spec.key))
    except Exception:
        external_status = None
    payload["availability"] = item.availability
    payload["score"] = item.score
    payload["reasons"] = list(item.reasons)
    payload["requirement_status"] = [asdict(status) for status in item.requirement_status]
    payload["missing_required"] = [
        status.name for status in item.requirement_status if not status.optional and not status.available
    ]
    if external_status is not None:
        payload["external_tool_status"] = external_status
        payload["external_missing"] = list(external_status.get("missing") or [])
        if external_status.get("ready"):
            payload["availability"] = "external_runtime_ready"
        elif external_status.get("installed"):
            payload["availability"] = (
                "external_runtime_needs_resources"
                if payload.get("external_missing")
                else "external_runtime_installed"
            )
        if external_status.get("installed") and payload.get("missing_required"):
            installed_names = {
                str(check.get("name"))
                for check in external_status.get("checks", [])
                if check.get("available") and check.get("kind") in {"conda_env", "source_dir", "executable", "python_module", "r_package"}
            }
            payload["missing_required"] = [
                name for name in payload["missing_required"] if name not in installed_names
            ]
            if payload["availability"] in {"external_runtime_installed", "external_runtime_needs_resources"}:
                # The external-tools runtime has a more precise separation
                # between installed runtime and data/model/reference resources.
                payload["missing_required"] = []
    payload["references"] = [asdict(ref) for ref in method.references]
    payload["requirements"] = [asdict(req) for req in method.requirements]
    if method.execution_contract is not None:
        # Installed runtime does not establish input, resource or scientific gates.
        payload["availability"] = item.availability
    return payload


def format_method_advice_lines(advice: dict[str, Any], *, max_methods: int = 8) -> list[str]:
    methods = list(advice.get("methods") or [])[:max_methods]
    lines = ["Liquid-biopsy method advice:"]
    groups = advice.get("detected_groups") or {}
    detected = sorted(set(groups.get("query") or []) | set(groups.get("profile") or []) | set(groups.get("input") or []))
    lines.append(f"Detected focus: {', '.join(detected) if detected else 'general liquid-biopsy methods'}")
    if not methods:
        lines.append("No method recommendation could be matched. Attach a dataset or ask about a signal family such as fragmentomics, CNV, methylation, ctDNA variants, cfRNA, EV-miRNA, CTC, or proteomics.")
        return lines
    for method in methods:
        lines.append(
            f"- {method['title']} [{method['availability']}]: {method['summary']}"
        )
        if method.get("missing_required"):
            lines.append(f"  missing: {', '.join(method['missing_required'])}")
        external_missing = [
            item for item in method.get("external_missing", [])
            if item not in set(method.get("missing_required") or [])
        ]
        if external_missing:
            lines.append(f"  external missing: {', '.join(external_missing[:6])}")
        external_status = method.get("external_tool_status") or {}
        if external_status.get("cannot_auto_install_reason"):
            lines.append(f"  install limit: {external_status['cannot_auto_install_reason']}")
        if external_status.get("reimplementation_candidate"):
            lines.append("  reimplementation candidate: yes; prefer an internal proxy or safer modern tool route before asking users to debug the legacy install.")
        if external_status.get("compatibility_proxy_cli"):
            lines.append(f"  internal proxy: {external_status['compatibility_proxy_cli']}")
        fallback = method.get("internal_fallback")
        if fallback:
            lines.append(f"  fallback: {fallback}")
    defaults = advice.get("internal_defaults") or []
    if defaults:
        lines.append("Internal safe defaults:")
        lines.extend(f"- {line}" for line in defaults[:5])
    return lines


def write_method_advice_report(
    *,
    output_dir: str | Path,
    query: str = "",
    input_path: str | Path | None = None,
    profile: Any | None = None,
    limit: int | None = 16,
) -> dict[str, Any]:
    out_dir = resolve_data_path(output_dir, path_kind="method advice output directory", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    advice = recommend_liquid_biopsy_methods(query=query, input_path=input_path, profile=profile, limit=limit)
    json_path = out_dir / "liquid_biopsy_method_advice.json"
    md_path = out_dir / "liquid_biopsy_method_advice.md"
    json_path.write_text(json.dumps(advice, ensure_ascii=False, indent=2), encoding="utf-8")
    md_lines = [
        _method_advice_markdown(advice).rstrip(),
        "",
        "## Associated Generated Files",
        "",
        "<!-- liquid-agent-associated-files-v1 -->",
        f"- `{md_path}`",
        f"- `{json_path}`",
        "",
    ]
    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    top_methods = [method.get("key") for method in (advice.get("methods") or [])[:5]]
    return {
        "task": "method_advisor",
        "output_dir": str(out_dir),
        "summary_json": str(json_path),
        "summary_md": str(md_path),
        "method_count": len(advice.get("methods") or []),
        "detected_groups": advice.get("detected_groups"),
        "top_methods": top_methods,
        "analysis_modules": ["liquid_biopsy_method_advisor"],
        "summary_excerpt": (
            "method_advice="
            + (", ".join(str(item) for item in top_methods if item) if top_methods else "no matched methods")
        ),
    }


def _method_advice_markdown(advice: dict[str, Any]) -> str:
    lines = ["# Liquid-Biopsy Method Advice", ""]
    lines.append(f"Generated at: `{advice.get('generated_at')}`")
    if advice.get("query"):
        lines.append(f"Query: `{advice.get('query')}`")
    groups = advice.get("detected_groups") or {}
    lines.append("")
    lines.append("## Detected Focus")
    for name in ("query", "profile", "input"):
        values = groups.get(name) or []
        lines.append(f"- {name}: {', '.join(values) if values else 'none'}")
    lines.append("")
    lines.append("## Recommended Methods")
    for method in advice.get("methods") or []:
        lines.append("")
        lines.append(f"### {method.get('title')}")
        lines.append(f"- key: `{method.get('key')}`")
        lines.append(f"- signal family: {method.get('signal_family')}")
        lines.append(f"- modality: {method.get('modality')}")
        lines.append(f"- maturity: {method.get('maturity')}")
        lines.append(f"- availability: `{method.get('availability')}`")
        lines.append(f"- summary: {method.get('summary')}")
        lines.append(f"- use when: {method.get('use_when')}")
        if method.get("input_requirements"):
            lines.append("- input requirements: " + "; ".join(method["input_requirements"]))
        if method.get("internal_fallback"):
            lines.append(f"- internal fallback: {method.get('internal_fallback')}")
        statuses = method.get("requirement_status") or []
        if statuses:
            lines.append("- local dependency status:")
            for status in statuses:
                mark = "available" if status.get("available") else "missing"
                optional = " optional" if status.get("optional") else ""
                lines.append(f"  - `{status.get('name')}` ({status.get('kind')}{optional}): {mark}; {status.get('detail')}")
        if method.get("command_templates"):
            lines.append("- command templates:")
            for command in method["command_templates"]:
                lines.append(f"  - `{command}`")
        if method.get("references"):
            lines.append("- references:")
            for ref in method["references"]:
                lines.append(f"  - [{ref.get('label')}]({ref.get('url')})")
    defaults = advice.get("internal_defaults") or []
    if defaults:
        lines.append("")
        lines.append("## Internal Safe Defaults")
        lines.extend(f"- {item}" for item in defaults)
    return "\n".join(lines).rstrip() + "\n"
