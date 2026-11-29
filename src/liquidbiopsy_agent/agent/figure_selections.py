"""Owned immutable figure crops, exact local selectors and bounded follow-up.

Never infer rows from a screenshot. A verified export map is the only source of
selectors. Raw identifiers and measurements stay local; tools disclose aggregates.
"""
from pathlib import Path
from uuid import uuid4
import io
import hashlib
import json
import math
import shutil
from PIL import Image
from .conversations import ConversationStore, _LOCK
from .image_inputs import image_bytes, owned_image
from liquidbiopsy_agent.visualization.figure_regions import digest


def _root(thread):
    record=ConversationStore().read(thread)
    if not record or record.get('status')!='active':
        raise ValueError('Selection requires an active conversation.')
    return Path(record['output_root']).resolve()


def _owned(thread, path):
    path = Path(path).resolve()
    if not path.is_relative_to(_root(thread)) or not path.is_file():
        raise ValueError('Figure data must belong to this conversation.')
    return path


def _mapping(thread, figure, _depth=0):
    if _depth>8:raise ValueError('Figure export reference chain is too deep.')
    sidecar = figure.with_suffix(figure.suffix+'.regions.json')
    if not sidecar.exists():
        return None
    _owned(thread, sidecar)
    if sidecar.stat().st_size > 20_000_000:
        raise ValueError('Figure map exceeds the supported size.')
    data = json.loads(sidecar.read_text())
    if data.get('version') not in {1,2,3} or data.get('image_sha256') != digest(figure):
        raise ValueError('Figure changed since its data map was saved. Regenerate it before selecting data.')
    name = data.get('table', '')
    if not name or Path(name).name != name:
        raise ValueError('Invalid figure table reference.')
    if data.get('version') in {2,3}:
        original=_owned(thread,data.get('source_figure',''))
        original_sidecar=original.with_suffix(original.suffix+'.regions.json')
        if original==figure or digest(original)!=data.get('source_figure_sha256') or digest(original_sidecar)!=data.get('source_mapping_sha256'):
            raise ValueError('The original figure or mapping changed; export selections are unavailable.')
        parent=_mapping(thread,original,_depth+1)
        if not parent or any(data.get(k)!=parent.get(k) for k in ('table','table_sha256','kind','display_transform')):
            raise ValueError('The replayed mapping does not match its original data contract.')
        marks=data.get('marks',[]);old=parent['marks'];width,height=data.get('size',[0,0]);ow,oh=parent['size']
        if data.get('version')==2 and 'source_crop_size' in data:
            from liquidbiopsy_agent.visualization.figure_export import load_scene
            original_scene,_=load_scene(original);new_scene,_=load_scene(figure)
            if data['source_crop_size']!=original_scene['crop_pixels'][2:4] or data.get('target_crop_size')!=new_scene['crop_pixels'][2:4]:
                raise ValueError('The replayed map no longer matches its frozen geometry.')
            ow,oh=data['source_crop_size'];width,height=data['target_crop_size']
        if data.get('version')==3:
            coordinates=_owned(thread,data.get('coordinate_source',''))
            if coordinates.parent!=original.parent or coordinates.name not in {'projection.csv','heatmap_values.csv'} or digest(coordinates)!=data.get('coordinate_sha256'):
                raise ValueError('The saved historical coordinates changed; selections are unavailable.')
        if len(marks)!=len(old) or not all(m.get('index')==p['index'] and isinstance(m.get('center'),list) and len(m['center'])==2 and all(isinstance(v,(int,float)) and math.isfinite(v) for v in m['center']) and (data.get('version')==3 or (abs(m['center'][0]-p['center'][0]*width/ow)<1e-5 and abs(m['center'][1]-p['center'][1]*height/oh)<1e-5)) for m,p in zip(marks,old)):
            raise ValueError('The replayed mark positions or indices changed.')
        data['_table_path']=str(_mapped_table(thread,original,parent))
    table = _mapped_table(thread,figure,data)
    if digest(table) != data.get('table_sha256'):
        raise ValueError('Figure source table changed. Regenerate the figure before selecting data.')
    if data.get('kind') not in {'rows','cells','columns','samples'}:
        raise ValueError('Unsupported figure mapping.')
    marks=data.get('marks')
    if not isinstance(marks,list) or len(marks)>200000 or not isinstance(data.get('size'),list) or len(data['size'])!=2:
        raise ValueError('Invalid or oversized figure map.')
    for mark in marks:
        center=mark.get('center') if isinstance(mark,dict) else None
        if not isinstance(center,list) or len(center)!=2 or any(not isinstance(v,(int,float)) or not math.isfinite(v) for v in center):
            raise ValueError('Invalid figure mark coordinates.')
        indices=mark.get('index')
        if data['kind']=='cells':
            if not isinstance(indices,list) or len(indices)!=2:raise ValueError('Invalid cell mapping.')
        else:indices=[indices]
        if any(isinstance(i,bool) or not isinstance(i,int) or i<0 for i in indices):raise ValueError('Invalid figure data indices.')
    return data


