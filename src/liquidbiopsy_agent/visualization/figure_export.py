"""Frozen display scenes and presentation-only exports; never fit or reanalyse.

Only a scene digest is placed in PNG metadata. Private scene data live under the
conversation's owned output tree, outside strict scientific artifact manifests.
Matplotlib is loaded lazily to preserve optional-dependency/schema imports.
"""
from __future__ import annotations
import base64
import gzip
import hashlib
import io
import json
import os
import re
from pathlib import Path
from uuid import uuid4

MAX_SCENE_BYTES = 96 * 1024**2
MAX_EXPORT_PIXELS = 40_000_000
MAX_PUBLICATION_PIXELS = 100_000_000
SCENE_TAG = 'LiquidFigureScene'


def source_root(path):
    path=Path(path).resolve()
    for ancestor in path.parents:
        if (ancestor/'.owner.json').is_file():return ancestor/'.figure_sources'
    # Standalone adapters nest a native worker inside their private staging
    # directory, then flatten its plots into the eventual result directory.
    # Use the same cache as the final image, outside the scientific artifact set.
    cache_parent = path.parent.parent
    while re.fullmatch(r"\.(?:.+\.(?:adapter|owned)|exai-task)-[0-9a-f]{32}", cache_parent.name):
        cache_parent = cache_parent.parent
    return cache_parent / '.figure_sources'


def _json_bytes(value):
    def scalar(item):
        if hasattr(item,'item'):return item.item()
        raise TypeError(f'Unsupported frozen display value: {type(item).__name__}')
    return json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False,default=scalar).encode('utf-8')


def _rgba(color, alpha=None):
    from matplotlib.colors import to_rgba
    value=list(to_rgba(color))
    if alpha is not None:value[3]=float(alpha)
    return value


def _capture(fig, bbox, dpi):
    """Record final renderer primitives, including ticks, paths, masks and text.

    This is a frozen display list, not reconstructed scientific observations.
    Original numerical tables remain authoritative and are never inferred here.
    """
    import numpy as np
    from matplotlib.backend_bases import RendererBase
    from matplotlib.backends.backend_agg import RendererAgg
    from PIL import Image
    width,height=fig.bbox.size
    delegate=RendererAgg(int(width),int(height),dpi)
    records=[]
    class Recorder(RendererBase):
        def __init__(self):
            super().__init__();self._raster_depth=0;self._rasterizing=False
        def points_to_pixels(self,points):return delegate.points_to_pixels(points)
        def get_text_width_height_descent(self,*args,**kwargs):return delegate.get_text_width_height_descent(*args,**kwargs)
        def get_canvas_width_height(self):return width,height
        def flipy(self):return True
        def option_image_nocomposite(self):return True
        def option_scale_image(self):return False
        def _gc(self,gc):
            clip=gc.get_clip_rectangle()
            return {'color':_rgba(gc.get_rgb()),'linewidth':float(gc.get_linewidth()),
                'alpha':gc.get_alpha(),'dashes':gc.get_dashes(),
                'capstyle':gc.get_capstyle(),'joinstyle':gc.get_joinstyle(),
                'clip':list(clip.bounds) if clip is not None else None,
                'hatch':gc.get_hatch()}
        def draw_path(self,gc,path,transform,rgbFace=None):
            vertices=transform.transform(path.vertices)
            # Non-finite path vertices are explicit gaps, never zero-filled.
            vertices=[[float(x) if np.isfinite(x) else None,float(y) if np.isfinite(y) else None] for x,y in vertices]
            records.append({'type':'path','vertices':vertices,'codes':path.codes.tolist() if path.codes is not None else None,
                'face':_rgba(rgbFace) if rgbFace is not None else None,'gc':self._gc(gc)})
        def draw_image(self,gc,x,y,im,transform=None):
            array=np.asarray(im,dtype=np.uint8);stream=io.BytesIO();Image.fromarray(array).save(stream,format='PNG')
            records.append({'type':'image','x':float(x),'y':float(y),'width':int(array.shape[1]),'height':int(array.shape[0]),
                'png':base64.b64encode(stream.getvalue()).decode('ascii'),'gc':self._gc(gc)})
        def draw_text(self,gc,x,y,s,prop,angle,ismath=False,mtext=None):
            records.append({'type':'text','x':float(x),'y':float(height-y),'text':str(s),'angle':float(angle),
                'font':{'family':prop.get_family(),'size':float(prop.get_size_in_points()),'weight':prop.get_weight(),
                    'style':prop.get_style(),'variant':prop.get_variant(),'stretch':prop.get_stretch()},'gc':self._gc(gc)})
    recorder=Recorder();fig.draw(recorder)
    from .figure_style import FONT_REFERENCE_SIZE,STYLE_VERSION
    return {'version':1,'style_version':STYLE_VERSION,'font_reference_size':FONT_REFERENCE_SIZE,
        'kind':'frozen_matplotlib_display','dpi':float(dpi),
        'canvas_pixels':[float(width),float(height)],'crop_pixels':[float(v*dpi) for v in bbox.bounds],
        'size_inches':[float(v) for v in fig.get_size_inches()],
        'axes':[{'title':ax.get_title(),'xlabel':ax.get_xlabel(),'ylabel':ax.get_ylabel(),
            'xlim':list(map(float,ax.get_xlim())),'ylim':list(map(float,ax.get_ylim())),
            'xscale':ax.get_xscale(),'yscale':ax.get_yscale()} for ax in fig.axes],
        'records':records,'scientific_processing':'none; final display primitives only; source numerical results remain authoritative'}


