"""Actual D6 native output -> local human review -> existing Poisson API chain.

Synthetic engineering amplitudes only. No author numeric oracle, real assay,
LLM, cloud/provider request or authenticated reviewer identity is claimed.
"""
from pathlib import Path
import hashlib
import json
import os
from types import SimpleNamespace

from fastapi.testclient import TestClient
import numpy as np
import pytest

from liquidbiopsy_agent.agent.conversations import ConversationStore
from liquidbiopsy_agent.agent.privacy import artifact_id
from liquidbiopsy_agent.analysis import ddpcr_task_adapter as adapter
from liquidbiopsy_agent.web import app as web_app
from liquidbiopsy_agent.web import ddpcr_review as service
from liquidbiopsy_agent.web.job_manager import JobManager
from liquidbiopsy_agent.web.session_service import SessionService


@pytest.fixture
def native(tmp_path,monkeypatch):
    """Each security test starts from a genuinely completed native D6 task."""
    def make(*,controls=False,known=True):
        source=tmp_path/'data'/'droplets';source.mkdir(parents=True)
        rng=np.random.default_rng(43)
        centres=[[1000,1000],[5000,1500],[1500,5000],[5500,5500]]
        points=np.vstack([rng.normal(c,8,(8,2)) for c in centres])
        declarations=[]
        inputs=[('W1','sample',None,points)]
        if controls:
            def control_cloud(centres,count):
                generator=np.random.default_rng(9)
                return np.vstack([generator.normal(c,12,(count,2)) for c in centres])
            control_centres=[[1000,1000],[6000,1500],[1500,6000],[6500,6500]]
            inputs=[('W1','sample',None,control_cloud(control_centres,80)),
                    ('NEG','negative_control',None,control_cloud([control_centres[0]],100)),
                    ('A_POS','single_positive_control','A',control_cloud(control_centres[:2],100)),
                    ('B_POS','single_positive_control','B',control_cloud([control_centres[0],control_centres[2]],100))]
        for well,role,target,amplitudes in inputs:
            path=source/(well+'.csv')
            with path.open('w') as stream:
                stream.write('Ch1 Amplitude,Ch2 Amplitude\n');np.savetxt(stream,amplitudes,delimiter=',')
            declarations.append(dict(well_id=well,sample_id=well,input=path.name,run_id='synthetic-engineering',
                channel1='FAM',channel2='HEX',specimen_type='plasma',role=role,target=target,
                partition_volume_nl=.85 if known else None,dilution_factor=1.0 if known else None))
        spec=adapter.ClusteringConfiguration.model_validate_json(json.dumps(dict(
            molecular_material='cfDNA',representation='two_channel_droplet_amplitudes',platform='Bio-Rad QX200',
            assay_protocol='Synthetic amplitude engineering fixture; no actual PCR measurement',source_kind='synthetic_fixture',
            targets=['A','B'],wells=declarations,parameters=(dict(max_iterations=30,max_events=1000) if controls else
                dict(minimum_population=3,density_bins=32,max_microclusters=8,
                max_communities=16,max_spectral_clusters=4,max_iterations=30,max_events=100)))))
        sessions=SessionService();jobs=JobManager()
        monkeypatch.setattr(web_app,'SessionService',lambda:sessions);monkeypatch.setattr(web_app,'JobManager',lambda:jobs)
        app=web_app.create_app();client=TestClient(app)
        sid=client.post('/api/session',json={'conversation_id':'actual-d6-review'}).json()['session_id']
        assert client.post(f'/api/session/{sid}/dataset',json={'path':str(source)}).status_code==200
        workspace=ConversationStore().source_workspace('actual-d6-review',source)
        frozen=adapter.stage_ddpcr_contract(source,workspace,spec)
        manifest=Path(frozen['manifest_path'])
        output=workspace/'analysis'/'methods'/'actual-d6'
        adapter.run_ddpcr_task(manifest,output)
        reference=artifact_id(output/'classification.json')
        original={p:p.read_bytes() for p in [*source.iterdir(),*manifest.parent.iterdir(),*output.iterdir()] if p.is_file()}
        return SimpleNamespace(client=client,app=app,sid=sid,sessions=sessions,jobs=jobs,source=source,workspace=workspace,
            manifest=manifest,output=output,reference=reference,url=f'/api/session/{sid}/ddpcr-review',original=original)
    return make


