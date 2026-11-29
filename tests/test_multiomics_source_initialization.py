"""Invented mathematical inputs; no R, author payload or clinical validation."""
from threading import Event
import inspect
import numpy as np
import pytest

from liquidbiopsy_agent.analysis import multiomics_source_initialization as source
from liquidbiopsy_agent.analysis.multiomics_supervised_integration import (
    diablo_component, SOURCE_INITIALIZATION_PROFILE, MultiomicsInputError, DiabloOptions, fit_diablo,
)


@pytest.mark.parametrize("matrix", [
    [[-2], [2]], [[-3], [-1], [1], [3]],
    [[-2, 3], [2, -3]], [[-2, 3], [-1, -2], [0, -1], [1, 1], [2, -1]],
    [[-2, 1, 3], [2, -1, -3]],
    [[-3, 2, 0], [-1, 0, 1], [0, -2, 2], [0, 1, -1], [1, 1, -2], [3, -2, 0]],
])
def test_small_feature_and_two_class_geometry_not_rejected(matrix):
    a = np.asarray(matrix, dtype=float)
    result = source.initialize_source_loading(a)
    assert result.loading.shape == (a.shape[1],)
    assert np.linalg.norm(result.loading) == pytest.approx(1, abs=1e-12)
    assert np.linalg.norm(a @ result.loading) == pytest.approx(np.linalg.svd(a, compute_uv=False)[0], abs=1e-12)
    assert result.diagnostics['branch'] == 'base_svd_gesdd'
    assert result.diagnostics['profile'] == source.SOURCE_PROFILE
    assert result.diagnostics['unsupported_reason'] is None


@pytest.mark.parametrize('shape', [(17, 8), (8, 17)])
def test_first_expansion_real_leading_direction_and_metadata(shape):
    a = np.random.default_rng(734).normal(size=shape)
    before = a.copy()
    result = source.initialize_source_loading(a)
    np.testing.assert_array_equal(a, before)
    assert np.linalg.norm(a @ result.loading) == pytest.approx(np.linalg.svd(a, compute_uv=False)[0], rel=1e-10)
    assert result.diagnostics['branch'] == 'spectra_first_expansion'
    assert result.diagnostics['ncv'] == 8
    assert result.diagnostics['iterations'] == 1
    assert result.diagnostics['initial_lcg_state'] == 1
    assert result.diagnostics['r_rng_seed_used'] is False
    assert result.diagnostics['implicit_restarts'] == 0
    assert result.diagnostics['actual_gram_residual'] < 1e-8


@pytest.mark.parametrize('field,value', [
    ('max_seconds', True), ('max_seconds', np.nan), ('max_seconds', np.inf),
    ('max_seconds', -1), ('max_seconds', '10'),
    ('max_memory_bytes', True), ('max_memory_bytes', np.inf),
    ('max_memory_bytes', np.nan), ('max_memory_bytes', 1.5), ('max_memory_bytes', 0),
])
def test_invalid_budgets_rejected_before_native_math(field, value, monkeypatch):
    monkeypatch.setattr(source, 'svd', lambda *a, **k: pytest.fail('SVD must not be called'))
    with pytest.raises(source.InitializerScopeError) as error:
        source.initialize_source_loading(np.array([[-1.], [1.]]), **{field: value})
    assert error.value.reason == 'invalid_budget'


@pytest.mark.parametrize('matrix', [np.array([[np.nan], [1.]]), np.array([[np.inf], [1.]]),
    np.array([[1j], [2j]]), np.array([[True], [False]]), np.ones((1, 2)), np.ones((2, 0))])
def test_invalid_dense_inputs_are_not_coerced(matrix):
    with pytest.raises(source.InitializerScopeError, match='invalid_input'):
        source.initialize_source_loading(matrix)


def test_admission_cancel_and_resource_limits_do_not_produce_loadings():
    event = Event(); event.set()
    with pytest.raises(source.InitializerScopeError, match='cancelled'):
        source.initialize_source_loading(np.ones((4, 2)), cancel_event=event)
    with pytest.raises(source.InitializerScopeError, match='memory_estimate_exceeded'):
        source.initialize_source_loading(np.ones((4, 2)), max_memory_bytes=1)
    with pytest.raises(source.InitializerScopeError, match='deadline_exceeded'):
        source.initialize_source_loading(np.ones((4, 2)), max_seconds=1e-100)


