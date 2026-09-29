from pathlib import Path
import json
import os
import shutil
import threading

import pytest

from test_assay_comparison import completed_pair
from liquidbiopsy_agent.agent import task_memory as memory
from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope, identity, _atomic
from liquidbiopsy_agent.agent.linked_analysis import compare_rna
from liquidbiopsy_agent.agent.privacy import PrivacyGateway, artifact_id
from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
from liquidbiopsy_agent.analysis.assay_comparison import FILES, hashes
from liquidbiopsy_agent.shell import ShellState


def prepare(tmp_path):
    raw=tmp_path/'dataset';raw.mkdir()
    (raw/'raw.csv').write_text('feature,value\nx,2\n')
    folders=completed_pair(tmp_path)
    for sid, folder in zip(('a','b'),folders):
        destination=ConversationStore().source_workspace(sid,raw)/'completed-rna'
        shutil.move(str(folder),destination)
        state={'last_status':'completed','last_turn_id':sid,
               'model_history':[{'role':'user','content':'Compare case and control.'}],
               'artifacts':[str(destination/name) for name in FILES]}
        _atomic(memory.runtime_state_dir('codex-runtime')/'threads'/identity(sid)/'state.json',state)
    manifest=memory.create_link('joint',['a','b'])
    args=[]
    for source in manifest['sources']:
        entry=next(a for a in source['artifacts'] if Path(a['path']).name=='differential_expression.csv')
        args.extend([source['source_id'],entry['metadata']['id']])
    root=ConversationStore().source_workspace('joint',raw)
    parents=[Path(a['path']) for s in manifest['sources'] for a in s['artifacts']]
    return raw,root,args,parents


def test_joint_computation_registers_new_figures_and_publishes_owned_report(tmp_path, monkeypatch):
    from liquidbiopsy_agent.analysis import assay_comparison
    save = assay_comparison._save_figure
    def checked_save(fig, output, name, **kwargs):
        if name == 'significance_overlap.png':
            fig.canvas.draw()
            renderer = fig.canvas.get_renderer()
            label = fig.axes[0].xaxis.label.get_window_extent(renderer)
            assert all(not label.overlaps(note.get_window_extent(renderer)) for note in fig.texts)
        return save(fig, output, name, **kwargs)
    monkeypatch.setattr(assay_comparison, '_save_figure', checked_save)
    raw,root,args,parents=prepare(tmp_path)
    before=hashes(parents)
    with conversation_scope('joint'):
        bridge=ScientificTools(state=ShellState(active_path=str(raw)),graph=None,thread_id='joint',
                               emit=lambda _:None,cancel_event=threading.Event())
        request={'left':{'source_id':args[0],'artifact_id':args[1]},
                 'right':{'source_id':args[2],'artifact_id':args[3]},'mode':'both'}
        result=bridge.call('compare_linked_rna',request)
        figures=[p for p in result['generated_files'] if p.endswith('.png')]
        assert len(figures)==4 and all(Path(p).is_relative_to(root) for p in figures)
        assert set(result['generated_files']).issubset(bridge.artifacts)
        wire=PrivacyGateway().tool_result('compare_linked_rna',result,artifacts=bridge.artifacts)
        assert str(tmp_path) not in json.dumps(wire)
        assert 'sample_id' not in json.dumps(wire)
        assert wire['summaries'][1]['summary']['matrix_cell_count']==9
        assert wire['summaries'][0]['summary']['effect_correlation_feature_count']==3
        assert 'NOT shared_feature_count' in wire['analysis_universes']['differential_effects']
        assert wire['summaries'][1]['summary']['matched_pearson_min'] <= wire['summaries'][1]['summary']['matched_pearson_mean']
        report=bridge.call('publish_report',{'title':'Count-definition robustness',
            'findings':['One shared significant feature in three common finite tests.'],
            'limitations':['Same samples, not independent replication.'],
            'artifact_ids':[artifact_id(p) for p in figures]})
        content=Path(report['report_path']).read_text()
        assert content.count('![')>=4
        with pytest.raises(ValueError,match='already attempted'):
            bridge.call('compare_linked_rna',request)
    assert hashes(parents)==before
    ConversationStore().trash('joint');ConversationStore().purge('joint')
    assert hashes(parents)==before


@pytest.mark.parametrize('problem',['changed','same_size_and_time','trashed','foreign','cancelled','old_snapshot','incomplete'])
def test_unusable_parent_or_interruption_cannot_publish_joint_results(tmp_path,problem):
    raw,root,args,parents=prepare(tmp_path)
    cancel=threading.Event()
    if problem in {'changed','same_size_and_time'}:
        p=next(p for p in parents if p.name=='differential_expression.csv')
        stat=p.stat();p.write_text(p.read_text().replace('0.01','0.09'))
        if problem=='same_size_and_time':os.utime(p,ns=(stat.st_atime_ns,stat.st_mtime_ns))
    elif problem=='trashed':ConversationStore().trash('a')
    elif problem=='foreign':args[0]='not-linked'
    elif problem=='cancelled':cancel.set()
    else:
        path=memory.memory_root('joint')/'links.json';manifest=json.loads(path.read_text())
        if problem=='old_snapshot':
            for source in manifest['sources']:
                for artifact in source['artifacts']:artifact.pop('sha256',None)
        else:
            manifest['sources'][0]['artifacts']=[a for a in manifest['sources'][0]['artifacts'] if Path(a['path']).name!='validated_matrix.csv']
        _atomic(path,manifest)
    with pytest.raises((ValueError,RuntimeError,InterruptedError)):
        compare_rna('joint',*args,'both',root,cancel_event=cancel)
    assert not list(root.glob('analysis/linked_rna/*'))
    assert not list(root.rglob('.partial-*'))


def test_cancel_between_modes_rolls_back_all_new_outputs(tmp_path):
    raw,root,args,parents=prepare(tmp_path);cancel=threading.Event()
    def progress(event):
        if event['message']=='Matching complete differential-effect tables':cancel.set()
    with pytest.raises((RuntimeError,InterruptedError)):
        compare_rna('joint',*args,'both',root,cancel_event=cancel,progress_callback=progress)
    assert not list(root.glob('analysis/linked_rna/*'))
    assert not list(root.rglob('.partial-*'))
