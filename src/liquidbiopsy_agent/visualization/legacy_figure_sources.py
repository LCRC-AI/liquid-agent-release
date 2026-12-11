"""Read-only recovery of two historical assay displays from explicit CSV outputs.

This module never estimates scores, normalizes a matrix or reads image pixels as
measurements. Rebuilt graphics and their replay source stay in a private cache.
"""
from __future__ import annotations

from dataclasses import dataclass
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path
import shutil
import stat
from typing import Any
from uuid import uuid4

MAX_CSV_BYTES = 50 * 1024**2
MAX_MAPPING_BYTES = 20_000_000
MAX_MARKS = 200_000
CACHE_VERSION = 1


def _read_bytes(path: Path, limit: int, role: str) -> bytes:
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
        with os.fdopen(descriptor, 'rb') as stream:
            details = os.fstat(stream.fileno())
            if not stat.S_ISREG(details.st_mode) or not 0 < details.st_size <= limit:
                raise ValueError(f'{role} must be a nonempty regular file within its size limit.')
            data = stream.read(limit + 1)
    except OSError as error:
        raise ValueError(f'{role} is missing, unreadable or a symbolic link.') from error
    if len(data) > limit:
        raise ValueError(f'{role} exceeds its size limit.')
    return data


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _csv_rows(data: bytes):
    try:
        yield from csv.reader(io.StringIO(data.decode('utf-8-sig'), newline=''), strict=True)
    except (UnicodeError, csv.Error) as error:
        raise ValueError('Legacy coordinate/source CSV is not valid UTF-8 CSV.') from error


def _identities(header: list[str], rows, *, coordinates: bool):
    if not header or header[0] != 'sample_id' or len(header) < 2 or any(not item.strip() for item in header):
        raise ValueError('Legacy CSV requires an explicit sample_id column and named value columns.')
    if len(set(header)) != len(header):
        raise ValueError('Legacy CSV column identities must be unique.')
    labels, values = [], []
    for row in rows:
        if len(row) != len(header) or not row[0].strip():
            raise ValueError('Legacy CSV has an incomplete row or missing sample identity.')
        labels.append(row[0])
        if len(labels) > MAX_MARKS:
            raise ValueError('Legacy coordinate/source row count exceeds its supported limit.')
        if coordinates:
            try:
                numbers = [float(value) if value.strip() else math.nan for value in row[1:]]
            except ValueError as error:
                raise ValueError('Legacy coordinate CSV contains a nonnumeric value.') from error
            if any(math.isinf(value) for value in numbers):
                raise ValueError('Legacy coordinate CSV contains infinite values.')
            values.append(numbers)
    if not labels or len(set(labels)) != len(labels):
        raise ValueError('Legacy CSV sample identities must be nonempty and unique.')
    return labels, values


@dataclass
class _Source:
    image: Path
    coordinate: Path
    kind: str
    labels: list[str]
    features: list[str]
    values: list[list[float]]
    fingerprints: dict[str, str]
    mapping: dict[str, Any] | None
    positions: list[tuple[float, float]]
    indices: list[Any]