def save_figure(fig,path,*,dpi=None,bbox_inches=None,_pixel_budget=MAX_EXPORT_PIXELS,**kwargs):
    """Save a preview and its private, bounded replay source without global rc mutation.

    Existing named output files and scientific result contracts remain unchanged.
    Publication variants are generated on demand rather than for every analysis.
    """
    from .figure_style import plot_context
    from matplotlib.transforms import Bbox
    target=Path(path);target.parent.mkdir(parents=True,exist_ok=True)
    if target.is_symlink():raise ValueError('A figure cannot overwrite a symbolic link.')
    with plot_context():
        selected_dpi=float(dpi or fig.dpi or 140)
        if selected_dpi<=0 or selected_dpi>1200:raise ValueError('Figure DPI must be within (0, 1200].')
        old_dpi=fig.dpi;fig.set_dpi(selected_dpi);fig.canvas.draw()
        engine=fig.get_layout_engine();fig.set_layout_engine(None)
        try:
            if bbox_inches=='tight':bbox=fig.get_tightbbox(fig.canvas.get_renderer()).padded(float(kwargs.get('pad_inches',.1)))
            elif isinstance(bbox_inches,Bbox):bbox=bbox_inches
            else:bbox=fig.bbox_inches
            if bbox.width*bbox.height*selected_dpi**2>min(_pixel_budget,MAX_PUBLICATION_PIXELS):raise ValueError('Figure exceeds the supported pixel budget. Choose a lower DPI.')
            scene=_capture(fig,bbox,selected_dpi)
            body=_json_bytes(scene)
            if len(body)>MAX_SCENE_BYTES:raise ValueError('Frozen figure source exceeds its bounded display budget.')
            key=hashlib.sha256(body).hexdigest();cache=source_root(target)
            if cache.resolve()!=cache or cache.is_symlink():raise ValueError('The private figure source directory must remain inside its original owner.')
            cache.mkdir(parents=True,exist_ok=True,mode=0o700)
            item=cache/(key+'.json.gz')
            if not item.exists():
                temporary=cache/('.'+uuid4().hex);temporary.write_bytes(gzip.compress(body,compresslevel=6));temporary.chmod(0o600);os.replace(temporary,item)
            metadata=dict(kwargs.pop('metadata',{}) or {})
            if target.suffix.lower()=='.png':metadata.update({SCENE_TAG:key,'LiquidFigureStyle':scene['style_version']})
            fig.savefig(target,dpi=selected_dpi,bbox_inches=bbox,facecolor=kwargs.pop('facecolor','white'),
                metadata=metadata or None,**kwargs)
        finally:
            fig.set_layout_engine(engine);fig.set_dpi(old_dpi)
    return target


