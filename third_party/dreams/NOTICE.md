# DREAMS source and structural migration notice

The DREAMS feature encoding, neural architecture, calibration and evidence
equations are derived from the public DREAMS implementation:
https://github.com/JakobSkouPedersenLab/dreams
commit `7b71930bc013a848977f35c5d345316414b94de7`, GPL-3.0.
Copyright and attribution remain with the upstream authors. The full upstream
license is preserved in `LICENSE`.

New structural migration files are
`src/liquidbiopsy_agent/analysis/ctdna_read_error_model.py` and
`src/liquidbiopsy_agent/analysis/dreams_network.py`, with dedicated regression
tests. This migration replaces R/Keras/TensorFlow with CPU Python/PyTorch and
adds explicit patient/molecule/assay contracts and bounded resource handling.
It does not grant a different license to upstream code or replace GPL
obligations with the repository's general license.

The Keras2.6 BatchNorm/Adam/EarlyStopping and feature-column ordering definitions
were checked against TensorFlow2.6 source, Copyright TensorFlow Authors,
Apache-2.0. Unmodified source audit copies stay in the development audit folder;
the full Apache license is preserved in `LICENSE-APACHE-2.0`. No TensorFlow or
Keras runtime is imported or executed by this implementation.

Public package BAM/FASTA/CSV/H5 test resources remain outside product assets.
No separate fixture/weight redistribution permission has been verified, and
their local research availability is not a permission to package/release them.
The original participant cohort requires separate ethics/data-access approval.
No clinical validation, diagnostic permission or pretrained assay transfer is
conferred by this source migration.
