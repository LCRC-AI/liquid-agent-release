# SPDX-License-Identifier: MPL-2.0
# Source-derived mathematical implementation of Spectra/Eigen Lanczos and QR.
# Original Spectra copyright (C)2016-2019 Yixuan Qiu.
# Tridiagonal QR: original Eigen copyright (C)2008-2010 Gael Guennebaud,
# (C)2010 Jitse Niesen; Spectra adaptation (C)2016-2019 Yixuan Qiu.
# Real Jacobi Givens: original Eigen copyright (C)2009 Benoit Jacob,
# (C)2009 Gael Guennebaud. Source-derived portions are MPL-2.0.
# Distributed license and notice: third_party/spectra/MPL-2.0.txt and NOTICE.txt.
"""Optional Spectra-source k1 first-expansion initialization, CPU arrays only.

No author reference vector, sign table, view name or R state is read. The source
LCG, Lanczos recurrence and real Jacobi-QR rotations derive orientation directly.
Implicit restart and Lanczos breakdown expansion remain explicitly unsupported.
"""
from __future__ import annotations
from dataclasses import dataclass
import math
from numbers import Integral, Real
import time
from typing import Any
import numpy as np
from scipy.linalg import svd

SOURCE_PROFILE = "mixomics_6_32_spectra_0_16_k1_no_restart_v1"
NUMERICAL_REVISION = "spectra_k1_source_qr_1"


@dataclass(frozen=True)
class InitializationResult:
    loading: np.ndarray
    diagnostics: dict[str, Any]


class InitializerScopeError(ValueError):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(f"Source-compatible initialization unavailable: {reason}.")


def _check(event, deadline):
    if event is not None and event.is_set():
        raise InitializerScopeError("cancelled")
    if time.monotonic() >= deadline:
        raise InitializerScopeError("deadline_exceeded")


def fixed_start(length, *, cancel_event=None, deadline=float("inf")):
    state = 1
    values = []
    for _ in range(length):
        _check(cancel_event, deadline)
        state = (16807 * state) % 2147483647
        values.append(state / 2147483647 - 0.5)
    return np.asarray(values)


def _givens(p, q):
    if q == 0:
        return (-1.0 if p < 0 else 1.0), 0.0
    if p == 0:
        return 0.0, (1.0 if q < 0 else -1.0)
    if abs(p) > abs(q):
        t = q / p
        u = math.sqrt(1.0 + t*t) * (-1.0 if p < 0 else 1.0)
        c = 1.0 / u
        return c, -t*c
    t = p / q
    u = math.sqrt(1.0 + t*t) * (-1.0 if q < 0 else 1.0)
    s = -1.0 / u
    return -t*s, s


