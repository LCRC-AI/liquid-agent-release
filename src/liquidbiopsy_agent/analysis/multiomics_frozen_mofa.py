"""Frozen Gaussian MOFA factor inference, without updating training parameters.

The posterior-mean equations are the stationary coordinate updates of pinned
mofapy2 0.7.5 Z_Node, with fixed E[W], E[W²] and E[Tau], standard-normal Z
prior and unweighted views. Reported variances are its diagonal mean-field
variances, not a full conditional covariance or calibrated clinical interval.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import time
from typing import Any, Mapping
import zipfile

import numpy as np
import pandas as pd

from .multiomics_factor_model import (
    MofaResult, MultiomicsInputError, ViewSpec, _check_cancel, _string_axis,
)

CONTRACT = {"version": 1, "likelihood": "gaussian", "groups": 1,
            "factor_prior": "standard_normal", "weight_views": False,
            "factor_ard": False, "factor_spike_slab": False}
MAX_ARCHIVE = 128 * 1024**2
MAX_METADATA = 8 * 1024**2


@dataclass(frozen=True)
class FrozenMofaModel:
    view_names: tuple[str, ...]
    factor_names: tuple[str, ...]
    loadings: dict[str, pd.DataFrame]
    loading_second_moments: dict[str, pd.DataFrame]
    noise_precision: dict[str, pd.Series]
    preprocessing: dict[str, dict[str, Any]]
    view_specs: dict[str, ViewSpec]
    training_pairs: tuple[str, ...]
    training_patients: tuple[str, ...]


@dataclass
class MofaInferenceResult:
    factors: pd.DataFrame
    factor_variance: pd.DataFrame
    reconstruction: dict[str, pd.DataFrame]
    observation_qc: pd.DataFrame
    pairing_audit: dict[str, Any]
    diagnostics: dict[str, Any]


def _validate(model):
    if not isinstance(model, FrozenMofaModel):
        raise MultiomicsInputError("A reviewed frozen Gaussian MOFA posterior is required.")
    if not 2 <= len(model.view_names) <= 4 or not 1 <= len(model.factor_names) <= 100:
        raise MultiomicsInputError("Frozen model view/factor dimensions exceed the bounded contract.")
    for axis, name in [(model.view_names, 'view'), (model.factor_names, 'factor'),
                       (model.training_pairs, 'training pair'), (model.training_patients, 'training patient')]:
        _string_axis(axis, name)
    if not 4 <= len(model.training_pairs) <= 512 or not model.training_patients:
        raise MultiomicsInputError("Frozen training identities are missing or exceed the product bound.")
    for mapping in [model.loadings, model.loading_second_moments, model.noise_precision,
                    model.preprocessing, model.view_specs]:
        if set(mapping) != set(model.view_names):
            raise MultiomicsInputError("Frozen model molecular axes disagree.")
    if len({s.material for s in model.view_specs.values() if isinstance(s, ViewSpec)}) != 1:
        raise MultiomicsInputError("Frozen views must share the explicitly registered specimen matrix.")
    for name in model.view_names:
        w, w2, tau, prep, spec = (model.loadings[name], model.loading_second_moments[name],
            model.noise_precision[name], model.preprocessing[name], model.view_specs[name])
        if not isinstance(w, pd.DataFrame) or not isinstance(w2, pd.DataFrame) or not isinstance(tau, pd.Series):
            raise MultiomicsInputError("Frozen numeric posterior tables are incomplete.")
        _string_axis(list(w.index), 'frozen feature')
        features = list(w.index)
        if (not 1 <= len(features) <= 5000 or list(w.columns) != list(model.factor_names)
                or not w2.index.equals(w.index) or not w2.columns.equals(w.columns)
                or list(tau.index) != features or prep.get('features') != features
                or prep.get('training_pairs') != list(model.training_pairs)):
            raise MultiomicsInputError("Frozen feature/factor/transform axes disagree.")
        if not isinstance(spec, ViewSpec) or not spec.qc_passed or not spec.batch_reviewed:
            raise MultiomicsInputError("Frozen assay QC and batch declarations are required.")
        if (spec.scale, spec.transform) not in {('transformed', 'identity'), ('positive_linear', 'log2'), ('nonnegative_linear', 'log1p')}:
            raise MultiomicsInputError("Unsupported frozen measurement transform.")
        if prep.get('transform') != spec.transform or not isinstance(prep.get('dropped'), dict):
            raise MultiomicsInputError("Frozen preprocessing is incomplete.")
        for key in ['center', 'scale']:
            if set(prep.get(key, {})) != set(features):
                raise MultiomicsInputError("Frozen feature transforms are incomplete.")
            values = np.array([prep[key][f] for f in features], dtype=float)
            if not np.isfinite(values).all() or (key == 'scale' and (values <= 0).any()):
                raise MultiomicsInputError("Frozen transforms require finite centers and positive scales.")
        if not np.isfinite(prep.get('native_view_scale', np.nan)) or prep['native_view_scale'] <= 0:
            raise MultiomicsInputError("A positive frozen native view scale is required.")
        if any(not pd.api.types.is_numeric_dtype(t) or pd.api.types.is_bool_dtype(t) or pd.api.types.is_complex_dtype(t)
               for t in [*w.dtypes, *w2.dtypes, tau.dtype]):
            raise MultiomicsInputError("Frozen posteriors must be real numeric arrays.")
        a, b, precision = w.to_numpy(float), w2.to_numpy(float), tau.to_numpy(float)
        if not np.isfinite(a).all() or not np.isfinite(b).all() or not np.isfinite(precision).all() or (precision <= 0).any():
            raise MultiomicsInputError("Frozen posteriors contain invalid loading/noise values.")
        if (b - a*a < -1e-10 * np.maximum(1.0, np.abs(b))).any():
            raise MultiomicsInputError("Frozen loading second moments contradict their means.")


def build_frozen_mofa(result: MofaResult, specs: Mapping[str, ViewSpec], pairing: pd.DataFrame) -> FrozenMofaModel:
    """Freeze only newly captured, supported native posterior moments."""
    if (result.diagnostics.get('engine') != 'mofapy2' or result.diagnostics.get('version') != '0.7.5'
            or result.diagnostics.get('branch') != 'cpu_gaussian_single_group'
            or result.diagnostics.get('frozen_posterior_contract') != CONTRACT
            or result.diagnostics.get('converged') is not True):
        raise MultiomicsInputError("Only a converged supported native Gaussian posterior can be frozen; legacy mean-only archives require a new explicit training run.")
    needed = {'pair_id', 'patient_id', 'role'}
    if not needed <= set(pairing.columns):
        raise MultiomicsInputError("Explicit training patient/pair registration is required.")
    training = pairing.loc[pairing.role == 'train', ['pair_id', 'patient_id']].drop_duplicates()
    if training.pair_id.duplicated().any() or set(training.pair_id) != set(result.factors.index):
        raise MultiomicsInputError("Training identities differ from the fitted factor axes.")
    train_pairs = tuple(result.factors.index)
    # A JSON copy also rejects nonfinite preprocessing and avoids caller aliasing.
    preprocessing = json.loads(json.dumps(result.preprocessing, allow_nan=False))
    model = FrozenMofaModel(tuple(result.loadings), tuple(result.factors.columns),
        {k: v.copy(deep=True) for k, v in result.loadings.items()},
        {k: v.copy(deep=True) for k, v in result.loading_second_moments.items()},
        {k: v.copy(deep=True) for k, v in result.noise_precision.items()}, preprocessing,
        dict(specs), train_pairs, tuple(sorted(set(training.patient_id))))
    _validate(model)
    return model


def _metadata(model):
    return {'schema': 'frozen_gaussian_mofa_v1', 'native_version': '0.7.5', 'posterior_contract': CONTRACT,
            'view_names': list(model.view_names), 'factor_names': list(model.factor_names),
            'preprocessing': model.preprocessing, 'view_specs': {v: asdict(model.view_specs[v]) for v in model.view_names},
            'training_pairs': list(model.training_pairs), 'training_patients': list(model.training_patients)}


def _arrays(model):
    arrays = {}
    for i, name in enumerate(model.view_names):
        for key, value in [('W', model.loadings[name]), ('W2', model.loading_second_moments[name]), ('Tau', model.noise_precision[name])]:
            arrays[f'{key}_{i}'] = np.ascontiguousarray(value.to_numpy(), dtype=np.float64)
    return arrays


def frozen_mofa_fingerprint(model):
    _validate(model)
    digest = hashlib.sha256(json.dumps(_metadata(model), sort_keys=True, separators=(',', ':'), allow_nan=False).encode())
    for key, value in _arrays(model).items():
        digest.update(key.encode()); digest.update(str(value.shape).encode()); digest.update(value.tobytes())
    return digest.hexdigest()


def _hash(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def save_frozen_mofa(model, directory, *, cancel_event=None):
    _check_cancel(cancel_event)
    fingerprint = frozen_mofa_fingerprint(model)
    root = Path(directory)
    if not root.is_dir() or root.is_symlink():
        raise MultiomicsInputError("Choose an existing owned model output directory.")
    arrays_path, metadata_path = root/'frozen_mofa.npz', root/'frozen_mofa.json'
    if arrays_path.exists() or metadata_path.exists():
        raise MultiomicsInputError("Frozen model files already exist; previous models cannot be replaced.")
    created = []
    try:
        with arrays_path.open('xb') as stream:
            created.append(arrays_path); np.savez_compressed(stream, **_arrays(model))
        _check_cancel(cancel_event)
        metadata = {**_metadata(model), 'arrays_sha256': _hash(arrays_path), 'model_fingerprint': fingerprint}
        text = json.dumps(metadata, sort_keys=True, indent=2, allow_nan=False)
        if len(text.encode()) > MAX_METADATA or arrays_path.stat().st_size > MAX_ARCHIVE:
            raise MultiomicsInputError("Frozen model archive exceeds the bounded numeric format.")
        if frozen_mofa_fingerprint(model) != fingerprint:
            raise MultiomicsInputError("Training posterior changed while saving; model not published.")
        with metadata_path.open('x', encoding='utf-8') as stream:
            created.append(metadata_path); stream.write(text + '\n')
        _check_cancel(cancel_event)
        if frozen_mofa_fingerprint(model) != fingerprint:
            raise MultiomicsInputError("Training posterior changed while saving; model not published.")
        return {'metadata_path': str(metadata_path), 'arrays_path': str(arrays_path),
                'metadata_sha256': _hash(metadata_path), 'arrays_sha256': metadata['arrays_sha256']}
    except BaseException:
        for path in created: path.unlink(missing_ok=True)
        raise


def _unique_json(pairs):
    result = {}
    for key, value in pairs:
        if key in result: raise MultiomicsInputError("Duplicate frozen metadata keys are forbidden.")
        result[key] = value
    return result


def _load_frozen_mofa(directory, *, cancel_event=None):
    _check_cancel(cancel_event)
    root = Path(directory)
    paths = [root/'frozen_mofa.json', root/'frozen_mofa.npz']
    if any(p.is_symlink() or not p.is_file() for p in [root, *paths] if p != root) or root.is_symlink():
        raise MultiomicsInputError("Frozen model files must be regular local files.")
    meta_path, array_path = paths
    if not 0 < meta_path.stat().st_size <= MAX_METADATA or not 0 < array_path.stat().st_size <= MAX_ARCHIVE:
        raise MultiomicsInputError("Frozen metadata/numeric archive exceeds the bounded format.")
    def invalid(value): raise MultiomicsInputError("Nonfinite frozen metadata is forbidden.")
    metadata = json.loads(meta_path.read_text(), object_pairs_hook=_unique_json, parse_constant=invalid)
    expected = {'schema','native_version','posterior_contract','view_names','factor_names','preprocessing',
                'view_specs','training_pairs','training_patients','arrays_sha256','model_fingerprint'}
    if (set(metadata) != expected or metadata['schema'] != 'frozen_gaussian_mofa_v1'
            or metadata['native_version'] != '0.7.5' or metadata['posterior_contract'] != CONTRACT
            or metadata['arrays_sha256'] != _hash(array_path)):
        raise MultiomicsInputError("Unknown, legacy or changed frozen posterior archive; no precision or prior is inferred.")
    names, factors = metadata['view_names'], metadata['factor_names']
    _string_axis(names, 'frozen view'); _string_axis(factors, 'frozen factor')
    if not 2 <= len(names) <= 4 or not 1 <= len(factors) <= 100:
        raise MultiomicsInputError("Frozen dimensions exceed the bounded format.")
    expected_shapes = {}
    for i, name in enumerate(names):
        features = metadata['preprocessing'][name]['features']
        _string_axis(features, 'frozen feature')
        if not 1 <= len(features) <= 5000: raise MultiomicsInputError("Frozen feature budget exceeded.")
        expected_shapes.update({f'W_{i}': (len(features),len(factors)), f'W2_{i}': (len(features),len(factors)), f'Tau_{i}': (len(features),)})
    # Inspect NPY headers before NumPy can allocate from untrusted advertised shapes.
    with zipfile.ZipFile(array_path) as archive:
        infos = archive.infolist()
        if {x.filename for x in infos} != {k+'.npy' for k in expected_shapes} or len(infos) != len(expected_shapes) or sum(x.file_size for x in infos) > MAX_ARCHIVE:
            raise MultiomicsInputError("Frozen NPZ members exceed or differ from the numeric contract.")
        for info in infos:
            _check_cancel(cancel_event)
            with archive.open(info) as stream:
                version = np.lib.format.read_magic(stream)
                if version == (1,0): shape, fortran, dtype = np.lib.format.read_array_header_1_0(stream)
                elif version == (2,0): shape, fortran, dtype = np.lib.format.read_array_header_2_0(stream)
                else: raise MultiomicsInputError("Unsupported frozen numeric header version.")
                if shape != expected_shapes[info.filename[:-4]] or fortran or dtype != np.dtype('float64') or info.file_size != stream.tell()+int(np.prod(shape))*8:
                    raise MultiomicsInputError("Unsafe or inconsistent frozen numeric dimensions/dtype.")
    weights, moments, precision = {}, {}, {}
    with np.load(array_path, allow_pickle=False) as archive:
        for i, name in enumerate(names):
            features = metadata['preprocessing'][name]['features']
            weights[name] = pd.DataFrame(archive[f'W_{i}'].copy(), index=features, columns=factors)
            moments[name] = pd.DataFrame(archive[f'W2_{i}'].copy(), index=features, columns=factors)
            precision[name] = pd.Series(archive[f'Tau_{i}'].copy(), index=features, name='noise_precision')
    specs = {v: ViewSpec(**{**s, 'metadata_features': tuple(s['metadata_features'])}) for v,s in metadata['view_specs'].items()}
    model = FrozenMofaModel(tuple(names), tuple(factors), weights, moments, precision, metadata['preprocessing'], specs,
                            tuple(metadata['training_pairs']), tuple(metadata['training_patients']))
    if frozen_mofa_fingerprint(model) != metadata['model_fingerprint']:
        raise MultiomicsInputError("Frozen model content fingerprint differs from its saved posterior.")
    _check_cancel(cancel_event)
    return model


def load_frozen_mofa(directory, *, cancel_event=None):
    """Load only bounded, complete JSON/numeric-NPZ posterior contracts."""
    try:
        return _load_frozen_mofa(directory, cancel_event=cancel_event)
    except MultiomicsInputError:
        raise
    except (OSError, ValueError, TypeError, KeyError, zipfile.BadZipFile) as exc:
        raise MultiomicsInputError("Invalid or corrupted frozen posterior format; no model was inferred.") from exc


def _prepare_query(model, views, pairing, specs, max_cells, cancel_event):
    if not views or set(views) != set(specs) or not set(views) <= set(model.view_names):
        raise MultiomicsInputError("Inference requires observed trained views with matching explicit declarations.")
    if any(not isinstance(x, pd.DataFrame) for x in views.values()) or sum(x.size for x in views.values()) > max_cells:
        raise MultiomicsInputError("Query molecular input exceeds the declared dense-cell budget.")
    needed = ['pair_id','view_id','sample_id','patient_id','draw_id','aliquot_id','role']
    if not isinstance(pairing,pd.DataFrame) or pairing.empty or not set(needed) <= set(pairing):
        raise MultiomicsInputError("Explicit query patient/draw/aliquot pairing is required.")
    table = pairing.loc[:,needed].copy()
    if any(table[c].isna().any() or any(not isinstance(v,str) or not v.strip() for v in table[c]) for c in needed):
        raise MultiomicsInputError("Query pairing identities must be explicit nonempty strings.")
    if not set(table.role) <= {'validation','test'} or set(table.view_id) != set(views):
        raise MultiomicsInputError("Frozen inference accepts only registered validation/test observations, never training or unknown views.")
    if (table.duplicated(['pair_id','view_id']).any() or table.duplicated(['view_id','sample_id']).any()
            or table.duplicated(['view_id','patient_id','draw_id','aliquot_id']).any()):
        raise MultiomicsInputError("Duplicate query pair/view/sample/aliquot identities are forbidden.")
    if any(any(rows[c].nunique()!=1 for c in ['patient_id','draw_id','role']) for _,rows in table.groupby('pair_id')) or table.groupby('patient_id').role.nunique().gt(1).any():
        raise MultiomicsInputError("Query patient/draw/role registration conflicts.")
    if set(table.pair_id) & set(model.training_pairs) or set(table.patient_id) & set(model.training_patients):
        raise MultiomicsInputError("Independent factor inference cannot reuse a training patient or pair.")
    pairs = table.drop_duplicates('pair_id').set_index('pair_id').sort_index()
    if not 1 <= len(pairs) <= 512 or len(pairs)*sum(len(model.loadings[v]) for v in model.view_names) > max_cells:
        raise MultiomicsInputError("Query aligned dense-cell/sample budget exceeded.")
    matrices, qc, missing_views = {}, [], {}
    for name in model.view_names:
        _check_cancel(cancel_event)
        prep, reference = model.preprocessing[name], model.view_specs[name]
        features = prep['features']
        if name not in views:
            matrices[name] = pd.DataFrame(np.nan, index=pairs.index, columns=features)
            missing_views[name] = len(pairs)
            continue
        spec, matrix = specs[name], views[name]
        if (not isinstance(spec,ViewSpec) or not spec.qc_passed or not spec.batch_reviewed
                or any(getattr(spec,k)!=getattr(reference,k) for k in ['assay','material','scale','transform'])):
            raise MultiomicsInputError("Query assay/scale/transform must match the frozen model and have explicit QC/batch review.")
        if not isinstance(matrix,pd.DataFrame) or matrix.empty:
            raise MultiomicsInputError("Each observed query view needs a nonempty molecular matrix.")
        _string_axis(matrix.index,'query sample'); _string_axis(matrix.columns,'query feature')
        if any(not pd.api.types.is_numeric_dtype(t) or pd.api.types.is_bool_dtype(t) or pd.api.types.is_complex_dtype(t) for t in matrix.dtypes):
            raise MultiomicsInputError("Query molecular measurements must be real numeric values.")
        values=matrix.to_numpy(float)
        if np.isinf(values).any() or (values==-2147483648).any():
            raise MultiomicsInputError("Infinite query values or missing-value sentinels are forbidden.")
        if set(matrix.columns) - (set(features)|set(prep['dropped'])) or set(spec.metadata_features)&set(matrix.columns):
            raise MultiomicsInputError("Query features contain an unknown namespace or declared metadata; axes cannot be inferred.")
        registration=table.loc[table.view_id==name].set_index('sample_id')
        if set(matrix.index)!=set(registration.index):
            raise MultiomicsInputError("Query matrix sample IDs differ from the explicit pairing table.")
        a=matrix.rename(index=registration.pair_id.to_dict()).reindex(index=pairs.index,columns=features).astype(float)
        if reference.transform=='log2':
            if (a<=0).any().any(): raise MultiomicsInputError("Frozen log2 requires positive observed query measurements.")
            a=np.log2(a)
        elif reference.transform=='log1p':
            if (a<0).any().any(): raise MultiomicsInputError("Frozen log1p requires nonnegative observed query measurements.")
            a=np.log1p(a)
        a=(a-pd.Series(prep['center']))/pd.Series(prep['scale'])/prep['native_view_scale']
        if np.isinf(a.to_numpy()).any(): raise MultiomicsInputError("Frozen query transform overflow; no factors inferred.")
        matrices[name]=a
        missing_views[name]=int(a.isna().all(axis=1).sum())
    for pair in pairs.index:
        for name in model.view_names:
            qc.append({'pair_id':pair,'view_id':name,'observed_features':int(matrices[name].loc[pair].notna().sum()),
                       'trained_features':len(matrices[name].columns)})
        if not any(m.loc[pair].notna().any() for m in matrices.values()):
            raise MultiomicsInputError("A query pair has no measured feature on any retained trained axis; no prior-only factor is published.")
    return matrices,pairs,pd.DataFrame(qc),{'pair_count':len(pairs),'role_counts':pairs.role.value_counts().to_dict(),'missing_view_pairs':missing_views}


def infer_mofa_factors(model, views, pairing, specs, *, max_cells=500_000, max_seconds=120.0, cancel_event=None):
    """Infer only query factors using frozen Gaussian variational moments."""
    _check_cancel(cancel_event)
    fingerprint=frozen_mofa_fingerprint(model)
    if type(max_cells) is not int or max_cells<=0 or isinstance(max_seconds,bool) or not np.isfinite(max_seconds) or not 0<max_seconds<=600:
        raise MultiomicsInputError("Explicit bounded inference time/cell limits are required.")
    deadline=time.monotonic()+max_seconds
    matrices,pairs,qc,audit=_prepare_query(model,views,pairing,specs,max_cells,cancel_event)
    k=len(model.factor_names);means=[];variances=[]
    for pair in pairs.index:
        _check_cancel(cancel_event)
        if time.monotonic()>=deadline: raise MultiomicsInputError("Frozen factor inference time budget exceeded; no partial inference published.")
        precision=np.eye(k);rhs=np.zeros(k)
        for name in model.view_names:
            row=matrices[name].loc[pair].to_numpy(float);mask=np.isfinite(row)
            w=model.loadings[name].to_numpy(float)[mask];w2=model.loading_second_moments[name].to_numpy(float)[mask]
            tau=model.noise_precision[name].to_numpy(float)[mask]
            precision += w.T@(tau[:,None]*w) + np.diag((tau[:,None]*np.maximum(0,w2-w*w)).sum(axis=0))
            rhs += w.T@(tau*row[mask])
        try: mean=np.linalg.solve(precision,rhs)
        except np.linalg.LinAlgError as exc: raise MultiomicsInputError("Frozen posterior precision is not solvable; no alternate fit was used.") from exc
        variance=1.0/np.diag(precision)
        if not np.isfinite(mean).all() or not np.isfinite(variance).all() or (variance<=0).any():
            raise MultiomicsInputError("Frozen inference returned invalid factor moments.")
        means.append(mean);variances.append(variance)
    factors=pd.DataFrame(means,index=pairs.index,columns=model.factor_names)
    factor_variance=pd.DataFrame(variances,index=pairs.index,columns=model.factor_names)
    reconstruction={v:pd.DataFrame(factors.to_numpy()@model.loadings[v].to_numpy().T,index=pairs.index,columns=model.loadings[v].index) for v in model.view_names}
    _check_cancel(cancel_event)
    if frozen_mofa_fingerprint(model)!=fingerprint:
        raise MultiomicsInputError("Frozen model changed during inference; no result is valid.")
    return MofaInferenceResult(factors,factor_variance,reconstruction,qc,audit,{
        'branch':'frozen_gaussian_single_group_factors','scope':'independent_registered_validation_test_pairs',
        'model_fingerprint':fingerprint,'inferred_pairs':len(pairs),'component_count':k,'view_count':len(model.view_names),
        'observed_views':len(views),'observed_cells':int(qc.observed_features.sum()),'training_parameters_updated':False,
        'posterior_contract':CONTRACT,'equations':'Frozen mofapy2 0.7.5 Gaussian Z-node stationary means; E[W2] included; diagonal mean-field variance=1/precision_diagonal.',
        'variance_scope':'Mean-field factor variance, not joint posterior covariance, clinical uncertainty or prediction interval.',
        'missingness':'Only actual observed features enter the equations; original missing inputs are never zero-filled or imputed.',
        'reconstruction_scope':'Model expectation in training-centered/scaled/native-view-scaled domain; not replacement of missing observed data.',
        'clinical_validation':False})
