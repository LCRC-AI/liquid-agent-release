"""Encoder availability metadata; importing this never loads neural runtimes."""
from dataclasses import dataclass

MODEL_KEY_TO_LOCAL_SUBDIR = {
    "ntv2": "ntv2",
    "dnabert2": "dnabert2",
    "hyenadna": "hyenadna",
    "caduceus": "caduceus",
    "epibert": "epibert",
    "epcot": "epcot",
    "enformer": "enformer",
}


SUPPORTED_MODEL_KEYS = (
    "ntv2",
    "dnabert2",
    "hyenadna",
    "caduceus",
    "epibert",
    "epcot",
    "enformer",
)


# Signal-family buckets. These drive both legality checks and the default
# encoder-routing policy documented in list_supported_blood_signal_specs().
_INTERVAL_SIGNALS = {"cfchip_seq", "cfmedip_seq", "medip_seq"}
_LPWGS_SIGNALS = {"lpwgs", "ulpwgs"}
_VARIANT_SIGNALS = {"ctdna_variant", "variant"}
_FOUNDATION_SEQUENCE_SIGNALS = _INTERVAL_SIGNALS | _LPWGS_SIGNALS
_INTERVAL_TEXT_INPUT_FORMATS = {"bed", "bed.gz", "narrowpeak", "narrowpeak.gz", "broadpeak", "broadpeak.gz", "gappedpeak", "gappedpeak.gz"}
_ALIGNMENT_INPUT_FORMATS = {"bam", "cram"}
_COVERAGE_INPUT_FORMATS = {"bedgraph", "bedgraph.gz", "wig", "wig.gz", "bigwig", "bw"}
_LPWGS_PROFILE_INPUT_FORMATS = {"bed", "bed.gz", "cnv_parquet", "bam", "cram"}
_VARIANT_INPUT_FORMATS = {"vcf", "vcf.gz", "maf", "maf.gz", "maf.tsv", "maf.tsv.gz"}
_SUPPORTED_SIGNALS = tuple(sorted(_INTERVAL_SIGNALS | _LPWGS_SIGNALS | _VARIANT_SIGNALS))
_FOUNDATION_ENCODERS = {str(k).lower() for k in SUPPORTED_MODEL_KEYS}
_FOUNDATION_ENCODER_OPTIONS = tuple(str(k).lower() for k in SUPPORTED_MODEL_KEYS)
_COVERAGE_ENCODERS = {"coverage_profile"}
_VARIANT_ENCODER_ALIASES = {"vcf_signature", "variant_signature"}
_VARIANT_EFFECT_ENCODER_ALIASES = {"variant_effect_profile", "annotated_variant_effect"}

@dataclass(frozen=True)
class BloodSignalEncoderSpec:
    """Human-readable support summary for one blood-signal family.

    This is used for:
    - CLI help text
    - README-aligned support summaries
    - correctness checks when choosing default vs optional encoders
    """

    signal: str
    input_formats: tuple[str, ...]
    default_encoder: str
    encoder_options: tuple[str, ...]
    notes: str


