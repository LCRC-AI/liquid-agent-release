"""Presentation replay must preserve owned science and exact mark provenance."""
import hashlib
import json
import threading
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import numpy as np
import pandas as pd
import pytest
from matplotlib import pyplot as plt
from PIL import Image

from liquidbiopsy_agent.agent import figure_selections as selections
from liquidbiopsy_agent.agent.conversations import ConversationStore
from liquidbiopsy_agent.visualization.figure_export import export_variant, load_scene, save_figure, source_root
from liquidbiopsy_agent.visualization.figure_regions import save_mapped_figure
from liquidbiopsy_agent.visualization.figure_style import group_styles, plot_context


def test_standalone_exai_worker_and_final_plot_share_the_scene_cache(tmp_path):
    from matplotlib.figure import Figure

    stage = tmp_path / (".exai-task-" + "a" * 32)
    worker = stage / (".partial-exai-" + "b" * 32)
    worker.mkdir(parents=True)
    figure = Figure(figsize=(3, 2))
    figure.subplots().plot([1, 2], [3, 4])
    temporary_image = worker / "qc.png"
    save_figure(figure, temporary_image)
    final = tmp_path / "result" / "qc.png"
    final.parent.mkdir()
    temporary_image.rename(final)
    assert load_scene(final)[1]
    assert not (stage / ".figure_sources").exists()


@pytest.fixture
def figure(tmp_path, monkeypatch):
    monkeypatch.setenv('LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT', str(tmp_path/'outputs'))
    monkeypatch.setenv('LIQUID_BIOPSY_TASK_STATE_ROOT', str(tmp_path/'state'))
    monkeypatch.setenv('LIQUIDBIOPSY_CONFIG_DIR', str(tmp_path/'config'))
    source=tmp_path/'raw';source.mkdir()
    root=ConversationStore().source_workspace('export-test', source)/'analysis'/'completed'
    root.mkdir(parents=True)
    table=root/'values.csv'
    pd.DataFrame({'sample_id':['private-a','private-b','private-c'],'x':[1.,2.,5.],'y':[1.,3.,5.]}).to_csv(table,index=False)
    with plot_context():
        fig,ax=plt.subplots(figsize=(6,4))
        ax.scatter([1,2,5],[1,3,5],color='#0072B2');ax.set(xlabel='Stored score 1',ylabel='Stored score 2',title='Frozen results')
        path=root/'projection.png'
        save_mapped_figure(fig,path,ax,[(1,1),(2,3),(5,5)],[0,1,2],table)
        plt.close(fig)
    return path


def test_local_style_restores_rc_and_ordinal_categories_have_redundant_cues():
    previous=matplotlib.rcParams.copy()
    with plot_context():
        assert matplotlib.rcParams['axes.facecolor']=='white'
    assert dict(previous)==dict(matplotlib.rcParams)
    styles=list(group_styles([f'Run {i}' for i in range(1,33)]).values())
    assert len({(s['color'],s['linestyle']) for s in styles})==32
    assert len({s['marker'] for s in styles[:7]})>1


def test_on_demand_exports_keep_originals_and_physical_size(figure):
    before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in figure.parent.iterdir()}
    result=export_variant(figure,figure.parent.parent/'publication',width_mm=180,dpi=300)
    target=Path(result['output_dir'])
    assert result['analysis_started'] is False
    with Image.open(target/'figure.png') as image:
        assert abs(image.width/300*25.4-180)<.1
        assert abs(image.info['dpi'][0]-300)<.1
        assert 'private-b' not in str(image.info)
    from pypdf import PdfReader
    page=PdfReader(target/'figure.pdf').pages[0]
    assert abs(float(page.mediabox.width)/72*25.4-180)<.01
    assert '<svg' in (target/'figure.svg').read_text()
    assert load_scene(target/'figure.png')[0]['version']==1
    assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in figure.parent.iterdir()}
    with pytest.raises(ValueError,match='new export directory'):
        export_variant(figure,target)


def test_replayed_map_selects_same_source_values_and_actual_pixels(figure):
    result=export_variant(figure,figure.parent.parent/'mapped',formats=['png'],width_mm=180,dpi=300)
    new=Path(result['output_dir'])/'figure.png'
    for path in (figure,new):
        mapping=json.loads(path.with_suffix('.png.regions.json').read_text())
        x,y=mapping['marks'][1]['center']
        with Image.open(path) as image:
            pixels=np.asarray(image.convert('RGB').crop((int(x-7),int(y-7),int(x+7),int(y+7))))
        assert np.any((pixels[:,:,2]>pixels[:,:,0]+30)&(pixels[:,:,0]<90))
        item=selections.crop('export-test',path,[x-9,y-9,x+9,y+9])
        record=selections.read('export-test',item['selection']['selection_id'])
        assert record['indices']==[1]
        assert selections.selected_frame('export-test',record).iloc[0]['sample_id']=='private-b'
    table=figure.parent/'values.csv';table.write_text(table.read_text().replace('private-b','changed'))
    with pytest.raises(ValueError,match='changed'):
        selections.crop('export-test',new,[0,0,30,30])