def _source(image: str | Path) -> _Source:
    from PIL import Image

    supplied = Path(image)
    if supplied.is_symlink() or supplied.name not in {'projection.png', 'feature_profiles.png'}:
        raise ValueError('Only stored assay projection.png and feature_profiles.png sources are supported.')
    image = supplied.resolve()
    image_bytes = _read_bytes(image, MAX_CSV_BYTES, 'Legacy PNG')
    try:
        with Image.open(io.BytesIO(image_bytes)) as opened:
            size = list(opened.size)
            if opened.format != 'PNG' or min(size) <= 0 or size[0] * size[1] > 40_000_000:
                raise ValueError('Legacy image must be a bounded PNG.')
            opened.verify()
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError('Legacy PNG cannot be decoded safely.') from error
    projection = image.name == 'projection.png'
    coordinate = image.with_name('projection.csv' if projection else 'heatmap_values.csv')
    raw = _read_bytes(coordinate, MAX_CSV_BYTES, 'Legacy coordinate CSV')
    rows = _csv_rows(raw)
    header = next(rows, [])
    if projection and header != ['sample_id', 'PC1', 'PC2']:
        raise ValueError('Stored PCA requires exactly sample_id, PC1 and PC2; no scores are recomputed.')
    labels, values = _identities(header, rows, coordinates=True)
    if projection and any(not math.isfinite(value) for row in values for value in row):
        raise ValueError('Stored PCA scores must all be finite.')
    if not projection and (len(labels) > 30 or not 1 <= len(header) - 1 <= 40):
        raise ValueError('Stored assay heatmap requires at most 30 samples and 40 frozen features.')
    fingerprints = {str(image): _sha(image_bytes), str(coordinate): _sha(raw)}
    sidecar = image.with_suffix('.png.regions.json')
    mapping = None
    indices: list[Any] = []
    positions = [(row[0], row[1]) for row in values] if projection else [
        (float(column), float(row)) for row in range(len(labels)) for column in range(len(header) - 1)]
    if sidecar.exists() or sidecar.is_symlink():
        mapping_bytes = _read_bytes(sidecar, MAX_MAPPING_BYTES, 'Legacy region map')
        try:
            mapping = json.loads(mapping_bytes)
        except (ValueError, UnicodeError) as error:
            raise ValueError('Legacy region map is not valid JSON.') from error
        if not isinstance(mapping, dict) or mapping.get('version') != 1:
            raise ValueError('Legacy recovery requires the original version-one region map.')
        if mapping.get('image_sha256') != fingerprints[str(image)] or mapping.get('size') != size:
            raise ValueError('Legacy image changed since its region map was written.')
        expected_kind = 'samples' if projection else 'cells'
        if mapping.get('kind') != expected_kind:
            raise ValueError('Legacy mapping kind does not match the stored coordinate table.')
        if not projection and mapping.get('display_transform') != 'feature_zscore_brbg':
            raise ValueError('Stored heatmap requires its explicit feature_zscore_brbg display transform.')
        table_name = mapping.get('table')
        if not isinstance(table_name, str) or Path(table_name).name != table_name or not table_name.endswith('.csv'):
            raise ValueError('Legacy map must reference a CSV beside its original figure.')
        table = image.with_name(table_name)
        table_bytes = _read_bytes(table, MAX_CSV_BYTES, 'Legacy mapped source CSV')
        if _sha(table_bytes) != mapping.get('table_sha256'):
            raise ValueError('Legacy mapped source CSV changed since its region map was written.')
        table_rows = _csv_rows(table_bytes)
        table_header = next(table_rows, [])
        table_labels, _ = _identities(table_header, table_rows, coordinates=False)
        row_lookup = {label: index for index, label in enumerate(table_labels)}
        column_lookup = {label: index for index, label in enumerate(table_header[1:])}
        try:
            expected = ({row_lookup[label]: positions[index] for index, label in enumerate(labels)} if projection else {
                (row_lookup[label], column_lookup[feature]): (float(column), float(row))
                for row, label in enumerate(labels) for column, feature in enumerate(header[1:])})
        except KeyError as error:
            raise ValueError('Legacy coordinate identities do not match the mapped source table.') from error
        marks = mapping.get('marks')
        if not isinstance(marks, list) or len(marks) != len(expected) or len(marks) > MAX_MARKS:
            raise ValueError('Legacy map must contain every stored coordinate exactly once.')
        keys = []
        for mark in marks:
            center = mark.get('center') if isinstance(mark, dict) else None
            index = mark.get('index') if isinstance(mark, dict) else None
            parts = index if not projection else [index]
            if (not isinstance(center, list) or len(center) != 2
                    or any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) for value in center)
                    or not 0 <= center[0] <= size[0] or not 0 <= center[1] <= size[1]
                    or not isinstance(parts, list) or len(parts) != (1 if projection else 2)
                    or any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in parts)):
                raise ValueError('Legacy map contains invalid mark centres or source indices.')
            keys.append(index if projection else tuple(index))
        if len(set(keys)) != len(keys) or set(keys) != set(expected):
            raise ValueError('Legacy mark indices do not exactly match the frozen coordinate identities.')
        indices = [mark['index'] for mark in marks]
        positions = [expected[key] for key in keys]
        fingerprints[str(sidecar)] = _sha(mapping_bytes)
        fingerprints[str(table)] = _sha(table_bytes)
    elif not projection:
        raise ValueError('Stored heatmap has no verified display-transform/region source.')
    return _Source(image, coordinate, 'projection' if projection else 'heatmap', labels, header[1:],
                   values, fingerprints, mapping, positions, indices)