def load_scene(image_path):
    from PIL import Image
    candidate=Path(image_path).absolute()
    image=candidate.resolve()
    if candidate.is_symlink() or image.suffix.lower()!='.png':raise ValueError('Select a registered PNG preview with a frozen display source.')
    with Image.open(image) as opened:
        key=opened.info.get(SCENE_TAG);size=opened.size
    if not isinstance(key,str) or len(key)!=64 or any(c not in '0123456789abcdef' for c in key):
        raise ValueError('This historical figure has no frozen redraw source. Its original image is preserved; do not infer data from its pixels.')
    cache=source_root(image)
    if cache.resolve()!=cache or cache.is_symlink():raise ValueError('The private figure source directory must remain inside its original owner.')
    source=cache/(key+'.json.gz')
    if not source.is_file() or source.is_symlink() or source.stat().st_size>MAX_SCENE_BYTES:raise ValueError('The frozen figure source is unavailable or exceeds its limit.')
    with gzip.open(source,'rb') as stream:body=stream.read(MAX_SCENE_BYTES+1)
    if len(body)>MAX_SCENE_BYTES or hashlib.sha256(body).hexdigest()!=key:raise ValueError('The frozen figure source changed; redraw refused.')
    scene=json.loads(body)
    if scene.get('version')!=1 or scene.get('kind')!='frozen_matplotlib_display':raise ValueError('Unsupported figure source version.')
    crop=scene.get('crop_pixels',[])
    if len(crop)!=4 or abs(crop[2]-size[0])>2 or abs(crop[3]-size[1])>2:raise ValueError('Figure dimensions no longer match the frozen source.')
    return scene,key


def source_status(image_path):
    """Inspect available saved inputs without rendering or scientific work."""
    from PIL import Image
    image=Path(image_path)
    with Image.open(image) as opened:
        has_scene=SCENE_TAG in opened.info
    if has_scene:
        _,key=load_scene(image)
        return {'available':True,'scene_sha256':key}
    from .legacy_figure_sources import legacy_source_available
    if legacy_source_available(image):
        return {'available':True,'reason':'legacy_source_available',
                'image_sha256':hashlib.sha256(image.read_bytes()).hexdigest()}
    # Preserve the precise missing-source explanation from the normal reader.
    load_scene(image)
    raise ValueError('No saved figure source is available.')