def list_supported_blood_signal_specs() -> dict[str, BloodSignalEncoderSpec]:
    """Return the supported blood-signal families and their encoder policy.

    The `default_encoder` is the recommended production-safe route.
    `encoder_options` includes optional alternatives that are still accepted by
    the dispatcher, including exploratory encoders where explicitly noted in
    `notes`.
    """
    return {
        "cfchip_seq": BloodSignalEncoderSpec(
            signal="cfchip_seq",
            input_formats=tuple(sorted(_INTERVAL_TEXT_INPUT_FORMATS | _ALIGNMENT_INPUT_FORMATS | _COVERAGE_INPUT_FORMATS)),
            default_encoder="ntv2",
            encoder_options=_FOUNDATION_ENCODER_OPTIONS + ("coverage_profile",),
            notes=(
                "Default: ntv2 for BED/peak/BAM/CRAM interval-style cfChIP signals. "
                "Optional: other DNA foundation encoders for sequence-window embeddings. "
                "Use coverage_profile only for bedGraph/WIG/bigWig continuous tracks."
            ),
        ),
        "cfmedip_seq": BloodSignalEncoderSpec(
            signal="cfmedip_seq",
            input_formats=tuple(sorted(_INTERVAL_TEXT_INPUT_FORMATS | _ALIGNMENT_INPUT_FORMATS | _COVERAGE_INPUT_FORMATS)),
            default_encoder="epibert",
            encoder_options=_FOUNDATION_ENCODER_OPTIONS + ("coverage_profile",),
            notes=(
                "Default: epibert for BED/peak/BAM/CRAM methylation-enriched intervals. "
                "Optional: other DNA foundation encoders where sequence-context transfer is desired. "
                "Use coverage_profile for bedGraph/WIG/bigWig enrichment tracks."
            ),
        ),
        "medip_seq": BloodSignalEncoderSpec(
            signal="medip_seq",
            input_formats=tuple(sorted(_INTERVAL_TEXT_INPUT_FORMATS | _ALIGNMENT_INPUT_FORMATS | _COVERAGE_INPUT_FORMATS)),
            default_encoder="epibert",
            encoder_options=_FOUNDATION_ENCODER_OPTIONS + ("coverage_profile",),
            notes=(
                "Default: epibert for BED/peak/BAM/CRAM methylation-enriched intervals. "
                "Optional: other DNA foundation encoders where sequence-context transfer is desired. "
                "Use coverage_profile for bedGraph/WIG/bigWig enrichment tracks."
            ),
        ),
        "lpwgs": BloodSignalEncoderSpec(
            signal="lpwgs",
            input_formats=tuple(sorted(_LPWGS_PROFILE_INPUT_FORMATS | _COVERAGE_INPUT_FORMATS)),
            default_encoder="lpwgs_cnv_profile",
            encoder_options=("lpwgs_cnv_profile", "coverage_profile") + _FOUNDATION_ENCODER_OPTIONS,
            notes=(
                "Default uses LPWGS CNV profile encoder for correctness; accepts BED/BAM/CRAM/CNV parquet. "
                "coverage_profile supports bedGraph/WIG/bigWig; foundation sequence encoders remain exploratory."
            ),
        ),
        "ulpwgs": BloodSignalEncoderSpec(
            signal="ulpwgs",
            input_formats=tuple(sorted(_LPWGS_PROFILE_INPUT_FORMATS | _COVERAGE_INPUT_FORMATS)),
            default_encoder="lpwgs_cnv_profile",
            encoder_options=("lpwgs_cnv_profile", "coverage_profile") + _FOUNDATION_ENCODER_OPTIONS,
            notes=(
                "Default uses LPWGS CNV profile encoder for correctness; accepts BED/BAM/CRAM/CNV parquet. "
                "coverage_profile supports bedGraph/WIG/bigWig; foundation sequence encoders remain exploratory."
            ),
        ),
        "ctdna_variant": BloodSignalEncoderSpec(
            signal="ctdna_variant",
            input_formats=tuple(sorted(_VARIANT_INPUT_FORMATS)),
            default_encoder="vcf_signature",
            encoder_options=("vcf_signature", "variant_effect_profile"),
            notes=(
                "Default: vcf_signature for raw VCF/MAF tables. "
                "Optional: variant_effect_profile only when published effect-model scores "
                "(for example CADD / SpliceAI / DeepSEA) are already present."
            ),
        ),
        "variant": BloodSignalEncoderSpec(
            signal="variant",
            input_formats=tuple(sorted(_VARIANT_INPUT_FORMATS)),
            default_encoder="vcf_signature",
            encoder_options=("vcf_signature", "variant_effect_profile"),
            notes="Alias for ctDNA variant signal encoding from VCF/MAF, with the same default and optional routes.",
        ),
    }