def _mapped_table(thread,figure,mapping):
    return _owned(thread,mapping['_table_path']) if mapping.get('_table_path') else _owned(thread,Path(figure).parent/mapping['table'])


def crop(thread, figure, bounds):
    with _LOCK:
        if (ConversationStore().read(thread) or {}).get('status')!='active':
            raise ValueError('Open an active conversation before selecting a figure.')
        return _crop(thread,figure,bounds)


def _crop(thread, figure, bounds):
    figure = _owned(thread, figure)
    # Read original oriented pixels; the browser also displays the oriented image.
    original_hash = digest(figure)
    content = image_bytes(figure)
    with Image.open(io.BytesIO(content)) as image:
        w,h = image.size
        if not isinstance(bounds,(list,tuple)) or len(bounds)!=4 or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) for x in bounds):
            raise ValueError('Provide four finite pixel coordinates.')
        x0,y0,x1,y1 = bounds
        if not (0<=x0<x1<=w and 0<=y0<y1<=h) or x1-x0<4 or y1-y0<4:
            raise ValueError('Select a region at least four pixels wide and high inside the figure.')
        mapping = _mapping(thread, figure)
        if mapping and mapping['size'] != [w,h]:
            raise ValueError('Figure orientation or dimensions no longer match its data map.')
        indices = []
        if mapping:
            indices = [m['index'] for m in mapping['marks'] if x0<=m['center'][0]<=x1 and y0<=m['center'][1]<=y1]
        output = io.BytesIO()
        image.crop((math.floor(x0),math.floor(y0),math.ceil(x1),math.ceil(y1))).save(output,format='PNG')
    if digest(figure)!=original_hash:
        raise ValueError('Figure changed during selection; try again.')
    folder = _root(thread)/'uploads';folder.mkdir(parents=True,exist_ok=True)
    identifier = uuid4().hex
    target = folder/f'selection-{identifier}.png'
    target.write_bytes(output.getvalue())
    record = {'id':identifier,'figure':str(figure),'figure_sha256':original_hash,'bounds':bounds,
              'image':str(target),'crop_sha256':digest(target),'mapping':mapping and {k:v for k,v in mapping.items() if k!='marks'},
              'indices':indices}
    try:
        target.with_suffix('.selection.json').write_text(json.dumps(record),encoding='utf-8')
    except BaseException:
        target.unlink(missing_ok=True)
        target.with_suffix('.selection.json').unlink(missing_ok=True)
        raise
    return {'conversation_id':thread,'name': f'{figure.stem[:100]} region {identifier[:6]}.png', 'path':str(target),'size_bytes':target.stat().st_size,'mime':'image/png',
            'selection': summary(record)}


def summary(record):
    mapping=record.get('mapping')
    count=len(record['indices'])
    return {'figure_id': 'figure:' + hashlib.sha256(str(record['figure']).encode()).hexdigest()[:16],
            'source_table_id': ('table:' + hashlib.sha256(str(mapping.get('_table_path') or Path(record['figure']).parent/mapping['table']).encode()).hexdigest()[:16]) if mapping else None,
            'selection_id':record['id'],'mapping_status':'exact' if count else 'image_only',
            'selected_marks':count,'unit':mapping['kind'] if mapping else None,
            'value_space': mapping.get('value_space','exported table') if mapping else None,
            'display_scale': ('Per-feature z-scores across the displayed samples, clipped to [-3, 3]. BrBG: brown is negative, pale is near zero, teal is positive; grey is missing. These colours are not raw counts or significance.' if mapping and mapping.get('display_transform')=='feature_zscore_brbg' else 'Display transform not recorded. Source-table aggregates do not establish the colour or coordinate scale; do not infer it from raw values.'),
            'selection_rule':'mark centres inside the rectangle',
            'note': 'Mapped source-table values can be inspected locally; value_space identifies their scale.' if count else 'No mapped data marks in this region. Explain the image; do not infer a data subset.'}


def read(thread, identifier):
    if len(identifier)!=32 or any(c not in '0123456789abcdef' for c in identifier):
        raise ValueError('Invalid selection ID.')
    image = owned_image(thread,str(_root(thread)/'uploads'/f'selection-{identifier}.png'))
    if not image.is_file() or not image.with_suffix('.selection.json').is_file():
        raise ValueError('Selection is unavailable in this conversation.')
    record=json.loads(image.with_suffix('.selection.json').read_text())
    figure=_owned(thread,record['figure'])
    if digest(figure)!=record['figure_sha256'] or digest(image)!=record['crop_sha256']:
        raise ValueError('The selected figure or crop changed; make a new selection.')
    mapping=_mapping(thread,figure)
    if record.get('mapping') and (not mapping or mapping['table_sha256']!=record['mapping']['table_sha256']):
        raise ValueError('Selection source data changed; make a new selection.')
    return record


def image_context(thread, paths):
    result=[]
    for path in paths:
        image=owned_image(thread,path)
        if image.name.startswith('selection-') and image.with_suffix('.selection.json').exists():
            result.append(summary(read(thread,image.stem.removeprefix('selection-'))))
    return result