def replay_scene(scene,*,width_mm=None,height_mm=None,font_size=None,palette='original'):
    """Rebuild only saved graphics; no access to an estimator, dataset or model."""
    import numpy as np
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.path import Path as MplPath
    from matplotlib.patches import PathPatch
    from matplotlib.transforms import Affine2D,Bbox,TransformedBbox
    from matplotlib.font_manager import FontProperties
    from PIL import Image
    from .figure_style import PALETTE
    x0,y0,w,h=map(float,scene['crop_pixels']);source_dpi=float(scene['dpi'])
    width=float(width_mm)/25.4 if width_mm else w/source_dpi
    height=float(height_mm)/25.4 if height_mm else (h/w)*width
    if min(width,height)<=0 or max(width,height)>20:raise ValueError('Choose a physical size above zero and at most 508 mm.')
    if abs((width/height)/(w/h)-1)>.015:raise ValueError('Keep the original aspect ratio; changing it would distort frozen marks.')
    scale=width/(w/source_dpi)
    if font_size is None and min((float(r['font']['size'])*scale for r in scene['records'] if r['type']=='text'),default=9)<5:
        raise ValueError('This size makes the saved labels smaller than 5 pt. Choose a wider export or explicitly specify a font size and review its layout.')
    fig=Figure(figsize=(width,height),facecolor='white');FigureCanvasAgg(fig)
    transform=Affine2D().translate(-x0,-y0).scale(1/w,1/h)+fig.transFigure
    color_map={}
    def color(value):
        if value is None:return 'none'
        value=list(value)
        if palette=='grayscale':
            c=.2126*value[0]+.7152*value[1]+.0722*value[2];return [c,c,c,value[3]]
        if palette!='original' and value[3]>0 and max(value[:3])-min(value[:3])>.12:
            key=tuple(value[:3])
            if key not in color_map:color_map[key]=PALETTE[len(color_map)%len(PALETTE)]
            from matplotlib.colors import to_rgba
            return (*to_rgba(color_map[key])[:3],value[3])
        return value
    for sequence,record in enumerate(scene['records'],start=1):
        gc=record['gc'];artist=None
        if record['type']=='path':
            vertices=np.array([[np.nan if z is None else z for z in p] for p in record['vertices']],dtype=float)
            artist=PathPatch(MplPath(vertices,record['codes']),transform=transform,facecolor=color(record['face']),
                edgecolor=color(gc['color']),linewidth=float(gc['linewidth'])*scale,
                capstyle=gc['capstyle'],joinstyle=gc['joinstyle'],hatch=gc.get('hatch'),clip_on=True)
            offset,dashes=gc.get('dashes') or (None,None)
            if dashes is not None:artist.set_linestyle((float(offset or 0)*scale,[float(v)*scale for v in dashes]))
            artist.set_zorder(sequence);fig.add_artist(artist)
        elif record['type']=='text':
            # Historical v1 scenes used a 9 pt base. New scenes record their
            # reference explicitly; default replay always preserves saved sizes.
            reference=float(scene.get('font_reference_size',9.))
            font=dict(record['font']);font['size']=float(font['size'])*scale if font_size is None else float(font_size)*(float(font['size'])/reference)
            artist=fig.text((record['x']-x0)/w,(record['y']-y0)/h,record['text'],fontproperties=FontProperties(**font),
                color=color(gc['color']),rotation=record['angle'],rotation_mode='anchor',ha='left',va='baseline')
            artist.set_zorder(sequence)
        elif record['type']=='image':
            raw=base64.b64decode(record['png'],validate=True)
            with Image.open(io.BytesIO(raw)) as im:
                if im.width*im.height>MAX_PUBLICATION_PIXELS:raise ValueError('Frozen image exceeds the pixel limit.')
                array=np.array(im)
            if palette=='grayscale' and array.ndim==3 and array.shape[2]>=3:
                luminance=np.rint(array[...,:3] @ np.array([.2126,.7152,.0722])).astype(np.uint8)
                array[...,:3]=luminance[...,None]
            ax=fig.add_axes([(record['x']-x0)/w,(record['y']-y0)/h,record['width']/w,record['height']/h],frameon=False)
            ax.set_zorder(sequence)
            # Renderer image buffers are bottom-up, unlike ordinary input arrays.
            ax.imshow(array,origin='lower',interpolation='nearest',aspect='auto');ax.set_axis_off()
        else:raise ValueError('Unsupported frozen drawing primitive.')
        clip=gc.get('clip')
        if artist is not None and clip:artist.set_clip_box(TransformedBbox(Bbox.from_bounds(*clip),transform));artist.set_clip_on(True)
    return fig


