"""Frozen train/validation studies on explicitly declared liquid-biopsy features.

Selection, imputation, scaling and threshold setting use training data only.
Published input transformations remain a declared limitation of processed data.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import shutil
import time
from typing import Any, Literal
from uuid import uuid4
import warnings

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from liquidbiopsy_agent.visualization.figure_style import (
    PRIMARY, scientific_plot, group_styles, style_axes, wrap_label,
)


_CURVE_LABELS = {
    'roc': ('false_positive_rate', 'true_positive_rate', 'False positive rate', 'True positive rate', 'ROC'),
    'precision_recall': ('recall', 'precision', 'Recall', 'Precision', 'precision–recall'),
    'calibration': ('mean_predicted_probability', 'observed_positive_fraction',
                    'Mean predicted probability', 'Observed positive fraction', 'calibration'),
}


def _prediction_curve_data(kind: str, y: np.ndarray, predictions: pd.DataFrame,
                           metrics: list[dict[str, Any]]) -> pd.DataFrame:
    """Persist the exact displayed coordinates from already frozen predictions."""
    from sklearn.metrics import roc_curve, precision_recall_curve
    from sklearn.calibration import calibration_curve
    x_name, y_name, *_ = _CURVE_LABELS[kind]
    pieces = []
    for row in metrics:
        model = row['model']
        p = predictions[model].to_numpy()
        if kind == 'roc':
            xx, yy, _ = roc_curve(y, p)
            label = f"{model} AUC={row['auroc']:.3f}"
        elif kind == 'precision_recall':
            yy, xx, _ = precision_recall_curve(y, p)
            label = f"{model} AP={row['auprc']:.3f}"
        else:
            yy, xx = calibration_curve(y, p, n_bins=8, strategy='quantile')
            label = model
        pieces.append(pd.DataFrame({'model': model, 'point_index': np.arange(len(xx)),
                                    x_name: xx, y_name: yy, 'legend_label': label}))
    return pd.concat(pieces, ignore_index=True)


@scientific_plot
def _prediction_curve_figure(curves: pd.DataFrame, kind: str) -> Any:
    """Render saved ROC, PR or calibration coordinates without model access."""
    from matplotlib import pyplot as plt
    x_name, y_name, x_label, y_label, title = _CURVE_LABELS[kind]
    fig, ax = plt.subplots(figsize=(6.8, 5.7), layout='constrained')
    styles = group_styles(curves['model'].unique())
    for model, points in curves.groupby('model', sort=False):
        points = points.sort_values('point_index', kind='stable')
        ax.plot(points[x_name], points[y_name], label=points['legend_label'].iloc[0],
                **styles[model], linewidth=1.7, markersize=4.5,
                markevery=1 if kind == 'calibration' else max(1, len(points) // 7),
                markeredgecolor='white', markeredgewidth=.45)
    if kind in {'roc', 'calibration'}:
        ax.plot([0, 1], [0, 1], '--', color='#7B8791', linewidth=1, zorder=1)
    ax.set(xlabel=x_label, ylabel=y_label, title='Frozen validation ' + title,
           xlim=(0, 1), ylim=(0, 1))
    ax.legend(fontsize=11.5, loc='upper left', bbox_to_anchor=(0, -.18), frameon=False,
              borderaxespad=0, handlelength=3)
    style_axes(ax, grid='both')
    return fig


def _save_prediction_curves(y: np.ndarray, predictions: pd.DataFrame, metrics: list[dict[str, Any]],
                             output: Path, prediction_hash: str) -> list[str]:
    """Save display sources and figure snapshots using frozen probabilities only."""
    from matplotlib import pyplot as plt
    from liquidbiopsy_agent.visualization.figure_export import save_figure
    figure_names = []
    for kind in ['roc', 'precision_recall', 'calibration']:
        curves = _prediction_curve_data(kind, y, predictions, metrics)
        curves.to_csv(output / (kind + '_curve.csv'), index=False)
        x_name, y_name, x_label, y_label, title = _CURVE_LABELS[kind]
        rendering = {'version': 1, 'source_table': kind + '_curve.csv',
                     'source_table_sha256': digest(output / (kind + '_curve.csv')),
                     'x_column': x_name, 'y_column': y_name,
                     'group_column': 'model', 'point_order_column': 'point_index',
                     'x_label': x_label, 'y_label': y_label, 'title': 'Frozen validation ' + title,
                     'xlim': [0, 1], 'ylim': [0, 1], 'styles': group_styles(curves['model'].unique()),
                     'frozen_predictions': 'validation_predictions.csv', 'predictions_sha256': prediction_hash,
                     'reference_line': 'identity' if kind in {'roc', 'calibration'} else None}
        if kind == 'calibration':
            rendering.update(n_bins=8, strategy='quantile')
        (output / (kind + '_rendering.json')).write_text(json.dumps(rendering, indent=2))
        fig = _prediction_curve_figure(curves, kind)
        try:
            for extension in ['png', 'svg']:
                save_figure(fig, output / (kind + '.' + extension), dpi=180)
        finally:
            plt.close(fig)
        figure_names.append(kind + '.png')
    return figure_names


@scientific_plot
def _paired_study_figure(table: pd.DataFrame) -> Any:
    """Render the saved signed differences and their unchanged 95% intervals."""
    from matplotlib import pyplot as plt
    labels = [wrap_label(a + ' − ' + b, width=32) for a, b in zip(table.study_a, table.study_b, strict=True)]
    fig, ax = plt.subplots(figsize=(8, max(3.5, .4 * sum(v.count('\n') + 1 for v in labels) + 1.6)),
                           layout='constrained')
    for i, row in enumerate(table.itertuples(index=False)):
        ax.plot([row.ci95_low, row.ci95_high], [i, i], color=PRIMARY, linewidth=1.5)
        ax.plot(row.auroc_difference, i, 'o', color=PRIMARY, markersize=5,
                markeredgecolor='white', markeredgewidth=.5)
    ax.axvline(0, color='#7B8791', linestyle='--', linewidth=1)
    ax.set(yticks=range(len(table)), yticklabels=labels,
           xlabel='Paired validation AUROC difference (95% interval)',
           title='Training-selected models across feature sets')
    ax.invert_yaxis()
    style_axes(ax, grid='x')
    return fig


class PredictionStudy(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: Literal[1] = 1
    assay: Literal['cell-free-rna', 'small-rna', 'methylation-enrichment',
                   'methylation-arrays', 'fragmentomics', 'copy-number', 'blood-multiomics']
    value_kind: Literal['raw_counts', 'abundance', 'log_abundance', 'processed_features', 'beta']
    train_features: str
    validation_features: str
    train_metadata: str
    validation_metadata: str
    sample_column: str = 'sample_id'
    label_column: str = 'label'
    patient_column: str = 'patient_id'
    independent_patients_confirmed: bool = False
    split_description: str = Field(min_length=10, max_length=1000)
    preprocessing_provenance: str = Field(min_length=10, max_length=1500)
    limitations: list[str] = Field(min_length=1, max_length=12)
    seed: int = 42
    specificity_target: float = Field(default=.95, gt=.5, lt=1)
    max_features: int = Field(default=200, ge=2, le=1000)
    models: list[Literal['logistic', 'rbf_svm', 'random_forest']] = Field(
        default_factory=lambda: ['logistic', 'rbf_svm', 'random_forest'], min_length=1, max_length=3)

    @model_validator(mode='after')
    def unique_models(self):
        if len(set(self.models)) != len(self.models):
            raise ValueError('Each model may occur only once.')
        return self


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def input_issue(error: Exception) -> str:
    """Known validation categories without returning identifiers or file contents."""
    message = str(error)
    if message == 'Patient/group overlap across train and validation would leak information.':
        return 'patient_overlap_between_partitions'
    if message == 'Features and metadata must match exactly; no silent sample dropping.':
        return 'feature_metadata_sample_membership_mismatch'
    if message == 'Training and validation sample identifiers overlap.':
        return 'sample_overlap_between_partitions'
    if message == 'Training and validation feature definitions must match exactly.':
        return 'feature_definition_mismatch'
    return 'invalid_prediction_input_review_locally'


def _path(root: Path, name: str) -> Path:
    p = (root/name).resolve()
    if Path(name).is_absolute() or not p.is_relative_to(root.resolve()) or not p.is_file():
        raise ValueError('Study inputs must be existing relative paths inside the attached source.')
    return p


def _table(path: Path, sample_column: str) -> pd.DataFrame:
    if path.suffix == '.parquet':
        frame = pd.read_parquet(path)
    elif path.suffix in {'.csv', '.tsv'}:
        frame = pd.read_csv(path, sep='\t' if path.suffix == '.tsv' else ',', dtype={sample_column:str})
    else:
        raise ValueError('Study tables must be CSV, TSV or Parquet.')
    if sample_column not in frame:
        raise ValueError('Every table must include the declared sample identifier column.')
    ids = frame.pop(sample_column)
    if ids.isna().any() or ids.astype(str).str.strip().eq('').any() or ids.astype(str).duplicated().any():
        raise ValueError('Sample identifiers must be present and unique.')
    frame.index = ids.astype(str)
    if frame.columns.duplicated().any():
        raise ValueError('Feature/metadata column identifiers must be unique.')
    return frame


def load_study(manifest: Path):
    spec = PredictionStudy.model_validate_json(manifest.read_text())
    paths = {k:_path(manifest.parent,getattr(spec,k)) for k in
             ['train_features','validation_features','train_metadata','validation_metadata']}
    tables = {k:_table(p,spec.sample_column) for k,p in paths.items()}
    x, xv = tables['train_features'], tables['validation_features']
    m, mv = tables['train_metadata'], tables['validation_metadata']
    if not set(x.index)==set(m.index) or not set(xv.index)==set(mv.index):
        raise ValueError('Features and metadata must match exactly; no silent sample dropping.')
    if set(x.index)&set(xv.index):
        raise ValueError('Training and validation sample identifiers overlap.')
    if set(x.columns)!=set(xv.columns) or not len(x.columns):
        raise ValueError('Training and validation feature definitions must match exactly.')
    m, mv, xv = m.loc[x.index], mv.loc[xv.index], xv.loc[:,x.columns]
    for meta in [m,mv]:
        if spec.label_column not in meta or spec.patient_column not in meta:
            raise ValueError('Explicit binary labels and patient/group identifiers are required.')
        if meta[spec.patient_column].isna().any() or meta[spec.patient_column].astype(str).str.strip().eq('').any():
            raise ValueError('Patient/group identifiers must not be missing.')
        labels = pd.to_numeric(meta[spec.label_column],errors='raise')
        if labels.isna().any() or set(labels.unique())!={0,1}:
            raise ValueError('Each partition must contain explicitly defined binary labels 0 and 1.')
        meta[spec.label_column] = labels.astype(int)
        if meta.groupby(spec.patient_column)[spec.label_column].nunique().max()!=1:
            raise ValueError('One patient has inconsistent endpoint labels.')
    if set(m[spec.patient_column].astype(str))&set(mv[spec.patient_column].astype(str)):
        raise ValueError('Patient/group overlap across train and validation would leak information.')
    # Repeated draws need patient-level outcome aggregation and a reviewed model.
    if m[spec.patient_column].duplicated().any() or mv[spec.patient_column].duplicated().any():
        raise ValueError('Repeated patient measurements require a reviewed longitudinal/aggregation design.')
    # Convert once: assigning tens of thousands of columns separately fragments
    # large assay tables and needlessly multiplies validation time.
    x = pd.DataFrame(x.to_numpy(dtype=float), index=x.index, columns=x.columns)
    xv = pd.DataFrame(xv.to_numpy(dtype=float), index=xv.index, columns=xv.columns)
    for frame in [x,xv]:
        if np.isinf(frame.to_numpy(dtype=float)).any():raise ValueError('Infinite feature values are invalid.')
        if spec.value_kind in {'raw_counts','beta'}:
            a=frame.to_numpy(dtype=float)
            if np.nanmin(a)<0 or (spec.value_kind=='beta' and np.nanmax(a)>1):
                raise ValueError('Feature values violate the declared measurement range.')
            if spec.value_kind=='raw_counts' and (np.isnan(a).any() or not np.equal(a,np.floor(a)).all()):
                raise ValueError('Raw counts must be complete, nonnegative integers.')
    if min(m[spec.label_column].value_counts())<5:
        raise ValueError('Training needs at least five independent observations in each class for this protocol.')
    return spec, paths, x, xv, m, mv


def _threshold(y, probabilities, specificity):
    """Highest sensitivity at the requested empirical training-OOF specificity."""
    negatives=np.asarray(probabilities)[np.asarray(y)==0]
    candidates=np.r_[0.,np.nextafter(np.unique(negatives),np.inf),np.inf]
    valid=[t for t in candidates if np.mean(negatives<t)>=specificity]
    return float(min(valid))


def score_predictions(y, p, threshold):
    from sklearn.metrics import roc_auc_score, average_precision_score, brier_score_loss, confusion_matrix
    y,p=np.asarray(y),np.asarray(p)
    if not np.isfinite(p).all() or ((p<0)|(p>1)).any():raise ValueError('Predictions must be finite probabilities.')
    tn,fp,fn,tp=confusion_matrix(y,p>=threshold,labels=[0,1]).ravel()
    return {'auroc':float(roc_auc_score(y,p)), 'auprc':float(average_precision_score(y,p)),
            'brier_score':float(brier_score_loss(y,p)), 'sensitivity':float(tp/(tp+fn)),
            'specificity':float(tn/(tn+fp)), 'true_positive':int(tp),'false_positive':int(fp),
            'true_negative':int(tn),'false_negative':int(fn),'threshold':float(threshold)}


def compare_prediction_studies(manifests: list[Path], summaries: list[Path], output_dir: Path,
                               *, cancel_event=None):
    """Compare training-selected models on an exactly matched validation set.

    This adds inference across feature sets without fitting or selecting on the
    held-out outcomes. Source contracts and frozen predictions are verified.
    """
    from itertools import combinations
    from sklearn.metrics import roc_auc_score
    from matplotlib import pyplot as plt
    if len(manifests) != len(summaries) or not 2 <= len(manifests) <= 6:
        raise ValueError('Select two to six completed studies with their contracts.')
    before = {}; candidates = []; reference_meta = None; reference_train = None
    for index, (manifest, summary_path) in enumerate(zip(manifests, summaries), 1):
        spec, paths, _, _, _, meta = load_study(manifest)
        summary = json.loads(summary_path.read_text())
        expected = {k: digest(p) for k, p in {'manifest': manifest, **paths}.items()}
        if summary['input_sha256'] != expected:
            raise ValueError('A study input changed after the frozen analysis.')
        predictions_path = summary_path.parent / 'validation_predictions.csv'
        if digest(predictions_path) != summary['predictions_sha256_before_scoring']:
            raise ValueError('Frozen predictions changed after scoring.')
        before.update({str(p): digest(p) for p in [summary_path, predictions_path, manifest, *paths.values()]})
        selected = summary['chosen_model']
        frozen = json.loads((summary_path.parent / 'frozen_training.json').read_text())
        if selected != frozen['chosen_model']:
            raise ValueError('Selected model does not match the training-only frozen choice.')
        comparable = meta[[spec.label_column, spec.patient_column]].copy()
        comparable.columns = ['label', 'patient']
        comparable = comparable.sort_index()
        if reference_meta is None:
            reference_meta = comparable
            reference_train = expected['train_metadata']
        elif not reference_meta.equals(comparable) or reference_train != expected['train_metadata']:
            raise ValueError('Studies must use identical training metadata and validation samples/outcomes/groups.')
        predictions = _table(predictions_path, spec.sample_column)
        if set(predictions.index) != set(reference_meta.index):
            raise ValueError('Prediction sample membership differs from validation metadata.')
        p = predictions.loc[reference_meta.index, selected].to_numpy(dtype=float)
        if not np.isfinite(p).all() or ((p < 0) | (p > 1)).any():
            raise ValueError('Predictions must be finite probabilities.')
        candidates.append({'study': f'study_{index}', 'input_features': summary['input_features'],
                           'model': selected, 'p': p})
    y = reference_meta.label.to_numpy()
    rng = np.random.default_rng(42)
    positive, negative = np.flatnonzero(y == 1), np.flatnonzero(y == 0)
    boots = []
    for _ in range(1000):
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError('Prediction comparison cancelled.')
        ix = np.r_[rng.choice(positive, len(positive), replace=True),
                   rng.choice(negative, len(negative), replace=True)]
        boots.append([roc_auc_score(y[ix], c['p'][ix]) for c in candidates])
    boots = np.asarray(boots)
    rows = []
    for i, j in combinations(range(len(candidates)), 2):
        d = boots[:, i] - boots[:, j]
        rows.append({'study_a': candidates[i]['study'], 'study_b': candidates[j]['study'],
                     'input_features_a': candidates[i]['input_features'],
                     'input_features_b': candidates[j]['input_features'],
                     'difference_direction': 'AUROC(study_a) minus AUROC(study_b)',
                     'auroc_difference': float(roc_auc_score(y, candidates[i]['p']) - roc_auc_score(y, candidates[j]['p'])),
                     'ci95_low': float(np.quantile(d, .025)), 'ci95_high': float(np.quantile(d, .975))})
    if any(digest(Path(path)) != checksum for path, checksum in before.items()):
        raise ValueError('A source changed while comparing predictions.')
    output_dir.mkdir(parents=True, exist_ok=False)
    table = pd.DataFrame(rows); table.to_csv(output_dir / 'paired_study_differences.csv', index=False)
    fig = _paired_study_figure(table)
    from liquidbiopsy_agent.visualization.figure_export import save_figure
    for extension in ['png', 'svg']:
        save_figure(fig, output_dir / ('paired_study_differences.'+extension), dpi=180)
    plt.close(fig)
    result = {'validation_samples': len(y), 'parent_models_refitted': False,
              'studies': [{k:v for k,v in c.items() if k != 'p'} for c in candidates],
              'paired_differences': rows, 'source_sha256': before,
              'difference_direction': 'Every difference and interval is study_a minus study_b. Reversing the comparison requires negating the difference and swapping/negating the interval endpoints.',
              'limitations': ['Exploratory paired stratified sample bootstrap, 1000 resamples; intervals are not multiplicity adjusted.',
                              'Shared validation subjects are not independent replication; no validation-based model selection is performed.']}
    (output_dir / 'prediction_comparison_summary.json').write_text(json.dumps(result, indent=2))
    return {'completion_status':'completed', 'summary': result,
            'generated_files':[str(p) for p in sorted(output_dir.iterdir()) if p.is_file() and not p.name.startswith('.')]}


def run_prediction_study(manifest_path: str | Path, output_dir: str | Path, *,
                         cancel_event: Any=None, progress_callback: Any=None):
    from sklearn.pipeline import Pipeline
    from sklearn.impute import SimpleImputer
    from sklearn.feature_selection import SelectKBest, f_classif
    from sklearn.preprocessing import StandardScaler
    from sklearn.model_selection import StratifiedKFold, GridSearchCV, cross_val_predict
    from sklearn.linear_model import LogisticRegression
    from sklearn.svm import SVC
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import roc_auc_score
    from threadpoolctl import threadpool_limits
    import joblib
    manifest=Path(manifest_path).resolve()
    spec,paths,x,xv,m,mv=load_study(manifest)
    before={k:digest(p) for k,p in {'manifest':manifest,**paths}.items()}
    out=Path(output_dir).resolve()
    if out.exists():raise ValueError('A new output directory is required; completed studies are immutable.')
    out.parent.mkdir(parents=True,exist_ok=True)
    stage=out.with_name('.pending-'+out.name+'-'+uuid4().hex[:8]);stage.mkdir()
    def check():
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError('Prediction study cancelled.')
    def emit(message):
        if progress_callback:progress_callback({'message':message})
    try:
        check()
        # Each row's library normalization is sample-local, without fitted cohort parameters.
        if spec.value_kind=='raw_counts':
            for frame in [x,xv]:
                sums=frame.sum(axis=1)
                if (sums<=0).any():raise ValueError('An all-zero count library cannot be normalized.')
                frame.iloc[:,:]=np.log2(frame.div(sums,axis=0)*1e6+1)
        xt=x.to_numpy(dtype=float);v=xv.to_numpy(dtype=float)
        y=m[spec.label_column].to_numpy();yv=mv[spec.label_column].to_numpy()
        k=min(spec.max_features,xt.shape[1])
        cv=StratifiedKFold(n_splits=5,shuffle=True,random_state=spec.seed)
        candidates={
            'logistic':(LogisticRegression(max_iter=3000,solver='liblinear',class_weight='balanced',random_state=spec.seed),{'model__C':[.1,1.,10.]}),
            'rbf_svm':(SVC(kernel='rbf',probability=True,class_weight='balanced',random_state=spec.seed),{'model__C':[.1,1.,10.]}),
            'random_forest':(RandomForestClassifier(n_estimators=200,class_weight='balanced',random_state=spec.seed,n_jobs=2),{'model__min_samples_leaf':[2,5]})}
        fitted={};oofs={};warnings_seen=[];selection=[]
        with threadpool_limits(limits=2):
            for name in spec.models:
                check();emit('Training-only model selection: '+name)
                estimator,grid=candidates[name]
                pipe=Pipeline([('impute',SimpleImputer(strategy='median',keep_empty_features=True)),
                               ('select',SelectKBest(f_classif,k=k)),('scale',StandardScaler()),('model',estimator)])
                started=time.monotonic()
                search=GridSearchCV(pipe,grid,scoring='roc_auc',cv=cv,n_jobs=1,error_score='raise')
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter('always')
                    search.fit(xt,y)
                    check()
                    oof=cross_val_predict(search.best_estimator_,xt,y,cv=cv,method='predict_proba',n_jobs=1)[:,1]
                warnings_seen.extend(str(w.message)[:300] for w in caught)
                threshold=_threshold(y,oof,spec.specificity_target)
                fitted[name]=search.best_estimator_;oofs[name]=oof
                selection.append({'model':name,'selection_cv_auroc':float(search.best_score_),
                                  'parameters':search.best_params_,'threshold':threshold,
                                  'training_seconds':time.monotonic()-started})
                joblib.dump(search.best_estimator_,stage/(name+'.joblib'))
        winner=max(selection,key=lambda a:a['selection_cv_auroc'])['model']
        frozen={'chosen_model':winner,'selection':selection,'input_sha256':before,
                'selection_policy':'highest training CV AUROC; validation is not used for selection',
                'oof_limit':'Hyperparameters were selected on these training folds; OOF selection/calibration estimates are not unbiased nested-validation estimates.',
                'models_sha256':{name:digest(stage/(name+'.joblib')) for name in spec.models}}
        (stage/'frozen_training.json').write_text(json.dumps(frozen,indent=2))
        # Freeze every validation prediction before joining its outcome to scoring.
        check();emit('Generating frozen validation predictions.')
        predictions=pd.DataFrame({spec.sample_column:xv.index})
        for name in spec.models:predictions[name]=fitted[name].predict_proba(v)[:,1]
        predictions.to_csv(stage/'validation_predictions.csv',index=False)
        prediction_hash=digest(stage/'validation_predictions.csv')
        rows=[];rng=np.random.default_rng(spec.seed)
        positives=np.flatnonzero(yv==1);negatives=np.flatnonzero(yv==0)
        boot_indices=[np.r_[rng.choice(positives,len(positives),replace=True),rng.choice(negatives,len(negatives),replace=True)] for _ in range(500)]
        bootstrap={}
        for entry in selection:
            name=entry['model'];p=predictions[name].to_numpy()
            row={'model':name,**score_predictions(yv,p,entry['threshold'])}
            aucs=np.array([roc_auc_score(yv[ix],p[ix]) for ix in boot_indices])
            bootstrap[name]=aucs
            row.update(auroc_ci95_low=float(np.quantile(aucs,.025)),auroc_ci95_high=float(np.quantile(aucs,.975)),
                       selected_on_training=name==winner)
            rows.append(row)
        metrics=pd.DataFrame(rows);metrics.to_csv(stage/'validation_metrics.csv',index=False)
        pd.DataFrame(selection).to_csv(stage/'training_selection.csv',index=False)
        pd.DataFrame({'sample_id':x.index,'label':y,**oofs}).to_csv(stage/'training_oof_predictions.csv',index=False)
        differences=[]
        for a in spec.models:
            for b in spec.models:
                if a>=b:continue
                dif=bootstrap[a]-bootstrap[b]
                differences.append({'model_a':a,'model_b':b,'auroc_difference':rows[spec.models.index(a)]['auroc']-rows[spec.models.index(b)]['auroc'],
                                    'ci95_low':float(np.quantile(dif,.025)),'ci95_high':float(np.quantile(dif,.975))})
        pd.DataFrame(differences,columns=['model_a','model_b','auroc_difference','ci95_low','ci95_high']).to_csv(stage/'paired_model_differences.csv',index=False)
        figure_names = _save_prediction_curves(yv, predictions, rows, stage, prediction_hash)
        check()
        if before!={k:digest(p) for k,p in {'manifest':manifest,**paths}.items()}:
            raise ValueError('Study input changed during training/evaluation; results are not published.')
        limitations=list(spec.limitations)+[
            'Processed feature transformations supplied upstream were not refitted here; inspect their original provenance.',
            'Training selection CV and post-selection OOF are not independent performance estimates.',
            'Validation threshold is fixed from training OOF; validation specificity is measured, not guaranteed.',
            'The three candidate families do not establish comparison with every current state-of-the-art method.']
        if not spec.independent_patients_confirmed:
            limitations.append('Unique supplied group IDs were checked, but independent patient identity has not been confirmed; this is sample-level validation.')
        summary={'status':'completed','assay':spec.assay,'train_samples':len(x),'validation_samples':len(xv),
                 'input_features':xt.shape[1],'selected_feature_budget':k,'train_positive':int(y.sum()),
                 'validation_positive':int(yv.sum()),'specificity_target':spec.specificity_target,
                 'chosen_model':winner,'model_results':rows,'paired_differences':differences,
                 'input_sha256':before,'predictions_sha256_before_scoring':prediction_hash,
                 'warnings':sorted(set(warnings_seen)),'limitations':limitations,
                 'split_description':spec.split_description,'preprocessing_provenance':spec.preprocessing_provenance}
        from importlib.metadata import version
        summary['software_versions'] = {name: version(name) for name in
                                        ['numpy', 'pandas', 'scipy', 'scikit-learn', 'joblib']}
        (stage/'prediction_study_summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False))
        text=['# Frozen liquid-biopsy prediction study','',spec.split_description,'',
              f'Training: {len(x)} samples. Validation: {len(xv)} samples. Supplied features: {xt.shape[1]}.',
              f'Model selected using training only: **{winner}**.','',
              '## Validation results','',metrics.to_markdown(index=False),'',
              '## Methods','',
              'Median imputation, univariate feature selection and scaling are fitted inside each training fold. '
              'Five-fold stratified training CV selects hyperparameters. The classification threshold uses training OOF negatives. '
              'All validation predictions are frozen before scoring. AUROC intervals use 500 class-stratified sample bootstrap resamples; '
              'model differences use matched resamples. No external clinical validation is implied.','']
        for name in figure_names:text+=['!['+name+']('+name+')','']
        text+=['## Limitations','']+['- '+s for s in limitations]
        text+=['','## Recorded numerical warnings','']+['- '+w for w in sorted(set(warnings_seen))]
        (stage/'prediction_study_report.md').write_text('\n'.join(text))
        stage.rename(out)
        return {'completion_status':'completed','output_dir':str(out),'summary':summary,
                'generated_files':[str(p) for p in sorted(out.iterdir()) if p.is_file() and not p.name.startswith('.')],
                'summary_path':str(out/'prediction_study_summary.json')}
    except BaseException:
        # Keep the failed staging directory for diagnostics; never register it as success.
        (stage/'failure_status.json').write_text(json.dumps({'status':'incomplete','registered':False}))
        raise