def opened(n,**params):
    response=n.client.get(n.url,params={'artifact_id':n.reference,**params})
    assert response.status_code==200,response.text
    return response.json()


def request(n,view=None,**changes):
    view=view or opened(n)
    values=dict(artifact_id=n.reference,classification_sha256=view['classification_sha256'],
        classification_file_sha256=view['classification_file_sha256'],previous_review_sha256=None,revision=1,
        reviewer='Operator-entered engineering reviewer',label_evidence='Synthetic fixture; explicit reviewed negative/A-positive decisions, no clinical claim.',
        default_decision='exclude',confirmed=True,
        overrides=[dict(well_id='W1',event_id=i,decision='accept',targets=['A'] if i==2 else [],reason='Manual synthetic event decision') for i in (1,2,3)])
    values.update(changes)
    return values


def unchanged(n):
    assert all(p.read_bytes()==content for p,content in n.original.items())
    assert adapter.ddpcr_completion_valid(n.output/'.complete.json',n.manifest,n.workspace)


def test_actual_local_pages_filters_plot_and_accepted_only_poisson_registration(native):
    n=native();view=opened(n,limit=2,offset=2)
    assert len(view['rows'])==2 and view['rows'][0]['event_id']==3
    assert view['total_events']==32 and view['calibration']['ready'] is False
    assert view['latest_review'] is None and view['quantitative_ready']
    assert opened(n,offset=31,limit=50)['rows'][0]['event_id']==32
    assert opened(n,offset=50000)['rows']==[]
    assert n.client.get(n.url,params={'artifact_id':n.reference,'offset':50001}).status_code==422
    assert n.client.get(view['wells'][0]['plot_url']).status_code==200
    status=view['rows'][0]['status'];filtered=opened(n,status=status)
    assert all(e['status']==status for e in filtered['rows'])
    response=n.client.post(n.url,json=request(n,view));assert response.status_code==200,response.text
    saved=response.json();assert len(saved['counts'])==2
    assert saved['counts'][0]['positive_partitions']==1 and saved['counts'][0]['total_partitions']==3
    assert saved['counts'][1]['positive_partitions']==0 and saved['counts'][1]['excluded_events']==29
    q=saved['quantification'];assert q[0]['positive_fraction']==pytest.approx(1/3)
    assert q[0]['estimate']==pytest.approx(-np.log(2/3)*1000/.85)
    assert q[1]['estimate']==0 and q[1]['upper_95']>0 and q[1]['qc_flag']=='no positive partitions'
    assert saved['report_artifact_id'] in {a['id'] for a in n.client.get(f'/api/session/{n.sid}/results').json()['artifacts']}
    assert saved['counts_artifact_id'] in {a['id'] for a in saved['artifacts']}
    report=Path(next(a['path'] for a in saved['artifacts'] if a['id']==saved['report_artifact_id']))
    plot=Path(next(a['path'] for a in saved['artifacts'] if a['name']=='quantification.png'))
    native_report=Path(next(a['path'] for a in saved['artifacts'] if a['name']=='poisson_report.md'))
    expected_body=native_report.read_text().partition('\n')[2].replace('](quantification.png)',f']({plot})').lstrip()
    assert expected_body in report.read_text()
    assert f'![Quantification]({plot})' in report.read_text()
    assert '**Synthetic tutorial data. Not a patient or clinical result.**' in report.read_text()
    assert '## Measurements' in report.read_text() and '| W1 | A | 1 | 3 | 29 |' in report.read_text()
    assert '| W1 | B | 0 | 3 | 29 |' in report.read_text()
    assert n.client.get(f'/api/session/{n.sid}/artifact',params={'path':str(plot)}).status_code==200
    assert opened(n)['latest_review']['review_sha256']==saved['review_sha256']
    unchanged(n)


