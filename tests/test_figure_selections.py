import json
from pathlib import Path
import numpy as np
import pandas as pd
import pytest
from PIL import Image
from liquidbiopsy_agent.visualization.figure_regions import save_mapped_figure
from liquidbiopsy_agent.agent import figure_selections as fs
from liquidbiopsy_agent.agent.conversations import ConversationStore

@pytest.fixture
def plot(tmp_path,monkeypatch):
    monkeypatch.setenv('LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT',str(tmp_path/'outputs'))
    monkeypatch.setenv('LIQUID_BIOPSY_TASK_STATE_ROOT',str(tmp_path/'state'))
    ConversationStore().ensure('region-test')
    out=ConversationStore().output_root('region-test')/'analysis';out.mkdir(parents=True)
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib import pyplot as plt
    table=out/'values.csv';pd.DataFrame({'sample_id':['private-a','private-b','private-c'],'x':[1,2,5],'y':[1,3,5]}).to_csv(table,index=False)
    fig,ax=plt.subplots(figsize=(6,4));ax.scatter([1,2,5],[1,3,5]);ax.set(xlabel='A long x label',ylabel='Y');ax.set_xscale('log')
    path=out/'plot.png';save_mapped_figure(fig,path,ax,[(1,1),(2,3),(5,5)],[0,1,2],table);plt.close(fig)
    return path

def bound(plot,index=1):
    data=json.loads(plot.with_suffix('.png.regions.json').read_text());x,y=data['marks'][index]['center'];return [x-8,y-8,x+8,y+8]

def test_exact_mapping_after_tight_crop_and_log_transform(plot):
    # Check against actual teal pixels, independently of sidecar geometry.
    image=Image.open(plot).convert('RGB');b=bound(plot)
    patch=np.array(image.crop(tuple(map(int,b))))
    assert np.any(patch[:,:,:].min(axis=2)<120)
    result=fs.crop('region-test',plot,b)
    assert result['selection']['selected_marks']==1
    record=fs.read('region-test',result['selection']['selection_id']);assert record['indices']==[1]
    assert fs.selected_frame('region-test',record).iloc[0]['sample_id']=='private-b'
    summary=fs.inspect('region-test',record['id']);assert summary['rows']==1 and 'private-b' not in json.dumps(summary)
    before=plot.read_bytes();run=fs.inspect('region-test',record['id'],execute=True)
    selected=pd.read_csv(run['generated_files'][0]);assert selected['sample_id'].tolist()==['private-b']
    assert plot.read_bytes()==before and all(Path(p).exists() for p in run['generated_files'])
    assert 'private-b' not in json.dumps(run['numeric_summary'])

def test_image_only_and_no_false_data_inference(plot):
    item=fs.crop('region-test',plot,[0,0,8,8]);assert item['selection']['mapping_status']=='image_only'
    report=fs.inspect('region-test',item['selection']['selection_id'],execute=True)
    assert 'generated_files' not in report
    plot.with_suffix('.png.regions.json').unlink()
    assert fs.crop('region-test',plot,bounds=[0,0,50,50])['selection']['mapping_status']=='image_only'

@pytest.mark.parametrize('bounds',[[0,0,0,50],[-1,0,20,20],[0,0,1,50],[0,0,1e9,50],[0,0,float('nan'),50],[0,0,True,50],[]])
def test_invalid_bounds(plot,bounds):
    with pytest.raises(ValueError):fs.crop('region-test',plot,bounds)

def test_ownership_and_stale_sources(plot):
    with pytest.raises(ValueError):fs.crop('another-thread',plot,bound(plot))
    item=fs.crop('region-test',plot,bound(plot));identifier=item['selection']['selection_id']
    with pytest.raises(ValueError):fs.read('another-thread',identifier)
    table=plot.parent/'values.csv';table.write_text(table.read_text().replace('private-b','changed-b'))
    with pytest.raises(ValueError,match='changed'):fs.read('region-test',identifier)
    with pytest.raises(ValueError,match='changed'):fs.crop('region-test',plot,[0,0,30,30])

def test_heatmap_returns_original_scale_and_exact_cells(plot):
    from matplotlib import pyplot as plt
    raw=pd.DataFrame([[10,20],[30,40]],index=['sample-a','sample-b'],columns=['f1','f2'])
    table=plot.parent/'matrix.csv';raw.to_csv(table)
    fig,ax=plt.subplots();ax.imshow([[0,1],[1,0]])
    path=plot.parent/'heat.png';save_mapped_figure(fig,path,ax,[(0,0),(1,0),(0,1),(1,1)],[[0,0],[0,1],[1,0],[1,1]],table,kind='cells');plt.close(fig)
    item=fs.crop('region-test',path,bound(path,2));record=fs.read('region-test',item['selection']['selection_id'])
    subset=fs.selected_frame('region-test',record)
    assert subset.shape==(1,1) and subset.iloc[0,0]==30
    assert subset.index.tolist()==['sample-b'] and subset.columns.tolist()==['f1']