def legacy_source_available(image: str | Path) -> bool:
    """Check explicit historical sources without writing files or running analysis."""
    try:
        _source(image)
        return True
    except (ValueError, OSError):
        return False


def _unchanged(source: _Source) -> None:
    for name, expected in source.fingerprints.items():
        limit = MAX_MAPPING_BYTES if name.endswith('.regions.json') else MAX_CSV_BYTES
        if _sha(_read_bytes(Path(name), limit, 'Legacy source')) != expected:
            raise ValueError('Legacy source changed during display preparation; no new basis was published.')


def _draw(source: _Source):
    import numpy as np
    from matplotlib import pyplot as plt
    from matplotlib.patches import Patch
    from .figure_style import PRIMARY, DIVERGING_CMAP, MISSING_COLOR, style_axes, wrap_label

    values = np.asarray(source.values, dtype=float)
    if source.kind == 'projection':
        fig, ax = plt.subplots(figsize=(6, 5), layout='constrained')
        ax.scatter(values[:, 0], values[:, 1], color=PRIMARY, s=38, edgecolor='white', linewidth=.55, zorder=3)
        ax.set(title='Stored PCA scores', xlabel='PC1 score', ylabel='PC2 score')
        fig.supxlabel('Sample identities and scores: projection.csv', fontsize=11)
        style_axes(ax, grid='both')
    else:
        labels = [wrap_label(label, width=30) for label in source.labels]
        height = max(4, .2 * sum(label.count('\n') + 1 for label in labels) + 1.5)
        fig, ax = plt.subplots(figsize=(10, height), layout='constrained')
        cmap = plt.get_cmap(DIVERGING_CMAP).copy(); cmap.set_bad(MISSING_COLOR)
        image = ax.imshow(np.ma.masked_invalid(values), aspect='auto', cmap=cmap,
                          vmin=-3, vmax=3, interpolation='nearest')
        ax.set(title='Stored feature z-scores', yticks=np.arange(len(labels)), yticklabels=labels,
               xticks=[], xlabel='Stored features; identities in heatmap_values.csv')
        fig.colorbar(image, ax=ax, label='Feature z-score (displayed samples)', shrink=.8)
        if np.isnan(values).any():
            ax.legend(handles=[Patch(facecolor=MISSING_COLOR, edgecolor='#7B8791', label='Missing')],
                      loc='upper left', bbox_to_anchor=(0, -.09), fontsize=11)
        style_axes(ax, grid=None)
    return fig, ax


def _prepare(source: _Source, stage: Path) -> Path:
    import numpy as np
    from matplotlib import pyplot as plt
    from PIL import Image
    from .figure_export import save_figure
    from .figure_style import plot_context

    target = stage / 'basis.png'
    with plot_context():
        figure, ax = _draw(source)
        try:
            figure.set_dpi(140)
            save_figure(figure, target, dpi=140)
            if source.mapping is not None:
                pixels = ax.transData.transform(np.asarray(source.positions, dtype=float))
                with Image.open(target) as image:
                    size = list(image.size)
                mapping = {key: source.mapping.get(key) for key in
                           ('table', 'table_sha256', 'kind', 'value_space', 'display_transform')}
                mapping.update(version=3, image_sha256=_sha(target.read_bytes()), size=size,
                               source_figure=str(source.image), source_figure_sha256=source.fingerprints[str(source.image)],
                               source_mapping_sha256=source.fingerprints[str(source.image.with_suffix('.png.regions.json'))],
                               coordinate_source=str(source.coordinate), coordinate_sha256=source.fingerprints[str(source.coordinate)],
                               marks=[{'center': [float(x), float(size[1] - y)], 'index': index}
                                      for (x, y), index in zip(pixels, source.indices, strict=True)],
                               selection_rule='mark centres inside the rectangle; stored coordinates, no scientific recomputation')
                target.with_suffix('.png.regions.json').write_text(json.dumps(mapping, allow_nan=False), encoding='utf-8')
        finally:
            plt.close(figure)
    return target


