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
    from .figure_export import save_figure
    save_figure(fig, path, dpi=dpi, bbox_inches=bbox, facecolor='white')
    pixels = ax.transData.transform(np.asarray(xy).reshape(-1, 2))
    marks = []
    for (x, y), index in zip(pixels, indices, strict=True):
        if np.isfinite([x, y]).all():
            marks.append({'center': [float(x - bbox.x0*dpi), float(bbox.y1*dpi-y)], 'index': index})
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


def copy_replayed_mapping(source_image, target_image):
    """Bind uniformly replayed geometry to the unchanged original source table.

    Version two avoids copying a potentially very large scientific matrix into
    every export run. Consumers validate the original figure and map in the same
    conversation; a new image never borrows stale pixel coordinates.
    """
    from PIL import Image
    original=Path(source_image).resolve();target=Path(target_image).resolve()
    sidecar=original.with_suffix(original.suffix+'.regions.json')
    if not sidecar.is_file():return None
    data=json.loads(sidecar.read_text())
    if data.get('image_sha256')!=digest(original):raise ValueError('Source figure map is stale; export refused.')
    with Image.open(original) as image:old_size=list(image.size)
    with Image.open(target) as image:new_size=list(image.size)
    if data.get('size')!=old_size:raise ValueError('Source figure dimensions no longer match the map.')
    from .figure_export import load_scene
    old_scene,_=load_scene(original);new_scene,_=load_scene(target)
    old_extent=old_scene['crop_pixels'][2:4];new_extent=new_scene['crop_pixels'][2:4]
    payload={**data,'version':2,'source_figure':str(original),'source_figure_sha256':digest(original),
        'source_mapping_sha256':digest(sidecar),'image_sha256':digest(target),'size':new_size,
        'source_crop_size':old_extent,'target_crop_size':new_extent,
        'marks':[{'center':[m['center'][0]*new_extent[0]/old_extent[0],m['center'][1]*new_extent[1]/old_extent[1]],
                  'index':m['index']} for m in data['marks']],
        'selection_rule':'mark centres inside the rectangle; frozen display replay, no scientific recomputation'}
    output=target.with_suffix(target.suffix+'.regions.json');output.write_text(json.dumps(payload),encoding='utf-8')
    return output