def test_revision_restart_exact_predecessor_and_old_report_preservation(native):
    n=native();first=n.client.post(n.url,json=request(n));assert first.status_code==200,first.text
    saved=first.json();before={Path(a['path']):Path(a['path']).read_bytes() for a in saved['artifacts']}
    stale=n.client.post(n.url,json=request(n));assert stale.status_code==409 and 'stale' in stale.text
    app=web_app.create_app();n.client=TestClient(app)
    n.sid=n.client.post('/api/session',json={'conversation_id':'actual-d6-review'}).json()['session_id']
    n.client.post(f'/api/session/{n.sid}/dataset',json={'path':str(n.source)});n.url=f'/api/session/{n.sid}/ddpcr-review'
    latest=opened(n)['latest_review'];assert latest['review']['revision']==1
    second=n.client.post(n.url,json=request(n,revision=2,previous_review_sha256=saved['review_sha256'],
        overrides=[dict(well_id='W1',event_id=1,decision='accept',targets=[],reason='Correction: reviewed negative')]))
    assert second.status_code==200,second.text
    assert second.json()['revision']==2 and second.json()['review_sha256']!=saved['review_sha256']
    assert all(p.read_bytes()==data for p,data in before.items());unchanged(n)


def test_zero_and_saturation_use_existing_semantics_without_clinical_status(native):
    n=native();body=request(n,overrides=[dict(well_id='W1',event_id=i,decision='accept',targets=['A'],reason='Saturation engineering decision') for i in (1,2,3)])
    response=n.client.post(n.url,json=body);assert response.status_code==200,response.text
    q=response.json()['quantification'];assert q[0]['estimate'] is None and q[0]['upper_95'] is None
    assert q[0]['qc_flag']=='saturated; upper bound unbounded' and q[0]['lower_95']>0
    assert q[1]['estimate']==0 and q[1]['upper_95']>0
    assert not any(key in response.json() for key in ('mrd_status','diagnosis','cancer_probability'))
    unchanged(n)


@pytest.mark.parametrize('confirmed',[False,1,'true',None])
def test_nonliteral_human_confirmation_rejected_before_quantification(native,confirmed):
    n=native();response=n.client.post(n.url,json=request(n,confirmed=confirmed))
    assert response.status_code==422 and not list(n.workspace.glob('analysis/ddpcr_reviews/*/review_*'))


def test_control_absence_does_not_authorize_auto_labels_and_unknown_volume_has_policy(native):
    n=native(known=False);view=opened(n)
    assert view['quantitative_ready'] is False and 'new D6 contract' in view['quantitative_policy']
    response=n.client.post(n.url,json=request(n,view));assert response.status_code==409 and 'actual partition volume' in response.text
    response=n.client.post(n.url,json=request(n,view,default_decision='accept_core_suggestions'))
    assert response.status_code==409 and 'Controls are unresolved' in response.text
    unchanged(n)


def test_measured_controls_allow_explicit_human_core_acceptance(native):
    n=native(controls=True);view=opened(n)
    assert view['calibration']['ready'] is True
    response=n.client.post(n.url,json=request(n,view,default_decision='accept_core_suggestions'))
    assert response.status_code==200,response.text
    assert response.json()['counts'][0]['total_partitions']>3
    assert {row['well_id'] for row in response.json()['counts']}=={'W1'}
    unchanged(n)


@pytest.mark.parametrize('what',['classification','snapshot','review'])
def test_native_source_and_review_tamper_block_without_new_history(native,what):
    n=native();body=request(n)
    if what=='review':
        first=n.client.post(n.url,json=body);assert first.status_code==200,first.text
        file=Path(next(a['path'] for a in first.json()['artifacts'] if a['name']=='review.json'))
        body.update(revision=2,previous_review_sha256=first.json()['review_sha256'])
    else:file=n.output/'classification.json' if what=='classification' else n.manifest.parent/'well_0.csv'
    file.write_bytes(file.read_bytes()+b'\nchanged')
    assert n.client.get(n.url,params={'artifact_id':n.reference}).status_code==409
    assert n.client.post(n.url,json=body).status_code==409


def test_foreign_raw_artifact_active_job_and_cross_origin_gates(native):
    n=native();body=request(n)
    other=n.client.post('/api/session',json={'conversation_id':'foreign-d6'}).json()['session_id']
    n.client.post(f'/api/session/{other}/dataset',json={'path':str(n.source)})
    assert n.client.get(f'/api/session/{other}/ddpcr-review',params={'artifact_id':n.reference}).status_code==409
    raw_id=artifact_id(n.source/'W1.csv')
    assert n.client.get(n.url,params={'artifact_id':raw_id}).status_code==409
    job=n.jobs.create_job(session_id=n.sid,kind='agent_turn')
    assert n.client.get(n.url,params={'artifact_id':n.reference}).status_code==409
    assert n.client.post(n.url,json=body).status_code==409
    job.status='completed'
    assert n.client.post(n.url,json=body,headers={'origin':'https://foreign.example'}).status_code==403
    assert n.client.get(n.url,params={'artifact_id':n.reference},headers={'origin':'https://foreign.example'}).status_code==403
    assert n.client.get(n.url,params={'artifact_id':n.reference[:20]}).status_code==422
    unchanged(n)


