from pathlib import Path
import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from liquidbiopsy_agent.agent import task_memory as m
from liquidbiopsy_agent.agent.conversations import ConversationStore, identity, _atomic
from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
from liquidbiopsy_agent.agent.privacy import PrivacyGateway
from liquidbiopsy_agent.web.app import create_app
from liquidbiopsy_agent.shell import ShellState


def test_atomic_checkpoint_with_long_windows_path(tmp_path):
    folder = tmp_path / ("d" * max(1, 205 - len(str(tmp_path)) - 1))
    target = folder / ("a" * 64 + ".json")
    _atomic(target, {"status": "completed"})
    assert m.read_json(target) == {"status": "completed"}


def seed(sid, tmp_path, *, running=False):
    raw=tmp_path/'dataset';raw.mkdir(exist_ok=True)
    (raw/'raw.csv').write_text('feature,value\na,3\n')
    root=ConversationStore().source_workspace(sid,raw)
    result=root/'qc'/'summary.csv';result.parent.mkdir(exist_ok=True)
    result.write_text('metric,value\ncount,73\n')
    state={'last_status':'running' if running else 'completed','last_turn_id':'turn-'+sid,
        'model_history':[{'role':'user','content':'Review only; no analysis.'},{'role':'assistant','content':'QC completed; interpretation is exploratory.'}],
        'artifacts':[str(result)],'plan':{'tasks':[{'key':'qc','title':'QC','status':'complete'}]}}
    _atomic(m.runtime_state_dir('codex-runtime')/'threads'/identity(sid)/'state.json',state)
    return result,state


def linked(tmp_path):
    a,state=seed('a',tmp_path);seed('b',tmp_path)
    manifest=m.create_link('joint',['a','b'],{'a':'First study','b':'Second question'})
    return a,state,manifest


def test_snapshot_idempotence_and_separate_handoffs(tmp_path):
    a,state,manifest=linked(tmp_path)
    assert len(list((m.memory_root('joint')/'handoffs').glob('*.json')))==2
    assert m.read_memory('joint',source_id='a')['context']==state['model_history']
    m.write_summary('a',{'goal':'Later change'})
    assert m.create_link('joint',['a','b'])==manifest
    assert m.read_memory('joint',source_id='a')['summary'] is None
    with pytest.raises(ValueError,match='every linked task'):
        m.write_summary('joint',{'goal':'Premature'},complete_link=True)
    for sid in ['a','b']:
        m.write_summary('joint',{'goal':sid,'limitations':['Exploratory']},source_id=sid)
    m.write_summary('joint',{'goal':'Combined','limitations':['Same cohort, not independent validation']},complete_link=True)
    assert m.link_manifest('joint')['status']=='ready'
    assert m.task_memory('joint')['summary']['goal']=='Combined'


def test_owned_memory_trash_restore_purge_and_independent_snapshot(tmp_path):
    a,state,_=linked(tmp_path);store=ConversationStore()
    root=m.memory_root('a');assert root.exists()
    store.trash('a');assert not root.exists()
    assert m.read_memory('joint',source_id='a')['current_status']=='trashed'
    ref=m.read_memory('joint',source_id='a')['artifacts'][0]['id']
    with pytest.raises(ValueError,match='Trash'):
        m.linked_artifact('joint','a',ref)
    store.restore('a');assert root.exists()
    assert 'evidence' in m.linked_artifact('joint','a',ref)
    store.trash('a');store.purge('a');assert not root.exists()
    assert m.read_memory('joint',source_id='a')['context']
    assert (tmp_path/'dataset/raw.csv').exists()
    store.trash('joint');store.purge('joint')
    assert store.read('b')['status']=='active'


@pytest.mark.parametrize('ids',[[],['a'],['a','a'],['a','missing']])
def test_invalid_selection_no_target_created(tmp_path,ids):
    seed('a',tmp_path)
    with pytest.raises(ValueError):m.create_link('joint',ids)
    assert ConversationStore().read('joint') is None


