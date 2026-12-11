"""Separate, hash-bound visualization of completed assay matrix QC.

No source quantification, fitting, filtering or normalization is repeated.
These descriptive plots become available only after a completed owned QC job.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd

from .ddpcr_task_adapter import _safe_path, _regular_file
from .publication import publish_new_directory, remove_generated_tree
from liquidbiopsy_agent.visualization.figure_style import PRIMARY, SECONDARY, scientific_plot
from liquidbiopsy_agent.visualization.figure_export import save_figure

FILES = frozenset({"validated_matrix.csv", "sample_qc.csv", "feature_qc.csv", "provenance.json", "assay_completion.json", ".complete.json"})
OUTPUTS = frozenset({"summary.json", "sample_qc_overview.csv", "feature_completeness.csv", "sample_qc_overview.png", "report.md", "provenance.json"})


def _hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def _parent(parent, workspace, manifest):
    parent, workspace, manifest = map(_safe_path,(parent, workspace, manifest))
    if not parent.is_relative_to(workspace/"analysis/assay_tables") or not manifest.is_relative_to(workspace):
        raise ValueError("QC follow-up requires completed results and an input contract owned by this conversation.")
    if not _regular_file(manifest) or not 0<manifest.stat().st_size<=64000:
        raise ValueError("A bounded frozen assay contract is required.")
    if any(not _regular_file(parent/name) or not 0<(parent/name).stat().st_size<=128*1024**2 for name in FILES):
        raise ValueError("Completed QC numerical tables, provenance and receipts are required.")
    receipt = json.loads((parent/"assay_completion.json").read_bytes())
    if not receipt.get("task_key","").startswith("assay_qc_") or receipt.get("input_contract") != {"path":str(manifest),"sha256":_hash(manifest)}:
        raise ValueError("This QC completion is not bound to its unchanged frozen assay contract.")
    hashes = receipt.get("artifact_sha256")
    if not isinstance(hashes,dict) or not {"validated_matrix.csv","sample_qc.csv","feature_qc.csv","provenance.json","report.md"}<=set(hashes):
        raise ValueError("QC needs a verified artifact receipt before follow-up plotting.")
    if not 1<=len(hashes)<=64 or any(Path(name).name!=name or name.startswith(".") for name in hashes):
        raise ValueError("QC artifact receipt is invalid.")
    if any(not _regular_file(parent/name) or (parent/name).stat().st_size>128*1024**2 or _hash(parent/name)!=sha for name,sha in hashes.items()):
        raise ValueError("A completed QC artifact changed; no follow-up is ready.")
    from .assay_tables import read_manifest
    spec, inputs = read_manifest(manifest)
    if spec.value_kind in {"partitions","cell_counts"}:
        raise ValueError("This follow-up supports matrix QC only; partition/CTC quantification has separate figures.")
    provenance = json.loads((parent/"provenance.json").read_bytes())
    if provenance.get("manifest") != spec.model_dump(mode="json"):
        raise ValueError("QC provenance does not match the current declared assay.")
    if any(provenance.get("inputs",{}).get(role,{}).get("sha256")!=_hash(path) for role,path in inputs.items()):
        raise ValueError("Frozen source changed after QC; follow-up cannot reuse those results.")
    return parent,workspace,manifest,spec,{name:_hash(parent/name) for name in FILES}


def qc_followup_task_specs(manifests,workspace,receipts):
    tasks=[]
    for manifest in manifests:
        for receipt in receipts:
            try:
                parent,owner,source,spec,hashes=_parent(Path(receipt).parent,workspace,manifest)
                identity=hashlib.sha256(json.dumps([str(source),hashes,_hash(Path(__file__))],sort_keys=True).encode()).hexdigest()[:16]
                tasks.append({"key":"assay_qc_plot_"+identity,"title":"Sample QC Overview",
                    "rationale":"Plot verified completed QC numerical summaries without repeating quantification or fitting.",
                    "command_preview":"Use this registered QC follow-up task through the shared Web or CLI agent.",
                    "programmatic_api":"liquidbiopsy_agent.analysis.assay_qc_followup.run_qc_followup",
                    "ready":True,"missing_inputs":[],"parameters":{"parent_dir":str(parent),"workspace":str(owner),
                        "manifest_path":str(source),"expected_hashes":hashes,
                        "output_dir":str(owner/"analysis/assay_tables"/f"qc_plot_{identity}_{uuid4().hex[:10]}")},
                    "notes":["Separate descriptive follow-up; no normalization, feature selection, model or clinical conclusion.",
                        "Zero and missing measurements retain their declared assay meanings."]})
            except (ValueError,OSError,TypeError,KeyError):
                continue
    return tasks


@scientific_plot
def _save_sample_qc_overview(sample, feature, spec, path):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    measured = sample.observed_features > 0
    fig, axes = plt.subplots(1, 3, figsize=(12, 4))
    axes[0].scatter(sample.loc[measured, "observed_sum"], sample.loc[measured, "missing_fraction"] * 100,
                    s=30, color=PRIMARY, alpha=0.8, edgecolor="white", linewidth=0.5)
    axes[0].set(xlabel=f"Observed sum ({spec.units})", ylabel="Missing features (%)", title="Depth and completeness")
    if (~measured).any():
        axes[0].text(.03, .97, f"{int((~measured).sum())} entirely missing sample(s)\nSum unavailable; omitted from scatter",
                     transform=axes[0].transAxes, va="top", fontsize=12)
    axes[1].hist(sample.observed_features, bins=min(20, len(sample)), color=PRIMARY,
                 edgecolor="white", linewidth=0.6)
    axes[1].set(xlabel="Observed features per sample", ylabel="Samples", title="Measurement coverage")
    axes[2].hist(feature.missing_fraction * 100, bins=20, range=(0, 100), color=SECONDARY,
                 edgecolor="white", linewidth=0.6)
    axes[2].set(xlabel="Missing samples per feature (%)", ylabel="Features", title="Feature completeness")
    fig.tight_layout()
    save_figure(fig, path, dpi=140)
    plt.close(fig)


def run_qc_followup(parent_dir,workspace,manifest_path,expected_hashes,output_dir,*,cancel_event=None,progress_callback=None):
    def check():
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("QC follow-up cancelled; no completed output was published.")
    check()
    parent,owner,manifest,spec,hashes=_parent(parent_dir,workspace,manifest_path)
    if hashes!=expected_hashes:
        raise ValueError("QC inputs changed since catalog inspection.")
    output=_safe_path(output_dir)
    if not output.is_relative_to(owner/"analysis/assay_tables") or output.exists():
        raise ValueError("Choose a new QC follow-up result inside the owned analysis workspace.")
    output.parent.mkdir(parents=True,exist_ok=True)
    staging=output.parent/(".qc-plot-"+uuid4().hex);staging.mkdir(mode=0o700)
    try:
        sample=pd.read_csv(parent/"sample_qc.csv",dtype={"sample_id":str})
        feature=pd.read_csv(parent/"feature_qc.csv",dtype={"feature_id":str})
        if not 1<=len(sample)<=512 or not 1<=len(feature)<=100000:
            raise ValueError("QC follow-up supports 1–512 samples and at most 100,000 measured features.")
        for col in ("observed_features","missing_fraction"):
            sample[col]=pd.to_numeric(sample[col],errors="raise")
            if not np.isfinite(sample[col]).all():raise ValueError("Sample QC has nonfinite measurements.")
        sample["observed_sum"] = pd.to_numeric(sample["observed_sum"], errors="raise")
        measured = sample.observed_features > 0
        if (not np.isfinite(sample.loc[measured, "observed_sum"]).all()
                or sample.loc[~measured, "observed_sum"].notna().any()
                or not sample.loc[~measured, "missing_fraction"].eq(1).all()
                or not sample.observed_features.between(0, len(feature)).all()
                or not sample.observed_features.eq(np.floor(sample.observed_features)).all()):
            raise ValueError("QC sums must remain missing for entirely unmeasured samples.")
        sample["measurement_status"] = np.where(measured, "observed", "entirely_missing")
        feature["missing_fraction"]=pd.to_numeric(feature["missing_fraction"],errors="raise")
        if sample.sample_id.duplicated().any() or feature.feature_id.duplicated().any() or not sample.missing_fraction.between(0,1).all() or not feature.missing_fraction.between(0,1).all():
            raise ValueError("QC identity/completeness is invalid.")
        sample["plot_label"]=[f"Sample {i+1}" for i in range(len(sample))]
        sample.to_csv(staging/"sample_qc_overview.csv",index=False)
        feature[["feature_id","missing_fraction"]].to_csv(staging/"feature_completeness.csv",index=False)
        check()
        _save_sample_qc_overview(sample, feature, spec, staging / "sample_qc_overview.png")
        findings=[f"Visualized verified QC for {len(sample)} samples and {len(feature)} features without refitting or re-quantifying."]
        limits=["Descriptive follow-up of the parent QC only; no new clinical performance, normalization or causality.",
            "Observed sums depend on assay/units; missing measurements are not zeros or evidence of biological absence."]
        summary={"engine":"assay_qc_followup","sample_count":len(sample),"feature_count":len(feature),"parent_refitted":False,
            "entirely_missing_samples":int((~measured).sum()),
            "mean_missing_fraction":float(sample.missing_fraction.mean()),"assay":spec.assay,"units":spec.units,"synthetic":spec.synthetic}
        (staging/"summary.json").write_text(json.dumps(summary,indent=2)+"\n")
        (staging/"provenance.json").write_text(json.dumps({"parent_hashes":hashes,"input_contract":{"path":str(manifest),"sha256":_hash(manifest)},
            "source_sha256":_hash(Path(__file__)),"parent_refitted":False},indent=2)+"\n")
        (staging/"report.md").write_text("# Completed assay QC overview\n\n"+("**Synthetic engineering data; not patient evidence.**\n\n" if spec.synthetic else "")+
            "\n".join("- "+s for s in findings+limits)+"\n\n![Verified QC overview](sample_qc_overview.png)\n")
        if progress_callback:progress_callback({"stage":"qc_followup_publish","message":"Verifying completed QC inputs before publishing the separate visualization."})
        check()
        if _parent(parent,owner,manifest)[4]!=hashes:raise ValueError("QC input changed during plotting.")
        (staging/".complete.json").write_text(json.dumps({"engine":"assay_qc_followup","artifact_sha256":{name:_hash(staging/name) for name in OUTPUTS},
            "parent_dir":str(parent),"manifest_path":str(manifest),"parent_hashes":hashes},indent=2)+"\n")
        publish_new_directory(staging,output,check=check)
        return {"output_dir":str(output),"report_path":str(output/"report.md"),"generated_files":[str(output/name) for name in sorted(OUTPUTS)],
            "findings":findings,"limitations":limits,"parent_refitted":False}
    except BaseException:
        remove_generated_tree(staging);raise


def qc_followup_completion_valid(path,task_key,workspace):
    try:
        path,owner=map(_safe_path,(path,workspace))
        if not path.is_relative_to(owner) or not _regular_file(path) or path.stat().st_size>64000:return False
        receipt=json.loads(path.read_bytes());marker=json.loads((path.parent/".complete.json").read_bytes())
        if receipt.get("task_key")!=task_key or marker.get("engine")!="assay_qc_followup":return False
        if set(marker.get("artifact_sha256",{}))!=OUTPUTS:return False
        if any(not _regular_file(path.parent/name) or _hash(path.parent/name)!=sha for name,sha in marker["artifact_sha256"].items()):return False
        _,_,manifest,_,hashes=_parent(marker["parent_dir"],owner,marker["manifest_path"])
        identity=hashlib.sha256(json.dumps([str(manifest),hashes,_hash(Path(__file__))],sort_keys=True).encode()).hexdigest()[:16]
        return marker["parent_hashes"]==hashes and task_key=="assay_qc_plot_"+identity
    except (OSError,ValueError,TypeError,KeyError):return False
