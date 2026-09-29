"""Versioned, local-only mark provenance for static Matplotlib figures.

Selection includes mark centres, not labels, legends, error bars or pixels inferred
by a vision model. Tables remain beside the figure so atomic run renames are safe.
"""
from pathlib import Path
import hashlib
import json
import numpy as np


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def save_mapped_figure(fig, path, ax, xy, indices, table, *, kind='rows', matrix=None, dpi=140, display_transform=None):
    """indices are zero-based table rows, or [row,column] for matrix cells.

    matrix is an optional original-scale sample-by-feature table. Row/column
    indices always refer to that table when supplied; display transforms stay in
    the PNG and are never mistaken for original measurements.
    """
    path, table = Path(path), Path(table)
    if table.parent.resolve() != path.parent.resolve():
        raise ValueError('Mapped table must be beside its figure.')
    fig.set_dpi(dpi)
    fig.canvas.draw()
    bbox = fig.get_tightbbox(fig.canvas.get_renderer()).padded(0.1)
    pixels = ax.transData.transform(np.asarray(xy).reshape(-1, 2))
    marks = []
    for (x, y), index in zip(pixels, indices, strict=True):
        if np.isfinite([x, y]).all():
            marks.append({'center': [float(x - bbox.x0*dpi), float(bbox.y1*dpi-y)], 'index': index})
    fig.savefig(path, dpi=dpi, bbox_inches=bbox, facecolor='white')
    from PIL import Image
    with Image.open(path) as image:
        size = list(image.size)
    source = Path(matrix) if matrix else table
    if source.parent.resolve() != path.parent.resolve():
        raise ValueError('Mapped source must be beside its figure.')
    payload = {'version': 1, 'image_sha256': digest(path), 'size': size,
               'table': source.name, 'table_sha256': digest(source), 'kind': kind,
               'value_space': 'original source matrix' if matrix else 'exported plotted table',
               'display_transform': display_transform,
               'selection_rule': 'mark centres inside the rectangle', 'marks': marks}
    path.with_suffix(path.suffix+'.regions.json').write_text(json.dumps(payload), encoding='utf-8')