def test_private_source_alias_and_stale_source_are_not_replayed(figure,tmp_path):
    _,key=load_scene(figure)
    cache=source_root(figure)
    external=tmp_path/'foreign';cache.rename(external);cache.symlink_to(external,target_is_directory=True)
    with pytest.raises(ValueError,match='original owner'):
        load_scene(figure)
    cache.unlink();external.rename(cache)
    (cache/(key+'.json.gz')).write_bytes(b'not the recorded source')
    with pytest.raises((ValueError,OSError,EOFError)):
        export_variant(figure,figure.parent.parent/'stale',formats=['png'])
    assert not (figure.parent.parent/'stale').exists()


def test_raster_orientation_missing_mask_and_grayscale_are_preserved(tmp_path):
    with plot_context():
        fig,ax=plt.subplots(figsize=(4,3))
        cmap=matplotlib.colormaps['BrBG'].copy();cmap.set_bad('#E4E7EB')
        ax.imshow(np.array([[-3.,np.nan],[3.,0.]]),cmap=cmap,vmin=-3,vmax=3,interpolation='nearest')
        path=tmp_path/'preview'/'heat.png';save_figure(fig,path,dpi=140);plt.close(fig)
    scene,_=load_scene(path)
    import base64,io
    layer=next(r for r in scene['records'] if r['type']=='image')
    raw=np.asarray(Image.open(io.BytesIO(base64.b64decode(layer['png']))))
    color_result=export_variant(path,tmp_path/'color',formats=['png'],width_mm=180,dpi=140)
    color_scene,_=load_scene(Path(color_result['output_dir'])/'figure.png')
    with Image.open(path) as old,Image.open(Path(color_result['output_dir'])/'figure.png') as new:
        x0,y0,w,h=scene['crop_pixels'];tw,th=color_scene['crop_pixels'][2:4]
        for column,row in ((.25,.25),(.75,.25),(.25,.75),(.75,.75)):
            x=layer['x']+layer['width']*column-x0
            y=h-(layer['y']+layer['height']*(1-row)-y0)
            before=np.asarray(old.convert('RGB'))[int(y),int(x)].astype(int)
            after=np.asarray(new.convert('RGB'))[int(y*th/h),int(x*tw/w)].astype(int)
            assert np.max(np.abs(before-after))<=2
    result=export_variant(path,tmp_path/'grey',formats=['png'],palette='grayscale')
    after,_=load_scene(Path(result['output_dir'])/'figure.png')
    layer_after=next(r for r in after['records'] if r['type']=='image')
    grey=np.asarray(Image.open(io.BytesIO(base64.b64decode(layer_after['png']))))
    assert np.array_equal(grey[...,0],grey[...,1]) and np.array_equal(grey[...,1],grey[...,2])
    # High-valued lower-left cell must remain brighter than low-valued upper-left.
    assert (raw[raw.shape[0]//4,raw.shape[1]//4,:3]!=raw[3*raw.shape[0]//4,raw.shape[1]//4,:3]).any()
    with pytest.raises(ValueError,match='continuous or raster'):
        export_variant(path,tmp_path/'bad',formats=['png'],palette='categorical')


def test_natural_language_export_requires_owned_artifact_but_not_raw_data(figure):
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.agent.privacy import PrivacyGateway
    from liquidbiopsy_agent.shell import ShellState
    tool=ScientificTools(state=ShellState(),graph=None,thread_id='export-test',emit=lambda e:None,cancel_event=threading.Event())
    tool.artifacts.add(str(figure))
    identifier=tool.artifact_entries()[0]['id']
    result=tool.call('export_figure',{'artifact_id':identifier,'formats':['png','svg','pdf']})
    assert not tool.runs and result['analysis_started'] is False
    public=PrivacyGateway().tool_result('export_figure',result,artifacts=tool.artifacts)
    serialized=json.dumps(public)
    assert 'private-b' not in serialized and str(figure.parent) not in serialized
    assert public['analysis_started'] is False


def test_ui_export_is_discoverable_next_turn_without_scientific_rerun(figure):
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.shell import ShellState
    from uuid import uuid4
    workspace=figure.parent.parent.parent
    output=workspace/'analysis'/'figure_exports'/uuid4().hex
    export_variant(figure,output,formats=['png'])
    malformed=output.parent/uuid4().hex;malformed.mkdir()
    (malformed/'figure-export.json').write_text('[]')
    tool=ScientificTools(state=ShellState(),graph=None,thread_id='export-test',emit=lambda e:None,cancel_event=threading.Event())
    entries=tool.call('list_results',{})['registered_artifacts']
    registered=next(item for item in entries if item['path']==str(output/'figure.png'))
    result=tool.call('export_figure',{'artifact_id':registered['id'],'formats':['svg']})
    assert not tool.runs and Path(result['output_dir'],'figure.svg').is_file()
    assert str(figure) not in tool.artifacts