def tridiagonal_qr(h, *, cancel_event=None, deadline=float("inf")):
    """Preserve the actual real source rotation direction, no sign reorientation."""
    n = len(h)
    scale = max(float(np.abs(np.diag(h)).max()), float(np.abs(np.diag(h, -1)).max()))
    if scale < np.finfo(float).tiny * 10:
        raise InitializerScopeError("zero_tridiagonal")
    d = np.diag(h).copy() / scale
    e = np.diag(h, -1).copy() / scale
    q = np.eye(n)
    end, start, iterations = n-1, 0, 0
    while end > 0:
        _check(cancel_event, deadline)
        for i in range(start, end):
            _check(cancel_event, deadline)
            if abs(e[i]) <= np.finfo(float).tiny or abs(e[i]) <= (abs(d[i])+abs(d[i+1])) * 2*np.finfo(float).eps:
                e[i] = 0
        while end > 0 and e[end-1] == 0:
            _check(cancel_event, deadline)
            end -= 1
        if end <= 0:
            break
        iterations += 1
        if iterations > 30*n:
            raise InitializerScopeError("qr_nonconvergence")
        start = end-1
        while start > 0 and e[start-1] != 0:
            _check(cancel_event, deadline)
            start -= 1
        td = (d[end-1]-d[end])*0.5
        tail = e[end-1]
        shift = d[end]
        if td == 0:
            shift -= abs(tail)
        else:
            squared = tail*tail
            hyp = math.hypot(td, tail)
            if squared == 0:
                shift -= (tail/(td+(1 if td > 0 else -1)))*(tail/hyp)
            else:
                shift -= squared/(td+(hyp if td > 0 else -hyp))
        x, z = d[start]-shift, e[start]
        for k in range(start, end):
            _check(cancel_event, deadline)
            c, s = _givens(x, z)
            sdk, dkp1 = s*d[k]+c*e[k], s*e[k]+c*d[k+1]
            d[k] = c*(c*d[k]-s*e[k])-s*(c*e[k]-s*d[k+1])
            d[k+1], e[k] = s*sdk+c*dkp1, c*sdk-s*dkp1
            if k > start:
                e[k-1] = c*e[k-1]-s*z
            x = e[k]
            if k < end-1:
                z, e[k+1] = -s*e[k+1], c*e[k+1]
            old_left, old_right = q[:, k].copy(), q[:, k+1].copy()
            q[:, k], q[:, k+1] = c*old_left-s*old_right, s*old_left+c*old_right
    return d*scale, q