def test_running_and_self_link_rejected(tmp_path):
    seed('a',tmp_path,running=True);seed('b',tmp_path)
    with pytest.raises(ValueError,match='running'):m.create_link('joint',['a','b'])
    with pytest.raises(ValueError,match='itself'):m.create_link('a',['a','b'])


def test_three_and_nested_link_keep_provenance(tmp_path):
    for sid in ['a','b','c']:seed(sid,tmp_path)
    assert len(m.create_link('joint',['a','b','c'])['sources'])==3
    m.create_link('nested',['joint','a'])
    assert m.link_manifest('nested')['sources'][0]['source_id']=='joint'


def test_result_access_scoped_and_changed_files_rejected(tmp_path):
    a,_,_=linked(tmp_path)
    ref=m.read_memory('joint',source_id='a')['artifacts'][0]['id']
    with pytest.raises(ValueError):m.linked_artifact('joint','other',ref)
    with pytest.raises(ValueError):m.linked_artifact('joint','b',ref)
    a.write_text('metric,value\ncount,100\n')
    with pytest.raises(ValueError,match='changed'):m.linked_artifact('joint','a',ref)


def test_symlink_escape_not_in_snapshot(tmp_path):
    a,state=seed('a',tmp_path);seed('b',tmp_path)
    a.unlink();a.symlink_to(tmp_path/'dataset/raw.csv')
    assert not m.create_link('joint',['a','b'])['sources'][0]['artifacts']


def test_memory_survives_bounded_history_and_edit_invalidates_summary(tmp_path):
    _,state=seed('a',tmp_path)
    m.write_summary('a',{'goal':'Retained decision'})
    for i in range(3):m.checkpoint('a',{**state,'last_turn_id':str(i)})
    assert len(list((m.memory_root('a')/'checkpoints').glob('*.json')))==3
    assert m.task_memory('a')['summary']['goal']=='Retained decision'
    m.checkpoint('a',state,edited=True)
    assert 'summary' not in m.task_memory('a')


@pytest.mark.parametrize('provider', ['openai', 'gemini', 'local'])
def test_context_inventory_restores_older_constraints_without_replaying_history(tmp_path, provider):
    _, state = seed('long-task', tmp_path)
    constraint = 'Keep the original control cohort; do not rerun completed QC.'
    earlier_history = [
        {'role': 'user', 'content': constraint},
        {'role': 'assistant', 'content': 'The completed QC result remains authoritative.'},
    ]
    m.checkpoint('long-task', {
        **state, 'last_turn_id': 'early-constraint', 'model_history': earlier_history,
        'native_transcript_summary': 'Private provider transcript summary must stay local.',
    })
    recent_history = [
        {'role': 'user' if i % 2 == 0 else 'assistant', 'content': f'Later safe context row {i}.'}
        for i in range(48)
    ]
    m.checkpoint('long-task', {
        **state, 'last_turn_id': 'recent-window', 'model_history': recent_history,
    })

    context = m.memory_context('long-task', provider=provider)
    assert context['history_inventory'] == {
        'recent_context_count': 48, 'checkpoint_count': 2,
        'retrieval_tool': 'read_task_memory',
    }
    rendered = json.dumps(context)
    assert constraint not in rendered
    assert 'Later safe context row' not in rendered
    assert 'Private provider transcript summary' not in rendered

    inventory = m.read_memory('long-task')
    assert inventory['context_count'] == 48
    assert all(row['content'] != constraint for row in inventory['context'])
    early_checkpoint = next(
        key for key in inventory['checkpoint_ids'] if key == identity('early-constraint')
    )
    restored = m.read_memory('long-task', checkpoint_id=early_checkpoint)
    assert restored['context'] == earlier_history
    assert 'current user instructions take precedence' in restored['note']