def prepare_legacy_figure(image: str | Path, cache_directory: str | Path) -> Path:
    """Create/reuse a private display basis, preserving every historical artifact."""
    from filelock import FileLock
    from .figure_export import load_scene
    from .figure_style import STYLE_VERSION

    source = _source(image)
    requested_cache = Path(cache_directory)
    if requested_cache.is_symlink():
        raise ValueError('Legacy cache must not be a symbolic link.')
    cache = requested_cache.resolve()
    if cache == source.image.parent or cache.is_relative_to(source.image.parent):
        raise ValueError('Legacy display cache must be outside the historical result directory.')
    for ancestor in source.image.parents:
        if (ancestor / '.owner.json').is_file():
            if not cache.is_relative_to(ancestor):
                raise ValueError('Legacy display cache must stay in the original conversation.')
            break
    key = _sha(json.dumps({'version': CACHE_VERSION, 'style': STYLE_VERSION, 'sources': source.fingerprints},
                          sort_keys=True).encode())
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    output = cache / key
    with FileLock(str(cache / (key + '.lock')), timeout=10):
        if output.exists() or output.is_symlink():
            if output.is_symlink() or not output.is_dir():
                raise ValueError('Legacy display cache path is not a regular directory.')
            target = output / 'basis.png'
            receipt = json.loads(_read_bytes(output / '.legacy-source.json', 64_000, 'Legacy cache receipt'))
            if (not isinstance(receipt, dict) or receipt.get('sources') != source.fingerprints
                    or receipt.get('basis_sha256') != _sha(_read_bytes(target, MAX_CSV_BYTES, 'Legacy cached PNG'))):
                raise ValueError('Legacy display cache changed; the historical sources remain untouched.')
            mapping = target.with_suffix('.png.regions.json')
            if source.mapping is not None and receipt.get('mapping_sha256') != _sha(_read_bytes(mapping, MAX_MAPPING_BYTES, 'Legacy cached map')):
                raise ValueError('Legacy cached region map changed.')
            load_scene(target)
            _unchanged(source)
            return target
        stage = cache / ('.' + key + '-' + uuid4().hex + '.partial')
        stage.mkdir(mode=0o700)
        published: list[Path] = []
        reserved = False
        try:
            target = _prepare(source, stage)
            _unchanged(source)
            sidecar = target.with_suffix('.png.regions.json')
            receipt = {'version': CACHE_VERSION, 'sources': source.fingerprints,
                       'basis_sha256': _sha(target.read_bytes()),
                       'mapping_sha256': _sha(sidecar.read_bytes()) if sidecar.exists() else None}
            (stage / '.legacy-source.json').write_text(json.dumps(receipt, sort_keys=True), encoding='utf-8')
            output.mkdir(mode=0o700); reserved = True
            for item in [target, *([sidecar] if sidecar.exists() else []), stage / '.legacy-source.json']:
                destination = output / item.name
                with destination.open('xb') as stream:
                    published.append(destination); stream.write(item.read_bytes())
                destination.chmod(0o600)
            return output / target.name
        except BaseException:
            for item in reversed(published):
                item.unlink(missing_ok=True)
            if reserved:
                try: output.rmdir()
                except OSError: pass
            raise
        finally:
            shutil.rmtree(stage)
