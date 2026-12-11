"""Blood-biopsy preprocessing utilities.

This package is the new preprocessing layer that sits between raw/near-raw
blood-biopsy inputs and downstream encoding / analysis / visualisation.

Current scope:
  - strategy registry and default plans for major blood-biopsy modalities
  - executable interval preprocessing for BED / peak / BAM / CRAM inputs
  - executable epigenomic region aggregation and background / scale normalization hooks
  - executable LPWGS binning, lightweight correction, segmentation, and arm-burden summaries
  - executable VCF / MAF / table-like variant preprocessing with matched-normal overlap filtering
  - alignment-to-fragment materialization reuse for BAM / CRAM inputs

Heavy assay-specific steps that still remain upstream or future-facing include
full UMI consensus generation, richer CNV models, and more assay-specific
background models.
"""

from .blood_signal_preprocessing import (
    BloodPreprocessingSpec,
    PreprocessingCancelled,
    PreprocessingProfileOption,
    PreprocessingStepSpec,
    list_supported_blood_preprocessing_profiles,
    list_supported_blood_preprocessing_specs,
    plan_blood_preprocessing,
    preprocess_blood_signal_dataset,
)

__all__ = [
    "BloodPreprocessingSpec",
    "PreprocessingCancelled",
    "PreprocessingProfileOption",
    "PreprocessingStepSpec",
    "list_supported_blood_preprocessing_profiles",
    "list_supported_blood_preprocessing_specs",
    "plan_blood_preprocessing",
    "preprocess_blood_signal_dataset",
]