def test_context_inventory_counts_only_visible_regular_checkpoints(tmp_path):
    _, state = seed('inventory', tmp_path)
    m.checkpoint('inventory', {**state, 'last_turn_id': 'verified-turn'})
    archive = m.memory_root('inventory') / 'checkpoints'
    (archive / '.hidden.json').write_text('{"context": "private hidden checkpoint"}')
    (archive / '._resource.json').write_bytes(b'\x00\xb0resource fork')
    (archive / 'directory.json').mkdir()
    external = tmp_path / 'external-checkpoint.json'
    external.write_text('{"context": "private external checkpoint"}')
    (archive / 'external-link.json').symlink_to(external)

    context = m.memory_context('inventory')
    assert context['history_inventory'] == {
        'recent_context_count': 2, 'checkpoint_count': 1,
        'retrieval_tool': 'read_task_memory',
    }
    rendered = json.dumps(context)
    assert 'private hidden checkpoint' not in rendered
    assert 'private external checkpoint' not in rendered
    assert str(external) not in rendered


def test_memory_plan_titles_keep_local_filenames_private(tmp_path):
    _, state = seed('a', tmp_path)
    state['plan']['tasks'][0]['title'] = 'QC · private_intron.csv'
    m.checkpoint('a', state)
    assert 'private_intron.csv' not in json.dumps(m.read_memory('a'))


def test_user_memory_evidence_privacy_concurrency_and_forget(tmp_path):
    quote='Always use concise English reports.'
    def write(i):m.remember_user('pref-'+str(i),'Concise reports',quote,quote)
    with ThreadPoolExecutor(max_workers=5) as pool:list(pool.map(write,range(5)))
    assert len(m.user_memories())==5
    assert (m.user_memory_root()/'preferences.sqlite3').stat().st_mode & 0o777==0o600
    with pytest.raises(ValueError,match='Quote'):m.remember_user('x','bad','not said',quote)
    with pytest.raises(ValueError,match='private'):m.remember_user('x','/Users/private/key','Save path','Save path')
    m.remember_user('pref-0','','Forget pref-0','Forget pref-0',forget=True)
    assert len(m.user_memories())==4
    m.checkpoint('a',{})
    ConversationStore().trash('a');ConversationStore().purge('a')
    assert len(m.user_memories())==4


def test_tool_requires_all_pages_and_gateway_keeps_paths_local(tmp_path):
    linked(tmp_path)
    bridge=ScientificTools(state=ShellState(),graph=None,thread_id='joint',emit=lambda _:None,cancel_event=threading.Event(),register_worker=lambda _:None)
    args={'source_id':'a','summary':{'goal':'Source summary'}}
    with pytest.raises(ValueError,match='all pages'):bridge.call('write_task_memory',args)
    payload=bridge.call('read_task_memory',{'source_id':'a'})
    visible=PrivacyGateway().tool_result('read_task_memory',payload,artifacts=[])
    assert str(tmp_path) not in json.dumps(visible)
    assert bridge.call('write_task_memory',args)['saved']


def test_web_link_reopen_sources_and_status(tmp_path):
    seed('a',tmp_path);seed('b',tmp_path)
    client=TestClient(create_app())
    response=client.post('/api/conversations/link',json={'conversation_id':'joint','source_ids':['a','b']})
    assert response.status_code==200
    assert client.post('/api/conversations/link',json={'conversation_id':'joint','source_ids':['a','b']}).json()==response.json()
    sid=client.post('/api/session',json={'conversation_id':'joint'}).json()
    assert len(sid['data_sources'])==1
    assert client.get('/api/conversations/joint/memory').json()['link_status']=='preparing'
    assert client.get('/api/conversations/nonexistent/memory').status_code==404
    assert client.post('/api/conversations/link',json={'source_ids':['a']}).status_code==409
    assert client.post('/api/conversations/link',json={'source_ids':[True]}).status_code==400


def test_linked_report_uses_own_results_and_preserves_parents(tmp_path):
    from liquidbiopsy_agent.agent.conversations import conversation_scope
    original, _, _ = linked(tmp_path)
    before = original.read_bytes()
    events = []
    with conversation_scope('joint'):
        bridge = ScientificTools(state=ShellState(active_path=str(tmp_path/'dataset')),
            graph=None, thread_id='joint', emit=events.append,
            cancel_event=threading.Event())
        args = {'title': 'Linked QC comparison',
                'findings': ['Source a QC records 73 samples; source b uses the same cohort.'],
                'limitations': ['These are not independent validation cohorts.']}
        result = bridge.call('publish_report', args)
        report = Path(result['report_path'])
        assert report.is_relative_to(ConversationStore().output_root('joint'))
        assert str(report) in bridge.call('list_results', {})['artifacts']
        assert any(e.get('kind') == 'scientific_report' and e.get('path') == str(report) for e in events)
        assert 'not independent' in report.read_text()
        with pytest.raises(ValueError, match='belong to this conversation'):
            bridge.call('publish_report', {**args, 'artifact_paths': [str(original)]})
    store = ConversationStore()
    store.trash('joint')
    assert not report.exists()
    assert original.read_bytes() == before
    store.restore('joint')
    assert report.exists()