def initialize_source_loading(a, *, cancel_event=None, max_seconds=10.0,
                              max_memory_bytes=1073741824) -> InitializationResult:
    """Derive the signed initial loading; unsupported states never fall back.

    A conservative allocation estimate is not an RSS measurement. The caller's
    bounded worker is responsible for terminating a noninterruptible LAPACK call.
    """
    if (isinstance(max_seconds, (bool, np.bool_)) or not isinstance(max_seconds, Real)
            or not math.isfinite(max_seconds) or max_seconds <= 0
            or isinstance(max_memory_bytes, (bool, np.bool_))
            or not isinstance(max_memory_bytes, Integral) or max_memory_bytes <= 0):
        raise InitializerScopeError("invalid_budget")
    deadline = time.monotonic()+max_seconds
    _check(cancel_event, deadline)
    a = np.asarray(a)
    if (a.ndim != 2 or a.shape[0] < 2 or a.shape[1] < 1
            or not np.issubdtype(a.dtype, np.number) or np.iscomplexobj(a)
            or not np.isfinite(a).all()):
        raise InitializerScopeError("invalid_input")
    m, p = a.shape
    dimension = min(m, p)
    estimate = a.size*64+dimension*20*24+20*20*24
    if estimate > max_memory_bytes:
        raise InitializerScopeError("memory_estimate_exceeded")
    a = np.asarray(a, dtype=float)
    diagnostics = {"profile": SOURCE_PROFILE, "numerical_revision": NUMERICAL_REVISION,
        "shape": [m, p], "memory_estimate_bytes": int(estimate),
        "mixomics_version": "6.32.0", "rspectra_version": "0.16-2",
        "source_commit": "985acdcb148cb18a153196cc7567c8a23df8a77e",
        "rspectra_archive_sha256": "a2f149d79519fee79dabe1b174dfb847a916045315d5927a93cc6b005522aa7e",
        "r_rng_seed_used": False, "unsupported_reason": None}
    def result(loading):
        _check(cancel_event, deadline)
        norm = float(np.linalg.norm(loading))
        if (loading.shape != (p,) or not np.isfinite(loading).all()
                or not math.isfinite(norm) or abs(norm-1.0) > 1e-12):
            raise InitializerScopeError("invalid_output")
        return InitializationResult(loading.copy(), diagnostics)
    if p <= 3:
        u, singular, vt = svd(a, full_matrices=False, lapack_driver="gesdd")
        _check(cancel_event, deadline)
        if singular[0] <= np.finfo(float).eps:
            raise InitializerScopeError("zero_direction")
        if len(singular) > 1 and singular[0]-singular[1] <= singular[0]*1e-10:
            raise InitializerScopeError("nonunique_direction")
        diagnostics.update(branch="base_svd_gesdd", svd_calls=1,
            gram_operator_calls=0, initialization="natural_lapack_direction",
            singular_value=float(singular[0]))
        if m >= p:
            return result(vt[0])
        left = u[:, 0]
        return result(a.T @ left / math.sqrt(float(left @ a @ (a.T @ left))))
    ncv = min(dimension, 20)
    if ncv <= 1:
        raise InitializerScopeError("invalid_lanczos_dimension")
    operator_calls = 0
    def op(x):
        nonlocal operator_calls
        _check(cancel_event, deadline)
        operator_calls += 1
        return a.T @ (a @ x) if m > p else a @ (a.T @ x)
    basis, h = np.zeros((dimension, ncv)), np.zeros((ncv, ncv))
    v = fixed_start(dimension, cancel_event=cancel_event, deadline=deadline)
    basis[:, 0] = v / np.linalg.norm(v)
    w = op(basis[:, 0])
    h[0, 0] = basis[:, 0] @ w
    residual = w-basis[:, 0]*h[0, 0]
    beta = float(np.linalg.norm(residual))
    if np.abs(residual).max() < np.finfo(float).eps:
        beta = 0.0
    for i in range(1, ncv):
        _check(cancel_event, deadline)
        if beta < np.finfo(float).tiny*10:
            raise InitializerScopeError("breakdown_expansion_required")
        basis[:, i] = residual/beta
        h[i, i-1] = h[i-1, i] = beta
        w = op(basis[:, i])
        h[i, i] = basis[:, i] @ w
        residual = w-h[i, i-1]*basis[:, i-1]-h[i, i]*basis[:, i]
        beta = float(np.linalg.norm(residual))
        error = basis[:, :i+1].T @ residual
        count = 0
        while count < 5 and np.abs(error).max() > np.finfo(float).eps*beta:
            _check(cancel_event, deadline)
            if beta < np.finfo(float).eps*math.sqrt(dimension):
                beta = 0.0
                residual[:] = 0
                break
            residual -= basis[:, :i+1] @ error
            h[i-1, i] += error[i-1]
            h[i, i-1] = h[i-1, i]
            h[i, i] += error[i]
            beta = float(np.linalg.norm(residual))
            error = basis[:, :i+1].T @ residual
            count += 1
    eigenvalues, ritz = tridiagonal_qr(h, cancel_event=cancel_event, deadline=deadline)
    order = np.argsort(eigenvalues)[::-1]
    index = order[0]
    value = eigenvalues[index]
    if value <= np.finfo(float).eps or value-eigenvalues[order[1]] <= value*1e-10:
        raise InitializerScopeError("nonunique_or_zero_direction")
    if abs(ritz[-1, index])*beta >= 1e-10*max(np.finfo(float).eps**(2/3), abs(value)):
        raise InitializerScopeError("implicit_restart_required")
    vector = basis @ ritz[:, index]
    actual_residual = np.linalg.norm(op(vector)-value*vector)
    if actual_residual >= 1e-10*max(np.finfo(float).eps**(2/3), abs(value)):
        raise InitializerScopeError("gram_residual_failed")
    _check(cancel_event, deadline)
    diagnostics.update(branch="spectra_first_expansion", initialization="fixed_lcg_16807",
        internal_seed=0, initial_lcg_state=1, ncv=ncv, iterations=1,
        gram_operator_calls=operator_calls, eigenvalue=float(value),
        ritz_residual=float(abs(ritz[-1, index])*beta),
        actual_gram_residual=float(actual_residual), implicit_restarts=0,
        breakdown_expansions=0)
    if m > p:
        return result(vector)
    return result(a.T @ vector / math.sqrt(float(vector @ a @ (a.T @ vector))))
