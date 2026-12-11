import json
import pytest
from liquidbiopsy_agent.agent import skill_reviews as sr
from liquidbiopsy_agent.agent.skill_runtime import load_skill

@pytest.fixture
def skill(tmp_path,monkeypatch):
    monkeypatch.setenv('LIQUID_BIOPSY_SKILLS_ROOT',str(tmp_path))
    from liquidbiopsy_agent.agent.skills import refresh_skill_cache
    refresh_skill_cache()
    return 'default:scientific-visualization'

def draft(key,thread='test'):
    return sr.propose(thread,key,[{'before':'','after':'## Personal display preference\nUse a blue palette for exploratory plots.'}],
        'Reusable visual preference.','Prefer blue plots.','Prefer blue plots.')

def test_draft_review_persistence_and_effective_skill(skill):
    original=load_skill(skill)['skills'][-1]['instructions']
    item=draft(skill)
    assert load_skill(skill)['skills'][-1]['instructions']==original
    assert draft(skill)['id']==item['id']
    sr.review('test',item['id'],'accept')
    assert 'Personal display preference' in load_skill(skill)['skills'][-1]['instructions']
    assert sr.proposals('test')[0]['hunks'][0]['status']=='accepted'
    sr.review('test',item['id'],'accept') # idempotent

def test_reject_and_cross_thread_fail_closed(skill):
    original=load_skill(skill)['skills'][-1]['instructions'];item=draft(skill)
    with pytest.raises(ValueError):sr.review('other',item['id'],'accept')
    sr.review('test',item['id'],'reject')
    assert load_skill(skill)['skills'][-1]['instructions']==original

def test_partial_accept_and_reject(skill):
    original=load_skill(skill)['skills'][-1]['instructions'];lines=original.splitlines()
    before=next(line for line in lines if len(line)>50)
    item=sr.propose('test',skill,[{'before':before,'after':before+' Use blue when appropriate.'},
        {'before':'','after':'## Optional preference\nKeep plot titles short.'}],'Display preference','Prefer blue plots.','Prefer blue plots.')
    assert len(item['hunks'])>=2
    sr.review('test',item['id'],'accept',item['hunks'][0]['id'])
    sr.review('test',item['id'],'reject')
    body=load_skill(skill)['skills'][-1]['instructions']
    assert 'Use blue when appropriate.' in body and 'Optional preference' not in body

def test_conflicting_drafts_and_unquoted_evidence(skill):
    first=draft(skill)
    second=sr.propose('other',skill,[{'before':'','after':'Another preference.'}],'Reusable','Another','Another')
    sr.review('test',first['id'],'accept')
    with pytest.raises(ValueError,match='changed'):sr.review('other',second['id'],'accept')
    with pytest.raises(ValueError,match='Quote'):sr.propose('test',skill,[{'before':'','after':'bad'}],'why','not said','hello')

def test_reflection_is_a_peer_and_can_draft_its_own_review(skill):
    import threading
    from liquidbiopsy_agent.agent.skill_runtime import skill_catalog
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.shell import ShellState
    key='default:reflective-learning'
    entry=next(s for s in skill_catalog() if s['key']==key)
    assert entry['tier']=='orchestrator' and entry['parent'] is None
    original=load_skill(key)['skills'][-1]['instructions']
    state=ShellState();events=[]
    bridge=ScientificTools(state=state,graph=None,thread_id='reflection',emit=events.append,cancel_event=threading.Event())
    bridge.user_message='In future, include a boundary example for each learned preference.'
    result=bridge.call('propose_skill_change',{'key':key,'before':'','after':'For each preference, include one concise example of when it does not apply.',
        'reason':'Durable review preference.','evidence':bridge.user_message})
    assert result['applied'] is False and not bridge.runs and state.assistant_plan is None
    assert load_skill(key)['skills'][-1]['instructions']==original
    item=sr.proposals('reflection')[0]
    with pytest.raises(ValueError,match='Change not found'):sr.review('reflection',item['id'],'accept','999')
    sr.review('reflection',item['id'],'accept')
    assert 'For each preference' in load_skill(key)['skills'][-1]['instructions']

def test_cli_show_reads_accepted_guidance(skill,capsys):
    from liquidbiopsy_agent.shell import _show_skill_document
    item=draft(skill);sr.review('test',item['id'],'accept')
    _show_skill_document(None,'scientific-visualization')
    assert 'Personal display preference' in capsys.readouterr().out