def selected_frame(thread, record):
    import pandas as pd
    if not record['indices'] or not record['mapping']:
        raise ValueError('This image region has no exact data selection. Choose mapped marks before requesting subset analysis.')
    mapping=record['mapping']; table=_mapped_table(thread,Path(record['figure']),mapping)
    if table.stat().st_size>256_000_000:
        raise ValueError('Selected source exceeds the interactive table limit.')
    if digest(table)!=mapping['table_sha256']:
        raise ValueError('Selected source data changed; make a new selection.')
    header=pd.read_csv(table,nrows=0).columns
    id_columns={str(c):str for c in header if c in {'sample_id','feature_id','file_name','target','region_name'}}
    if mapping['kind'] in {'cells','columns','samples'}:id_columns[str(header[0])]=str
    frame=pd.read_csv(table,index_col=0 if mapping['kind'] in {'cells','columns','samples'} else None,dtype=id_columns)
    if digest(table)!=mapping['table_sha256']:
        raise ValueError('Selected source data changed during reading; retry with a new selection.')
    if mapping['kind'] in {'rows','samples'}:
        return frame.iloc[sorted(set(record['indices']))].copy()
    if mapping['kind']=='columns':
        return frame.iloc[:,sorted(set(record['indices']))].copy()
    pairs=record['indices'];rows=sorted({r for r,c in pairs});cols=sorted({c for r,c in pairs})
    selected=frame.iloc[rows,cols].copy()
    # Preserve exactly selected cells; do not turn an irregular mask into a full
    # rectangular cohort. Missing / unselected entries remain missing.
    allowed={tuple(p) for p in pairs}
    for i,r in enumerate(rows):
        for j,c in enumerate(cols):
            if (r,c) not in allowed:selected.iloc[i,j]=float('nan')
    return selected


def inspect(thread, identifier, *, execute=False):
    import pandas as pd
    from .privacy import summarize_artifact
    record=read(thread,identifier)
    result=summary(record)
    if not record['indices']:return result
    frame=selected_frame(thread,record)
    numeric=frame.select_dtypes(include='number').replace([float('inf'),-float('inf')],float('nan'))
    aggregates=[]
    for i in range(min(24,len(numeric.columns))):
        values=numeric.iloc[:,i].dropna()
        item={'column_id':i,'finite_count':len(values)}
        if len(values)>=2:item.update(mean=float(values.mean()),standard_deviation=float(values.std()))
        aggregates.append(item)
    result['column_aggregates']=aggregates
    result['column_aggregate_scope'] = f'First {len(aggregates)} of {len(numeric.columns)} numeric columns only; do not extrapolate these per-column summaries.'
    # A bounded column preview cannot establish the full selection's range.
    # Compute whole-selection aggregates locally without disclosing identifiers.
    if numeric.count().sum():
        result['whole_selection_numeric_summary'] = {
            'minimum': float(numeric.min().min()), 'maximum': float(numeric.max().max()),
            'zero_measurements': int((numeric == 0).sum().sum()),
            'finite_measurements': int(numeric.count().sum()),
        }
    result.update(rows=len(frame),columns=len(frame.columns),finite_measurements=int(numeric.count().sum()),
                  analysis_scope='Descriptive only; no group labels, causal claims or significance tests inferred from a visual selection.')
    if execute:
        if numeric.empty or not numeric.shape[1]:
            raise ValueError('The selected data contains no numeric measurements for descriptive analysis.')
        parent=Path(record['figure']).parent/'selection_analysis'
        identifier_out=uuid4().hex
        folder=parent/('.pending-'+identifier_out)
        destination=parent/identifier_out
        folder.mkdir(parents=True)
        try:
            subset=folder/'selected_data.csv'
            frame.to_csv(subset,index=record['mapping']['kind']!='rows')
            stats=folder/'descriptive_statistics.csv';numeric.describe().to_csv(stats)
            provenance=folder/'selection_provenance.json';provenance.write_text(json.dumps(record,indent=2))
            report=folder/'selection_report.md'
            report.write_text(f'# Selected figure data\n\nSelection: `{identifier}`\n\n{len(frame)} rows, {len(frame.columns)} columns; {int(numeric.count().sum())} finite numeric values.\n\n'+
                              '## Scope\n\nExact exported mark centres within the selected region. Original-scale source values are used where the figure declares a source matrix. No unselected rows or cells are added.\n\n'+
                              'This is descriptive, exploratory follow-up. Selection based on a displayed result can bias subsequent inference. No differential model, patient grouping, clinical conclusion or full-cohort rerun was performed.\n\n'+
                              '[Selected data](selected_data.csv) · [Descriptive statistics](descriptive_statistics.csv) · [Provenance](selection_provenance.json)\n')
            result['numeric_summary']=summarize_artifact(subset)
            generated = [p.name for p in (subset,stats,provenance,report)]
            folder.rename(destination)
            result['generated_files']=[str(destination/name) for name in generated]
        except BaseException:
            shutil.rmtree(folder,ignore_errors=True)
            raise
    else:
        # No file writes during inspection; only bounded scalar aggregates.
        values=numeric.to_numpy().ravel();values=values[pd.notna(values)]
        if len(values):result['numeric_range']={'min':float(values.min()),'max':float(values.max())}
    return result