def test_image_context_survives_reload_but_rejects_modified_crop(plot):
    item=fs.crop('region-test',plot,bound(plot))
    assert fs.image_context('region-test',[item['path']])[0]['selection_id']==item['selection']['selection_id']
    Image.new('RGB',(16,16)).save(item['path'])
    with pytest.raises(ValueError,match='changed'):fs.image_context('region-test',[item['path']])

def test_assay_exports_registered_maps_and_valid_lineage(tmp_path,plot):
    from liquidbiopsy_agent.analysis.assay_tables import run_assay_table
    folder=plot.parent/'source';folder.mkdir()
    pd.DataFrame({'feature_id':['f1','f2','f3'], 'a':[3,8,2], 'b':[4,1,7], 'c':[5,3,3], 'd':[9,4,6]}).to_csv(folder/'rna.csv',index=False)
    spec={'assay':'cell-free-rna','value_kind':'raw_counts','units':'counts','table':'rna.csv'}
    (folder/'input.assay.json').write_text(json.dumps(spec))
    result=run_assay_table(folder/'input.assay.json',folder/'results')
    for name in ['projection.png','feature_profiles.png']:
        figure=folder/'results'/name;data=json.loads(figure.with_suffix('.png.regions.json').read_text())
        assert data['image_sha256']==fs.digest(figure)
        assert data['table_sha256']==fs.digest(figure.parent/data['table'])
        assert str(figure.with_suffix('.png.regions.json')) in result['generated_files']
        if name == 'feature_profiles.png':
            selected = fs.crop('region-test', figure, bound(figure, 0))
            descriptor = selected['selection']
            assert descriptor['value_space'] == 'original source matrix'
            assert 'z-scores' in descriptor['display_scale']
            assert 'brown is negative' in descriptor['display_scale']
            observed = fs.inspect('region-test', descriptor['selection_id'])
            assert observed['display_scale'] == descriptor['display_scale']
            assert observed['finite_measurements'] == 1

def test_real_api_validates_registered_results_and_bounds(plot,monkeypatch):
    from fastapi.testclient import TestClient
    from liquidbiopsy_agent.web.app import create_app
    from liquidbiopsy_agent.agent.conversations import ConversationStore
    # Register an actual source workspace, as the UI's dataset binding does.
    source=plot.parent/'source';source.mkdir()
    workspace=ConversationStore().source_workspace('region-test',source)
    import shutil
    out=workspace/'analysis'/'selection-test';out.mkdir(parents=True)
    for p in plot.parent.iterdir():
        if p.is_file():shutil.copy2(p,out/p.name)
    monkeypatch.setenv('LIQUID_BIOPSY_DATA_ROOT',str(plot.parent))
    with TestClient(create_app()) as client:
        session=client.post('/api/session',json={'conversation_id':'region-test'}).json()['session_id']
        assert client.post(f'/api/session/{session}/dataset',json={'path':str(source)}).status_code==200
        endpoint=f'/api/session/{session}/figure-selection'
        # Paths must be both registered Results and conversation-owned.
        assert client.post(endpoint,json={'path':str(plot),'bounds':bound(plot)}).status_code==400
        figure=out/plot.name
        result=client.post(endpoint,json={'path':str(figure),'bounds':bound(figure)})
        assert result.status_code==200,result.text
        record=result.json();assert record['selection']['selected_marks']==1
        for bad in [None,{},[0,0,1,20],[0,0,99999,20]]:
            assert client.post(endpoint,json={'path':str(figure),'bounds':bad}).status_code==400
        second=client.post('/api/session',json={'conversation_id':'other-region-test'}).json()['session_id']
        assert client.post(f'/api/session/{second}/figure-selection',json={'path':str(figure),'bounds':bound(figure)}).status_code==400
        assert client.get('/api/agent/threads/region-test/image',params={'path':record['path']}).status_code==200
        assert client.get('/api/agent/threads/other-region-test/image',params={'path':record['path']}).status_code==400

def test_tool_only_accepts_user_attached_selection_and_keeps_rows_local(plot):
    import threading
    from liquidbiopsy_agent.shell import ShellState
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.agent.privacy import PrivacyGateway
    item=fs.crop('region-test',plot,bound(plot));identifier=item['selection']['selection_id']
    tool=ScientificTools(state=ShellState(),graph=None,thread_id='region-test',emit=lambda e:None,cancel_event=threading.Event())
    with pytest.raises(ValueError,match='Select a figure region'):tool.call('analyze_figure_selection',{'selection_id':identifier})
    tool.selection_ids={identifier}
    output=tool.call('analyze_figure_selection',{'selection_id':identifier,'execute':True})
    public=PrivacyGateway().tool_result('analyze_figure_selection',output,artifacts=tool.artifacts)
    serialized=json.dumps(public)
    assert 'private-b' not in serialized and str(plot.parent) not in serialized
    assert len(public['produced_artifact_ids'])==4
    assert tool.runs==[]