def test_unique_direction_and_unimplemented_restart_have_explicit_gates():
    with pytest.raises(source.InitializerScopeError, match='zero_direction'):
        source.initialize_source_loading(np.zeros((2, 1)))
    with pytest.raises(source.InitializerScopeError, match='nonunique_direction'):
        source.initialize_source_loading(np.array([[1, 0], [-1, 0], [0, 1], [0, -1]]))
    with pytest.raises(source.InitializerScopeError, match='breakdown_expansion_required'):
        source.initialize_source_loading(np.eye(30))
    with pytest.raises(source.InitializerScopeError, match='implicit_restart_required'):
        source.initialize_source_loading(np.diag(np.linspace(1., 2., 30)))


def test_qr_cancel_inside_rotation_not_only_outer_loop():
    class RotationCancel:
        reached = False
        def is_set(self):
            caller = inspect.currentframe().f_back.f_back
            self.reached = caller.f_code.co_name == 'tridiagonal_qr' and 'k' in caller.f_locals
            return self.reached
    event = RotationCancel()
    h = np.diag([2., 5., 3., 7.]) + np.diag([.3, .7, .2], 1) + np.diag([.3, .7, .2], -1)
    with pytest.raises(source.InitializerScopeError, match='cancelled'):
        source.tridiagonal_qr(h, cancel_event=event)
    assert event.reached


def test_reorthogonalization_inner_pass_cancel():
    class ReorthogonalizationCancel:
        reached = False
        def is_set(self):
            caller = inspect.currentframe().f_back.f_back
            self.reached = caller.f_code.co_name == 'initialize_source_loading' and 'count' in caller.f_locals
            return self.reached
    event = ReorthogonalizationCancel()
    with pytest.raises(source.InitializerScopeError, match='cancelled'):
        source.initialize_source_loading(np.random.default_rng(734).normal(size=(17, 8)), cancel_event=event)
    assert event.reached


def test_invalid_native_output_is_rejected_instead_of_normalized(monkeypatch):
    monkeypatch.setattr(source, 'svd', lambda *args, **kw: (np.zeros((2, 1)), np.array([2.]), np.array([[2.]])))
    with pytest.raises(source.InitializerScopeError, match='invalid_output'):
        source.initialize_source_loading(np.array([[-1.], [1.]]))


def test_explicit_profile_collects_real_audit_and_unknown_profile_never_falls_back():
    x = np.array([-3., -1., 1., 3.])[:, None]
    audit = []
    w, scores, objective, converged = diablo_component([x, 2*x, x], np.ones((3, 3))-np.eye(3), [1, 1, 1],
        initialization_profile=SOURCE_INITIALIZATION_PROFILE, initialization_audit=audit)
    assert converged and len(audit) == 3 and all(v['profile'] == source.SOURCE_PROFILE for v in audit)
    assert np.isfinite(scores).all() and objective
    with pytest.raises(MultiomicsInputError, match='no automatic fallback'):
        diablo_component([x, x], np.ones((2, 2))-np.eye(2), [1, 1], initialization_profile='guess')


@pytest.mark.parametrize('seconds,memory', [(True, 1024), (float('inf'), 1024), (1, True), (1, 1024.5)])
def test_public_component_and_worker_admission_preserve_budget_types(seconds, memory):
    x = np.array([-1., 1.])[:, None]
    with pytest.raises(MultiomicsInputError, match='Invalid source-initialization budget'):
        diablo_component([x, x], np.ones((2, 2))-np.eye(2), [1, 1],
            initialization_profile=SOURCE_INITIALIZATION_PROFILE,
            initialization_max_seconds=seconds, initialization_max_memory_bytes=memory)
    # Rejected before process creation or needing any molecular input.
    with pytest.raises(MultiomicsInputError, match='Invalid source-initialization budget'):
        fit_diablo({}, None, {}, None, design=np.zeros((2, 2)), keep_x={},
            options=DiabloOptions(initialization_profile=SOURCE_INITIALIZATION_PROFILE,
                max_seconds=seconds, max_memory_bytes=memory))