@pytest.mark.parametrize('alias',['symlink','hardlink'])
def test_result_aliases_are_not_review_authority(native,tmp_path,alias):
    n=native();body=request(n);file=n.output/'classification.json';outside=tmp_path/'alias.json';outside.write_bytes(file.read_bytes());file.unlink()
    if alias=='symlink':file.symlink_to(outside)
    else:os.link(outside,file)
    assert n.client.get(n.url,params={'artifact_id':n.reference}).status_code==409
    assert n.client.post(n.url,json=body).status_code==409


@pytest.mark.parametrize('invalid',['no_accepted','target','foreign_event','duplicate','arbitrary_path','file_hash'])
def test_invalid_review_never_publishes(native,invalid):
    n=native();body=request(n)
    if invalid=='no_accepted':body['overrides']=[]
    elif invalid=='target':body['overrides'][0]['targets']=['undeclared']
    elif invalid=='foreign_event':body['overrides'][0]['event_id']=99
    elif invalid=='duplicate':body['overrides'].append(body['overrides'][0])
    elif invalid=='arbitrary_path':body['output_dir']='/tmp/foreign-output'
    else:body['classification_file_sha256']='0'*64
    response=n.client.post(n.url,json=body);assert response.status_code in (409,422),response.text
    assert not list(n.workspace.glob('analysis/ddpcr_reviews/*/review_*'))
    assert not list(n.workspace.glob('analysis/ddpcr_reviews/*/.*partial'))
    unchanged(n)


@pytest.mark.parametrize('failure',['failure','cancel'])
def test_quantifier_failure_cleans_only_owned_staging_and_preserves_previous(native,monkeypatch,failure):
    from liquidbiopsy_agent.analysis import assay_tables
    n=native();first=n.client.post(n.url,json=request(n));assert first.status_code==200,first.text
    before={Path(a['path']):Path(a['path']).read_bytes() for a in first.json()['artifacts']}
    original=assay_tables.run_assay_table
    def fail(*args,**kwargs):
        if failure=='failure':raise RuntimeError('Injected quantifier cancellation before publication')
        n.jobs.active_jobs(session_id=n.sid)[0].cancel_event.set()
        return original(*args,**kwargs)
    monkeypatch.setattr(assay_tables,'run_assay_table',fail)
    response=n.client.post(n.url,json=request(n,revision=2,previous_review_sha256=first.json()['review_sha256']))
    assert response.status_code==409 and ('cancellation' in response.text or 'cancelled' in response.text)
    assert len(list(n.workspace.glob('analysis/ddpcr_reviews/*/review_*')))==1
    assert not list(n.workspace.glob('analysis/ddpcr_reviews/*/.*partial'))
    assert all(p.read_bytes()==data for p,data in before.items());unchanged(n)


def test_concurrent_same_revision_cannot_fork_or_replace_history(native):
    from concurrent.futures import ThreadPoolExecutor
    n=native();body=request(n)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(lambda _:n.client.post(n.url,json=body),range(2)))
    assert sorted(r.status_code for r in responses)==[200,409]
    assert len(list(n.workspace.glob('analysis/ddpcr_reviews/*/review_*')))==1
    assert opened(n)['latest_review']['review']['revision']==1
    unchanged(n)


def test_output_space_and_dependency_gate_do_not_publish(native,monkeypatch):
    n=native();body=request(n)
    original=service.find_spec
    monkeypatch.setattr(service,'find_spec',lambda name:None if name=='statsmodels' else original(name))
    response=n.client.post(n.url,json=body);assert response.status_code==409 and 'dependencies missing' in response.text
    monkeypatch.setattr(service,'find_spec',original)
    monkeypatch.setattr(service.shutil,'disk_usage',lambda path:SimpleNamespace(free=0))
    response=n.client.post(n.url,json=body);assert response.status_code==409 and 'free output space' in response.text
    assert not list(n.workspace.glob('analysis/ddpcr_reviews/*/review_*'));unchanged(n)
