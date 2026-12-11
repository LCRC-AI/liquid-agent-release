# GeneLLM provenance and resource boundary

This independent CPU adaptation follows the source-specific GeneLLM model,
https://doi.org/10.1038/s41467-026-74411-3,
and the original source/weights/inference archive at
https://zenodo.org/records/18822017 (revision3).

The paper declares the deposited source, model weights and inference under MIT.
Zenodo record metadata declares CC-BY-4.0. The archive has no LICENSE member or
observed per-file override; the two declarations are retained separately.
Original code attribution belongs to the GeneLLM authors and OxTium. This notice
does not invent an upstream copyright year, add a missing license file, or
convert unclear resource packaging rights into default permission to redistribute.

External weights, vocabulary and example sequences are used only for explicitly
authorized local research validation, are retained outside product assets, and
are not automatically packaged. Development source audits/reference-method
execution are hash-pinned; the product does not execute archived source, scripts,
constructors, callbacks or serialized objects.

The archived third-party torchensemble implementation has separate provenance.
Its source defines mean-of-estimator class-distribution aggregation; no full
torchensemble package is copied into the product or imported by this adaptation.
The released wrapper's dimension defect, unused serialized transformer tensors
and precision differences are documented, without claiming unchanged script
compatibility or clinical validation.