def test_archive_survives_source_purge_and_ignores_appledouble(tmp_path):
    _,state=seed('a',tmp_path);seed('b',tmp_path)
    m.checkpoint('a',{**state,'model_history':[{'role':'user','content':'Older explicit constraint'}],'last_turn_id':'old-turn'})
    archive=m.memory_root('a')/'checkpoints'
    (archive/'._resource.json').write_bytes(b'\x00\xb0resource fork')
    m.create_link('joint',['a','b'])
    inventory=m.read_memory('joint',source_id='a')
    assert identity('old-turn') in inventory['checkpoint_ids']
    store=ConversationStore();store.trash('a');store.purge('a')
    old=m.read_memory('joint',source_id='a',checkpoint_id=identity('old-turn'))
    assert old['context'][0]['content']=='Older explicit constraint'
    with pytest.raises(ValueError):m.read_memory('joint',source_id='a',checkpoint_id='../links')


def test_user_memory_custom_uri_characters(tmp_path,monkeypatch):
    monkeypatch.setenv('LIQUID_AGENT_USER_MEMORY_ROOT',str(tmp_path/'memory #1 ?test'))
    m.remember_user('format','Concise','Always concise','Always concise')
    assert m.user_memories()[0]['value']=='Concise'


def test_legacy_user_memory_migrates_without_loss(tmp_path):
    root=m.user_memory_root();root.mkdir(parents=True)
    db=root/'preferences.sqlite3'
    with sqlite3.connect(db) as con:
        con.execute('CREATE TABLE preferences (key TEXT PRIMARY KEY,value TEXT NOT NULL,evidence TEXT NOT NULL,updated_at TEXT NOT NULL)')
        con.execute('INSERT INTO preferences VALUES(?,?,?,?)',('language','English','Use English','2026-01-01T00:00:00+00:00'))
    rows=m.user_memories()
    assert rows[0]['key']=='language' and rows[0]['value']=='English'
    assert rows[0]['kind']=='workflow' and rows[0]['status']=='active' and rows[0]['version']==1


def test_user_memory_update_versions_conflicts_and_remote_disclosure(tmp_path):
    first='Always write reports in English.'
    second='I now want reports in Chinese.'
    m.remember_user('report-language','English',first,first,kind='language',source_task_id='first')
    updated=m.remember_user('report-language','Chinese',second,second,kind='language',source_task_id='second')
    assert updated['status']=='updated' and updated['version']==2
    assert [row['value'] for row in m.user_memories(provider='openai')]==['Chinese']
    private='Keep my seniority on this device only.'
    m.remember_user('career-stage','Senior researcher',private,private,kind='background',disclosure='local_only')
    assert 'Senior researcher' in json.dumps(m.user_memories(provider='local'))
    assert 'Senior researcher' not in json.dumps(m.user_memories(provider='openai'))
    with sqlite3.connect(m.user_memory_root()/'preferences.sqlite3') as con:
        old=con.execute("SELECT value,status FROM preference_history WHERE key='report-language'").fetchone()
    assert old==('English','superseded')
    forget='Forget my saved report language.'
    forgotten=m.remember_user('report-language','',forget,forget,forget=True,kind='language')
    assert forgotten['status']=='forgotten' and forgotten['version']==2


