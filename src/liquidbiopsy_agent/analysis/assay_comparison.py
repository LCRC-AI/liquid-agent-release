"""Matched RNA count-definition comparisons of completed local analyses.

These are descriptive within-cohort comparisons, never independent validation.
"""
from __future__ import annotations

import csv
import hashlib
import itertools
import json
from pathlib import Path
import shutil
from uuid import uuid4

import numpy as np
import pandas as pd

from .assay_tables import read_manifest, assay_task_specs, _ids, _numbers, _save_figure
from liquidbiopsy_agent.visualization.figure_style import (
    DIVERGING_CMAP, MISSING_COLOR, PRIMARY, SECONDARY, plot_context, style_axes,
)

FILES = ('validated_matrix.csv', 'differential_expression.csv', 'provenance.json', 'model_diagnostics.json')


def hashes(paths):
    result = {}
    for path in paths:
        with Path(path).open('rb') as stream:
            result[str(path)] = hashlib.file_digest(stream, 'sha256').hexdigest()
    return result


def comparison_task_specs(manifests, root: Path, receipts) -> list[dict]:
    """Inventory compatible completed pairs; the controller chooses execution."""
    completed = {}
    for receipt in receipts:
        try:
            p = Path(receipt).resolve()
            if not p.is_relative_to(root.resolve()) or any(x.startswith('.partial-') for x in p.parts):
                continue
            item = json.loads(p.read_text())
            if item.get('task_key', '').startswith('assay_de_') and all((p.parent / f).is_file() for f in FILES):
                completed.setdefault(item['task_key'], []).append(p.parent)
        except (OSError, ValueError, TypeError):
            continue
    eligible = []
    for manifest in sorted(manifests):
        try:
            spec, inputs = read_manifest(manifest)
            if spec.assay not in {'cell-free-rna', 'small-rna'} or not spec.contrast:
                continue
            key = next(t['key'] for t in assay_task_specs(manifest, root) if t['key'].startswith('assay_de_'))
            if key not in completed:
                continue
            folder = max(completed[key], key=lambda p: (p / 'assay_completion.json').stat().st_mtime_ns)
            prov = json.loads((folder / 'provenance.json').read_text())
            if any(prov['inputs'][role]['sha256'] != digest for role, digest in
                   ((role, hashes([path])[str(path)]) for role, path in inputs.items())):
                continue
            eligible.append((key, folder, spec, prov))
        except (OSError, ValueError, KeyError, StopIteration):
            continue
    result = []
    for left, right in itertools.combinations(eligible, 2):
        if (left[2].assay, left[2].contrast, left[2].group_column, left[3]['inputs']['metadata']['sha256']) != (
                right[2].assay, right[2].contrast, right[2].group_column, right[3]['inputs']['metadata']['sha256']):
            continue
        if left[3]['inputs']['table']['sha256'] == right[3]['inputs']['table']['sha256']:
            continue
        files = [folder / name for folder in (left[1], right[1]) for name in FILES]
        fingerprint = hashes(files)
        identity = hashlib.sha256(json.dumps(fingerprint, sort_keys=True).encode()).hexdigest()[:16]
        for mode in ('matrix', 'de'):
            task = f'assay_{mode}_compare_{identity}'
            result.append(dict(key=task, title=f'RNA {"Matrix" if mode == "matrix" else "Differential-Effect"} Concordance',
                rationale=f'Compare completed {left[0]} (left) and {right[0]} (right) from the same declared cohort and contrast. Exact identifiers are matched locally. This is descriptive, not independent validation.',
                command_preview='Use the registered RNA comparison task through the shared CLI/Web runtime.',
                programmatic_api='liquidbiopsy_agent.analysis.assay_comparison.run_assay_comparison', ready=True,
                missing_inputs=[], parameters=dict(left_dir=str(left[1]), right_dir=str(right[1]), mode=mode,
                    expected_hashes=fingerprint, output_dir=str(root / 'analysis' / 'assay_tables' / f'{task}_{uuid4().hex[:10]}')),
                notes=['No DE model is refitted. Sample sets must match exactly; feature IDs are not collapsed or guessed.',
                       'Missing adjusted p-values remain untested; significance overlap uses the common finite-test universe.']))
    return result


def correlation(x, y, *, rank=False):
    """Coefficient only; no invalid independence-based correlation p-value."""
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    finite = np.isfinite(x) & np.isfinite(y)
    x, y = x[finite], y[finite]
    if len(x) < 3:
        return np.nan
    if rank:
        x, y = pd.Series(x).rank().to_numpy(), pd.Series(y).rank().to_numpy()
    x, y = x - x.mean(), y - y.mean()
    scale = np.sqrt(np.sum(x*x) * np.sum(y*y))
    return float(np.clip(np.sum(x*y) / scale, -1, 1)) if scale > 0 else np.nan