def export_variant(image_path,output_dir,*,formats=('png','svg','pdf'),width_mm=None,height_mm=None,dpi=300,font_size=None,palette='original'):
    """Create an independent, immutable export run from a verified preview scene."""
    from .figure_style import plot_context,STYLE_VERSION
    source=Path(image_path).resolve();output=Path(output_dir).resolve()
    if output.exists():raise ValueError('Use a new export directory; previous figures and reports are preserved.')
    if not set(formats)<= {'png','svg','pdf'} or not formats:raise ValueError('Select PNG, SVG or PDF.')
    if palette not in {'original','grayscale','categorical'}:raise ValueError('Choose original, grayscale or categorical palette.')
    if not 72<=int(dpi)<=900:raise ValueError('Publication DPI must be between 72 and 900.')
    if font_size is not None and not 5<=float(font_size)<=24:raise ValueError('Choose a font size between 5 and 24 pt.')
    source_status_value=source_status(source)
    legacy_source=None
    if source_status_value.get('reason')=='legacy_source_available':
        from .legacy_figure_sources import prepare_legacy_figure
        legacy_source=source
        source=prepare_legacy_figure(source,source_root(source)/'legacy_sources')
    scene,key=load_scene(source)
    if palette=='categorical' and any(r['type']=='image' for r in scene['records']):
        raise ValueError('A categorical recolor is unavailable for continuous or raster layers; preserve the recorded color scale or request grayscale.')
    if palette=='categorical':
        chromatic=set()
        for record in scene['records']:
            for value in (record.get('face'),record['gc'].get('color')):
                if value and value[3]>0 and max(value[:3])-min(value[:3])>.12:
                    chromatic.add(tuple(value[:3]))
        if len(chromatic)>16:
            raise ValueError('This scene contains a continuous or dense color scale. Preserve its original palette or request grayscale.')
    with plot_context():fig=replay_scene(scene,width_mm=width_mm,height_mm=height_mm,font_size=font_size,palette=palette)
    if fig.get_figwidth()*fig.get_figheight()*dpi**2>MAX_PUBLICATION_PIXELS:raise ValueError('This figure is too large at the selected resolution. Choose a lower DPI.')
    stage=output.with_name('.'+output.name+'.partial-'+uuid4().hex);stage.mkdir(parents=True,mode=0o700)
    try:
        paths=[]
        for extension in dict.fromkeys(formats):
            path=stage/('figure.'+extension)
            if extension=='png':
                save_figure(fig,path,dpi=int(dpi),bbox_inches=None,_pixel_budget=MAX_PUBLICATION_PIXELS)
                from .figure_regions import copy_replayed_mapping
                copy_replayed_mapping(source,path)
            else:
                with plot_context():fig.savefig(path,dpi=int(dpi),facecolor='white',bbox_inches=None)
            paths.append(path)
        receipt={'version':1,'style_version':STYLE_VERSION,'source_image_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
            'source_scene_sha256':key,'operation':'frozen display replay; no scientific recomputation',
            'width_mm':fig.get_figwidth()*25.4,'height_mm':fig.get_figheight()*25.4,'dpi':int(dpi),
            'font_size_pt':font_size,'palette':palette,'formats':list(dict.fromkeys(formats)),
            'limitations':['A frozen display list preserves the source geometry; it cannot restore unrecorded historical analysis data.',
                'Rasterized layers remain raster; SVG/PDF are not guaranteed to be fully editable vectors.',
                'No journal-specific compliance or clinical validation is implied.']}
        if legacy_source:
            receipt['historical_image_sha256']=hashlib.sha256(legacy_source.read_bytes()).hexdigest()
            receipt['operation']='redraw from verified saved coordinates; no scientific recomputation'
        (stage/'figure-export.json').write_text(json.dumps(receipt,indent=2),encoding='utf-8')
        (stage/'report.md').write_text('# Figure export\n\nPresentation-only export of an existing result. No analysis or model was rerun.\n\n'+
            '\n'.join(f'- [{p.name}]({p.name})' for p in paths)+'\n\n'+ '\n'.join('- '+x for x in receipt['limitations']),encoding='utf-8')
        os.replace(stage,output)
        return {'output_dir':str(output),'report_path':str(output/'report.md'),'generated_files':[str(p) for p in sorted(output.iterdir())],
            'source_scene_sha256':key,'analysis_started':False}
    except BaseException:
        import shutil
        shutil.rmtree(stage,ignore_errors=True);raise