def test_cfDNA_heatmap_maps_numeric_cells_not_label_column(plot,monkeypatch):
    from liquidbiopsy_agent.visualization import cfdna_raw_signal_suite as suite
    frame=pd.DataFrame([[1.,2.],[3.,4.]],index=['s1','s2'],columns=['bin1','bin2'])
    monkeypatch.setattr(suite,'_sample_bin_matrix_from_coverage_input',lambda *a,**k:(frame,pd.DataFrame()))
    monkeypatch.setattr(suite,'_to_data_path',lambda p,**k:Path(p))
    out=plot.parent/'cfDNA'
    result=suite.plot_sample_bin_heatmap(output_dir=out,coverage_input=plot.parent,coverage_format='bedgraph')
    figure=Path(result['heatmap_figure']);item=fs.crop('region-test',figure,bound(figure,3))
    record=fs.read('region-test',item['selection']['selection_id']);selected=fs.selected_frame('region-test',record)
    assert selected.iloc[0,0]==4 and selected.columns.tolist()==['bin2']
    assert record['mapping']['value_space']=='exported plotted table'

def test_trash_restore_preserves_selected_data_provenance(plot):
    item=fs.crop('region-test',plot,bound(plot));identifier=item['selection']['selection_id']
    store=ConversationStore();store.trash('region-test');store.finish_trash('region-test')
    with pytest.raises(ValueError):fs.read('region-test',identifier)
    store.restore('region-test')
    assert fs.read('region-test',identifier)['indices']==[1]


def test_subset_publication_rolls_back_partial_outputs_on_failure(plot,monkeypatch):
    item=fs.crop('region-test',plot,bound(plot));identifier=item['selection']['selection_id']
    original=pd.DataFrame.to_csv
    def fail_stats(self,path,*args,**kwargs):
        if Path(path).name=='descriptive_statistics.csv':raise OSError('Simulated full disk')
        return original(self,path,*args,**kwargs)
    monkeypatch.setattr(pd.DataFrame,'to_csv',fail_stats)
    with pytest.raises(OSError,match='full disk'):fs.inspect('region-test',identifier,execute=True)
    assert not list((plot.parent/'selection_analysis').iterdir())
    assert fs.read('region-test',identifier)['indices']


def test_legacy_plot_does_not_infer_display_scale_from_source_values(plot):
    result = fs.crop('region-test', plot, bound(plot))
    assert 'Display transform not recorded' in result['selection']['display_scale']


def test_same_named_figures_keep_distinct_opaque_provenance(plot):
    import shutil
    other = plot.parent / 'second-matrix'
    other.mkdir()
    for name in ('plot.png', 'plot.png.regions.json', 'values.csv'):
        shutil.copy2(plot.parent / name, other / name)
    first = fs.crop('region-test', plot, bound(plot))['selection']
    second = fs.crop('region-test', other / 'plot.png', bound(other / 'plot.png'))['selection']
    assert first['figure_id'] != second['figure_id']
    assert first['source_table_id'] != second['source_table_id']
    assert str(plot.parent) not in json.dumps([first, second])


def test_wide_selection_range_covers_columns_outside_bounded_preview(plot):
    from matplotlib import pyplot as plt
    frame=pd.DataFrame(np.zeros((3,30)),columns=[f'private-feature-{i}' for i in range(30)])
    frame.iloc[2,-1]=987654
    frame.index=['private-a','private-b','private-c']
    table=plot.parent/'wide.csv';frame.to_csv(table,index_label='sample_id')
    fig,ax=plt.subplots();ax.scatter([1,2,3],[1,2,3])
    path=plot.parent/'wide.png'
    save_mapped_figure(fig,path,ax,[(1,1),(2,2),(3,3)],[0,1,2],table,kind='samples');plt.close(fig)
    w,h=Image.open(path).size
    crop=fs.crop('region-test',path,[0,0,w,h])
    result=fs.inspect('region-test',crop['selection']['selection_id'])
    assert result['whole_selection_numeric_summary']=={
        'minimum':0.,'maximum':987654.,'zero_measurements':89,'finite_measurements':90}
    assert len(result['column_aggregates'])==24
    assert 'First 24 of 30' in result['column_aggregate_scope']
    assert 'private-feature' not in json.dumps(result)


def test_persistent_crop_survives_server_session_loss_and_keeps_ownership(plot):
    from fastapi.testclient import TestClient
    from liquidbiopsy_agent.web.app import create_app
    endpoint='/api/agent/threads/region-test/figure-selection'
    body={'path':str(plot),'bounds':bound(plot)}
    with TestClient(create_app()) as first:
        assert first.post(endpoint,json=body).status_code==200
    with TestClient(create_app()) as restarted:
        assert restarted.post('/api/session/expired/figure-selection',json=body).status_code==404
        response=restarted.post(endpoint,json=body)
        assert response.status_code==200 and response.json()['selection']['selected_marks']==1
        ConversationStore().ensure('other')
        assert restarted.post('/api/agent/threads/other/figure-selection',json=body).status_code==400
        ConversationStore().trash('region-test')
        assert restarted.post(endpoint,json=body).status_code==409