def _matrix(folder):
    with (folder / 'validated_matrix.csv').open(newline='') as stream:
        header = next(csv.reader(stream))
    if len(header) != len(set(header)):
        raise ValueError('Duplicate matrix feature identifiers.')
    frame = pd.read_csv(folder / 'validated_matrix.csv', dtype={'sample_id': str})
    _ids(frame['sample_id'], 'Sample IDs')
    values = _numbers(frame.set_index('sample_id'))
    if values.columns.duplicated().any() or (values.to_numpy() < 0).any() or (values.to_numpy() % 1 != 0).any():
        raise ValueError('Comparison requires unique features and nonnegative integer counts.')
    if (values.sum(axis=1) <= 0).any():
        raise ValueError('Zero-library sample cannot be compared.')
    return values


def run_assay_comparison(left_dir, right_dir, mode, output_dir, expected_hashes,
                         cancel_event=None, progress_callback=None):
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib import pyplot as plt
    def check(message):
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError('Comparison cancelled; no completed output was published.')
        if progress_callback:
            progress_callback({'stage': 'assay_comparison', 'message': message})
    left, right = Path(left_dir).resolve(), Path(right_dir).resolve()
    input_paths = [p / name for p in (left, right) for name in FILES]
    before = hashes(input_paths)
    if before != expected_hashes:
        raise ValueError('Completed input results changed; reinspect the workspace.')
    prov = [json.loads((p / 'provenance.json').read_text()) for p in (left, right)]
    if any(p['manifest']['value_kind'] != 'raw_counts' or p['manifest']['assay'] not in {'cell-free-rna','small-rna'} for p in prov):
        raise ValueError('Only declared RNA raw-count results can be compared.')
    if (prov[0]['manifest']['assay'], prov[0]['manifest']['contrast'], prov[0]['inputs']['metadata']['sha256']) != (
            prov[1]['manifest']['assay'], prov[1]['manifest']['contrast'], prov[1]['inputs']['metadata']['sha256']):
        raise ValueError('Cohort metadata and contrast direction must match exactly.')
    diagnostics = [json.loads((p / 'model_diagnostics.json').read_text()) for p in (left, right)]
    if any(d.get('model') != 'PyDESeq2' or d.get('design') != '~condition'
           or d.get('contrast') != p['manifest']['contrast'] for d, p in zip(diagnostics, prov)):
        raise ValueError('Model design and contrast must match the declared completed analyses.')
    out = Path(output_dir).resolve()
    if out.exists():
        raise ValueError('Output already exists; preserve previous results.')
    out.parent.mkdir(parents=True, exist_ok=True)
    staging = out.parent / f'.partial-{uuid4().hex}'
    staging.mkdir()
    try:
        check('Aligning all sample and feature identifiers')
        a, b = _matrix(left), _matrix(right)
        if set(a.index) != set(b.index):
            raise ValueError('Sample sets differ; no silent dropping or positional matching is allowed.')
        b = b.reindex(a.index)
        common = a.columns.intersection(b.columns, sort=False)
        if len(common) < 3:
            raise ValueError('At least three exactly matched features are required.')
        metrics = {'sample_count': len(a), 'left_feature_count': a.shape[1], 'right_feature_count': b.shape[1],
                   'shared_feature_count': len(common)}
        figures = []
        if mode == 'matrix':
            check('Computing full matched-feature matrix correlations')
            # Normalize by all supplied features in each count definition, before
            # selecting shared features. No top-variable-feature truncation.
            x = np.log2(1 + a[common].div(a.sum(axis=1), axis=0) * 1e6)
            y = np.log2(1 + b[common].div(b.sum(axis=1), axis=0) * 1e6)
            rows = []
            cross = np.empty((len(a), len(b)))
            for i, sample in enumerate(a.index):
                check('Comparing sample profiles across both matrices')
                for j in range(len(b)):
                    cross[i,j] = correlation(x.iloc[i], y.iloc[j])
                rows.append(dict(sample_id=sample, left_total_counts=float(a.loc[sample].sum()),
                    right_total_counts=float(b.loc[sample].sum()),
                    count_ratio=float(b.loc[sample].sum()/a.loc[sample].sum()),
                    pearson_r=cross[i,i], spearman_r=correlation(x.iloc[i],y.iloc[i],rank=True)))
            table = pd.DataFrame(rows)
            table.to_csv(staging/'matched_sample_metrics.csv',index=False)
            pd.DataFrame(cross,index=a.index,columns=b.index).to_csv(staging/'cross_sample_correlation.csv',index_label='sample_id')
            pd.DataFrame({'feature_id':common}).to_csv(staging/'matched_features.csv',index=False)
            metrics.update(matched_pearson_mean=float(table.pearson_r.mean()), matched_spearman_mean=float(table.spearman_r.mean()),
                matched_pearson_min=float(table.pearson_r.min()), matched_pearson_median=float(table.pearson_r.dropna().median()) if table.pearson_r.notna().any() else None,
                matched_spearman_min=float(table.spearman_r.min()), matched_spearman_median=float(table.spearman_r.dropna().median()) if table.spearman_r.notna().any() else None,
                count_ratio_min=float(table.count_ratio.min()), count_ratio_max=float(table.count_ratio.max()),
                undefined_sample_correlations=int(table.pearson_r.isna().sum()), matrix_cell_count=int(cross.size))
            with plot_context():
                fig,ax=plt.subplots(figsize=(7,6)); im=ax.imshow(cross,vmin=-1,vmax=1,cmap=plt.get_cmap(DIVERGING_CMAP).with_extremes(bad=MISSING_COLOR),interpolation='nearest');fig.colorbar(im,ax=ax,label='Pearson r: log2(CPM + 1)')
                ax.set(xlabel='Right matrix sample order (matched)',ylabel='Left matrix sample order',title='Cross-definition sample-profile similarity')
                style_axes(ax,grid=None)
                _save_figure(fig,staging,'matrix_concordance.png');figures.append('matrix_concordance.png')
                fig,ax=plt.subplots(figsize=(7,4.5))
                finite=table.spearman_r.notna()
                if finite.any():
                    ax.scatter(table.loc[finite,'count_ratio'],table.loc[finite,'spearman_r'],
                               s=28,alpha=.75,color=PRIMARY,edgecolors='white',linewidths=.4)
                else:
                    ax.text(.5,.5,'Rank agreement is undefined for these constant profiles',
                            transform=ax.transAxes,ha='center',va='center',wrap=True)
                ax.set(xlabel='Total count ratio: right / left',ylabel='Paired Spearman correlation',
                       title='Count depth and matched-profile agreement',ylim=(-1.05,1.05))
                ax.text(.02,.03,f'{int(finite.sum())} / {len(table)} sample pairs with defined correlation',
                        transform=ax.transAxes,fontsize=12)
                style_axes(ax,grid=None)
                _save_figure(fig,staging,'sample_agreement.png');figures.append('sample_agreement.png')
        elif mode == 'de':
            check('Matching complete differential-effect tables')
            frames=[]
            for folder, matrix in ((left,a),(right,b)):
                d=pd.read_csv(folder/'differential_expression.csv',dtype={'feature_id':str})
                _ids(d.feature_id,'DE feature IDs')
                if not set(d.feature_id).issubset(matrix.columns):
                    raise ValueError('DE feature IDs are absent from the corresponding count matrix.')
                for col in ('log2FoldChange','padj'):
                    d[col]=pd.to_numeric(d[col],errors='raise')
                if np.isinf(d[['log2FoldChange','padj']]).any().any() or not d.padj.dropna().between(0,1).all():
                    raise ValueError('Invalid differential-effect estimates.')
                frames.append(d.set_index('feature_id')[['log2FoldChange','padj']])
            joined=frames[0].join(frames[1],how='outer',lsuffix='_left',rsuffix='_right')
            valid=np.isfinite(joined).all(axis=1)
            usable=joined.loc[valid]
            if len(usable)<3:
                raise ValueError('Insufficient common finite DE estimates; no comparison published.')
            l=usable.padj_left<.05; r=usable.padj_right<.05
            signs=np.sign(usable.log2FoldChange_left)==np.sign(usable.log2FoldChange_right)
            nonzero=(usable.log2FoldChange_left!=0)&(usable.log2FoldChange_right!=0)
            metrics.update(common_finite_test_count=len(usable), excluded_union_count=int((~valid).sum()),
                effect_correlation_feature_count=len(usable),
                left_significant_count=int(l.sum()),right_significant_count=int(r.sum()), overlap_count=int((l&r).sum()),
                union_significant_count=int((l|r).sum()), concordant_overlap_count=int((l&r&signs&nonzero).sum()),
                discordant_overlap_count=int((l&r&~signs&nonzero).sum()),
                jaccard=float((l&r).sum()/(l|r).sum()) if (l|r).any() else None,
                effect_pearson=correlation(usable.log2FoldChange_left,usable.log2FoldChange_right),
                effect_spearman=correlation(usable.log2FoldChange_left,usable.log2FoldChange_right,rank=True))
            joined['included_in_common_test_universe']=valid
            joined.to_csv(staging/'matched_differential_effects.csv',index_label='feature_id')
            usable.loc[l&r].to_csv(staging/'shared_significant_features.csv',index_label='feature_id')
            categories=[(~l&~r,'Neither','#87949E'),(l&~r,'Left only',PRIMARY),
                        (~l&r,'Right only',SECONDARY),(l&r,'Both','#6B5CA5')]
            with plot_context():
                fig,ax=plt.subplots(figsize=(7,6))
                for mask,label,color in categories:
                    ax.scatter(usable.loc[mask,'log2FoldChange_left'],usable.loc[mask,'log2FoldChange_right'],
                               s=11,alpha=.65,color=color,marker={'Neither':'o','Left only':'s','Right only':'^','Both':'D'}[label],
                               linewidths=0,label=f'{label}: {int(mask.sum()):,}')
                ax.axhline(0,color='grey',lw=.6);ax.axvline(0,color='grey',lw=.6)
                ax.set(xlabel='Left log2 fold change',ylabel='Right log2 fold change',title='Matched differential effects (common finite universe)')
                ax.legend(title='Adjusted P < 0.05',fontsize=11,title_fontsize=12)
                style_axes(ax,grid=None)
                _save_figure(fig,staging,'de_concordance.png');figures.append('de_concordance.png')
                fig,ax=plt.subplots(figsize=(7,4.5))
                counts=[int(mask.sum()) for mask,_,_ in categories[1:]]
                bars=ax.barh(['Left only','Right only','Both'],counts,color=[c for _,_,c in categories[1:]])
                ax.bar_label(bars,labels=[f'{n:,}' for n in counts],padding=5,fontsize=12)
                ax.set(xlim=(0,max(max(counts),1)*1.2),xlabel='Features with adjusted P < 0.05',
                       title='Significance overlap in the common tested universe')
                ax.invert_yaxis()
                # Reserve a separate footer band; bbox_inches='tight' alone does
                # not prevent figure-level notes from colliding with axis labels.
                fig.subplots_adjust(bottom=.23)
                fig.text(.12,.015,f'{len(usable):,} common finite tests; {int((~l&~r).sum()):,} significant in neither. '
                         f'{int((~valid).sum()):,} union features excluded (missing estimates).',fontsize=11)
                style_axes(ax,grid=None)
                _save_figure(fig,staging,'significance_overlap.png');figures.append('significance_overlap.png')
        else:
            raise ValueError('Unknown comparison mode.')
        check('Verifying source integrity and publishing comparison')
        if hashes(input_paths)!=before:
            raise ValueError('Inputs changed during comparison; no completed output published.')
        # JSON null explicitly represents undefined correlations; never NaN-as-evidence.
        metrics={k: None if isinstance(v,float) and not np.isfinite(v) else v for k,v in metrics.items()}
        (staging/'comparison_summary.json').write_text(json.dumps(metrics,indent=2,allow_nan=False))
        pd.DataFrame([metrics]).to_csv(staging/'comparison_metrics.csv',index=False)
        (staging/'provenance.json').write_text(json.dumps({'mode':mode,'input_hashes':before,
            'left_manifest':prov[0]['manifest'],'right_manifest':prov[1]['manifest'],
            'feature_matching':'exact identifiers; no symbol/version collapsing',
            'cohort_relation':'same samples; not independent validation'},indent=2))
        limitations=['Same samples and related count definitions: correlations/overlap are descriptive, not external validation.',
            'No new DE fit, batch/demographic adjustment, enrichment significance or clinical performance test was performed.',
            'Original fitting warnings remain applicable. Missing adjusted p-values are not nonsignificant observations.']
        lines=['# Matched RNA comparison','',f'Mode: {mode}. Left and right inputs are recorded in provenance.json.','',
               '## Measurements','',*[f'- {k}: {v}' for k,v in metrics.items()],'',
               '## Figures','',*[f'![{name}]({name})' for name in figures],'','## Limitations','',*['- '+s for s in limitations]]
        (staging/'report.md').write_text('\n'.join(lines)+'\n')
        (staging/'.complete.json').write_text('{"engine":"assay_comparison","version":1}')
        staging.rename(out)
    except BaseException:
        shutil.rmtree(staging,ignore_errors=True)
        raise
    return {'output_dir':str(out),'report_path':str(out/'report.md'),'findings':[f'{k}: {v}' for k,v in metrics.items()],
            'limitations':limitations,'generated_files':[str(p) for p in sorted(out.iterdir()) if not p.name.startswith('.')]}