def test_same_user_memory_is_confirmed_without_revision_churn(tmp_path):
    quote='Always write reports in English.'
    first=m.remember_user('report-language','English',quote,quote,kind='language',
                          retention='adaptive',source_task_id='first')
    second=m.remember_user('report-language','English',quote,quote,kind='language',
                           retention='adaptive',source_task_id='second')
    assert first['version']==1
    assert second['status']=='confirmed' and second['version']==1
    with sqlite3.connect(m.user_memory_root()/'preferences.sqlite3') as con:
        history=con.execute("SELECT COUNT(*) FROM preference_history WHERE key='report-language'").fetchone()[0]
        current=con.execute("SELECT source_task_id,orphaned_at FROM preferences WHERE key='report-language'").fetchone()
    assert history==0 and current==('second','')


def test_adaptive_memory_fades_after_source_task_is_purged(tmp_path):
    store=ConversationStore();store.ensure('origin')
    quote='I usually prefer compact exploratory plots.'
    m.remember_user('plot-density','Compact exploratory plots',quote,quote,
                    kind='reporting',retention='adaptive',source_task_id='origin')
    durable='Always use English scientific reports.'
    m.remember_user('report-language','English',durable,durable,
                    kind='language',retention='durable',source_task_id='origin')
    store.trash('origin');store.purge('origin')
    rows={row['key']:row for row in m.user_memories()}
    assert rows['plot-density']['orphaned_at'] and rows['report-language']['status']=='active'
    expired=(datetime.now(timezone.utc)-timedelta(days=1)).isoformat()
    with sqlite3.connect(m.user_memory_root()/'preferences.sqlite3') as con:
        con.execute("UPDATE preferences SET expires_at=? WHERE key='plot-density'",(expired,))
    assert 'plot-density' not in {row['key'] for row in m.user_memories()}
    assert 'report-language' in {row['key'] for row in m.user_memories()}


def test_unconfirmed_adaptive_memory_fades_gradually_before_expiry(tmp_path):
    old='I usually prefer compact exploratory plots.'
    fresh='I usually prefer short figure captions.'
    durable='Always write reports in English.'
    m.remember_user('old-plot-style','Compact exploratory plots',old,old,
                    kind='reporting',retention='adaptive')
    m.remember_user('fresh-captions','Short figure captions',fresh,fresh,
                    kind='reporting',retention='adaptive')
    m.remember_user('report-language','English',durable,durable,
                    kind='reporting',retention='durable')
    old_date=(datetime.now(timezone.utc)-timedelta(days=120)).isoformat()
    future=(datetime.now(timezone.utc)+timedelta(days=60)).isoformat()
    with sqlite3.connect(m.user_memory_root()/'preferences.sqlite3') as con:
        con.execute("""UPDATE preferences SET updated_at=?,last_confirmed_at=?,expires_at=?
                       WHERE key='old-plot-style'""",(old_date,old_date,future))
        con.execute("""UPDATE preferences SET updated_at=?,last_confirmed_at=?
                       WHERE key='report-language'""",(old_date,old_date))
    rows={row['key']:row for row in m.user_memories()}
    assert rows['old-plot-style']['age_band']=='quarterly'
    assert 0.2 < rows['old-plot-style']['retrieval_strength'] < 1.0
    assert rows['report-language']['retrieval_strength']==1.0
    ordered=[row['key'] for row in m.user_memories() if row['kind']=='reporting']
    assert ordered.index('fresh-captions') < ordered.index('old-plot-style')


def test_task_memory_records_compact_auditable_events(tmp_path):
    _,state=seed('events',tmp_path)
    m.checkpoint('events',state)
    m.write_summary('events',{'goal':'Keep the verified QC state','completed_steps':['QC']})
    events=m.recent_task_events('events')
    assert {event['type'] for event in events} >= {'turn_checkpointed','memory_summary_updated'}
    assert 'reasoning' not in json.dumps(events).lower()


def test_dead_writer_is_labelled_interrupted_not_completed(tmp_path,monkeypatch):
    seed('a',tmp_path,running=True);seed('b',tmp_path)
    def gone(*args):raise ProcessLookupError()
    monkeypatch.setattr(m.os,'kill',gone)
    assert m.create_link('joint',['a','b'])['sources'][0]['status']=='interrupted'
