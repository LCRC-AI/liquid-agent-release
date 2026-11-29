"""Owned D6 task engineering; all amplitudes are synthetic, no assay oracle."""
from pathlib import Path
import hashlib
import json
import os
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest

from liquidbiopsy_agent.analysis import ddpcr_task_adapter as a
from liquidbiopsy_agent.analysis import ddpcr_clustering as core


def source(root,wells=1,**updates):
    root.mkdir();rng=np.random.default_rng(13)
    points=np.vstack([rng.normal(c,10,(8,2)) for c in ([1000,1000],[5000,1200],[1200,5000])])
    declarations=[]
    for i in range(wells):
        path=root/f'well{i}.csv'
        with path.open('w') as stream:
            stream.write('Ch1 Amplitude,Ch2 Amplitude\n')
            np.savetxt(stream,points,delimiter=',')
        declarations.append({'well_id':f'W{i}','sample_id':f'S{i}','input':path.name,'run_id':'synthetic-run','channel1':'HEX','channel2':'FAM','specimen_type':'plasma'})
    values={'molecular_material':'cfDNA','representation':'two_channel_droplet_amplitudes','platform':'Bio-Rad QX200','assay_protocol':'Explicit synthetic engineering amplitudes; no actual PCR assay',
        'source_kind':'synthetic_fixture','targets':['A','B'],'wells':declarations,
        'parameters':{'minimum_population':3,'density_bins':32,'max_microclusters':8,'max_communities':16,'max_spectral_clusters':4,'max_iterations':30,'max_events':100}}
    values.update(updates)
    return a.ClusteringConfiguration.model_validate_json(json.dumps(values))


def staged(tmp_path,**kwargs):
    spec=source(tmp_path/'source',**kwargs)
    workspace=tmp_path/'owned';receipt=a.stage_ddpcr_contract(tmp_path/'source',workspace,spec)
    return spec,workspace,Path(receipt['manifest_path']),receipt


def test_configuration_and_readiness_read_actual_amplitudes_without_analysis(tmp_path,monkeypatch):
    spec=source(tmp_path/'source');before={p.name:p.read_bytes() for p in (tmp_path/'source').iterdir()}
    for name in ['run_ddpcr_clustering','sequential_density','faithful_spectral','microcluster_density_modes','calibrate_controls','apply_ddpcr_review']:
        monkeypatch.setattr(core,name,lambda *args,**kwargs:pytest.fail('configuration/readiness attempted analysis or human review'))
    workspace=tmp_path/'owned';receipt=a.stage_ddpcr_contract(tmp_path/'source',workspace,spec)
    assert receipt['analysis_started'] is False and receipt['validation_level']=='V1'
    path=Path(receipt['manifest_path']);task=a.ddpcr_task_specs(path,workspace)[0]
    assert task['ready'] and task['key'].startswith('method_ddpcr_')
    assert {p.name:p.read_bytes() for p in (tmp_path/'source').iterdir()}==before
    body=json.loads(path.read_text());actual=hashlib.sha256((tmp_path/'source'/'well0.csv').read_bytes()).hexdigest()
    assert body['wells'][0]['input_sha256']==receipt['input_sha256']['well_0']==actual
    assert body['wells'][0]['partition_volume_nl'] is None
    assert not list(workspace.rglob('classification.json'))


def test_actual_native_three_family_task_artifacts_review_pending_and_cache(tmp_path):
    _,workspace,manifest,_=staged(tmp_path);before={p.name:p.read_bytes() for p in manifest.parent.iterdir()}
    task=a.ddpcr_task_specs(manifest,workspace)[0];progress=[]
    result=a.run_ddpcr_task(**task['parameters'],progress_callback=progress.append);output=Path(result['output_dir'])
    assert a.REQUIRED_FILES<={p.name for p in output.iterdir()}
    from liquidbiopsy_agent.visualization.figure_export import source_status
    assert source_status(next(output.glob("*.png")))["available"]
    assert not (output / ".figure_sources").exists()
    classification=json.loads((output/'classification.json').read_text())
    assert len(classification['wells'][0]['algorithms'])==3
    assert len(result['generated_files'])==8 and result['validation_level']=='V1'
    assert result['execution_state']=='clustering_completed_review_pending'
    summary=json.loads((output/'summary.json').read_text());review=json.loads((output/'review_template.json').read_text())
    assert summary['quantitative_counts_exported'] is False and summary['human_review_state']=='pending'
    assert review['signed_or_authorized'] is False and review['reviewer'] is None
    assert 'reviewed_partitions.csv' not in [p.name for p in output.iterdir()]
    assert not any('Poisson' in p.name for p in output.iterdir())
    assert a.ddpcr_completion_valid(output/'.complete.json',manifest,workspace)
    assert not a.ddpcr_completion_valid(output/'.complete.json',manifest,tmp_path/'foreign-owner')
    assert progress[-1]['stage']=='ddpcr_task_publish'
    assert {p.name:p.read_bytes() for p in manifest.parent.iterdir()}==before
    with pytest.raises(ValueError,match='history'):a.run_ddpcr_task(**task['parameters'])
    (output/'droplet_classification.csv').write_bytes((output/'droplet_classification.csv').read_bytes()+b'changed')
    assert not a.ddpcr_completion_valid(output/'.complete.json',manifest,workspace)


def test_32_sample_plots_more_than_32_owned_artifacts_fit_hash_completion(tmp_path):
    _,workspace,manifest,_=staged(tmp_path,wells=32)
    result=a.run_ddpcr_task(manifest,workspace/'result')
    assert len(result['generated_files'])==39
    marker=json.loads((workspace/'result'/'.complete.json').read_text())
    assert len(marker['artifact_sha256'])==39 and a.ddpcr_completion_valid(workspace/'result'/'.complete.json',manifest,workspace)
    assert len(list((workspace/'result').glob('well-*.png')))==32


@pytest.mark.parametrize('change',[{'platform':None},{'molecular_material':None}])
def test_unknown_metadata_preserved_and_blocks_readiness_not_fabricated(tmp_path,change):
    spec,workspace,manifest,_=staged(tmp_path,**change)
    body=json.loads(manifest.read_text());key=next(iter(change))
    assert body[key] is None
    assert not a.ddpcr_task_specs(manifest,workspace)[0]['ready']
    with pytest.raises(ValueError,match='unknown'):a.run_ddpcr_task(manifest,workspace/'bad')
    assert not (workspace/'bad').exists()


@pytest.mark.parametrize('change',[{'platform':'QIAcuity'},{'molecular_material':'RNA'},{'human_review_confirmed':True},{'research_permission_confirmed':True}])
def test_incompatible_metadata_and_model_permission_flags_fail_strictly(tmp_path,change):
    with pytest.raises(ValueError):source(tmp_path/'source',**change)


def test_strict_json_arrays_do_not_relax_strings_numeric_fields_or_wrong_specimen(tmp_path):
    spec=source(tmp_path/'source');body=spec.model_dump(mode='json')
    assert a.ClusteringConfiguration.model_validate_json(json.dumps(body)).targets==('A','B')
    body['parameters']['max_iterations']='30'
    with pytest.raises(ValueError):a.ClusteringConfiguration.model_validate_json(json.dumps(body))
    body['parameters']['max_iterations']=30;body['wells'][0]['specimen_type']='FFPE'
    with pytest.raises(ValueError,match='cfDNA'):a.ClusteringConfiguration.model_validate_json(json.dumps(body))


def test_foreign_path_traversal_symlink_and_role_alias(tmp_path):
    spec=source(tmp_path/'source');outside=tmp_path/'outside.csv';outside.write_bytes((tmp_path/'source'/'well0.csv').read_bytes())
    for name in ('../outside.csv',str(outside),'C:\\outside.csv'):
        body=spec.model_dump(mode='json');body['wells'][0]['input']=name
        bad=a.ClusteringConfiguration.model_validate_json(json.dumps(body))
        with pytest.raises(ValueError,match='relative'):a.stage_ddpcr_contract(tmp_path/'source',tmp_path/'owned',bad)
    (tmp_path/'source'/'escape.csv').symlink_to(outside)
    body=spec.model_dump(mode='json');body['wells'][0]['input']='escape.csv'
    with pytest.raises(ValueError,match='symlink'):a.stage_ddpcr_contract(tmp_path/'source',tmp_path/'owned',a.ClusteringConfiguration.model_validate_json(json.dumps(body)))
    body=spec.model_dump(mode='json');body['wells'].append({**body['wells'][0],'well_id':'W1','sample_id':'S1'})
    with pytest.raises(ValueError,match='alias'):a.stage_ddpcr_contract(tmp_path/'source',tmp_path/'owned',a.ClusteringConfiguration.model_validate_json(json.dumps(body)))


def test_free_space_expected_hash_and_event_budget_fail_without_fitting(tmp_path,monkeypatch):
    spec=source(tmp_path/'source');body=spec.model_dump(mode='json');body['wells'][0]['input_sha256']='0'*64
    with pytest.raises(ValueError,match='controller'):a.stage_ddpcr_contract(tmp_path/'source',tmp_path/'owned',a.ClusteringConfiguration.model_validate_json(json.dumps(body)))
    monkeypatch.setattr(a.shutil,'disk_usage',lambda p:type('Disk',(),{'free':0})())
    with pytest.raises(ValueError,match='free space'):a.stage_ddpcr_contract(tmp_path/'source',tmp_path/'owned',spec)
    assert not list((tmp_path/'owned').rglob('input.method.json'))


def test_readiness_actual_header_and_event_budget_rejected(tmp_path):
    _,workspace,manifest,_=staged(tmp_path,max_total_events=3)
    assert not a.ddpcr_task_specs(manifest,workspace)[0]['ready']
    # A second independent fixture has a bad actual export header.
    other=tmp_path/'other';other.mkdir();spec=source(other/'source')
    (other/'source'/'well0.csv').write_text('FAM,HEX\n1,2\n')
    receipt=a.stage_ddpcr_contract(other/'source',other/'owned',spec)
    assert not a.ddpcr_task_specs(receipt['manifest_path'],other/'owned')[0]['ready']


def test_changed_parameters_new_task_identity_and_tamper_refusal(tmp_path):
    spec,workspace,manifest,_=staged(tmp_path)
    first=a.ddpcr_task_specs(manifest,workspace)[0]['key']
    body=spec.model_dump(mode='json');body['parameters']['seed']=9
    changed=a.ClusteringConfiguration.model_validate_json(json.dumps(body))
    receipt=a.stage_ddpcr_contract(tmp_path/'source',workspace,changed)
    assert a.ddpcr_task_specs(receipt['manifest_path'],workspace)[0]['key']!=first
    body=json.loads(manifest.read_text());body['parameters']['seed']=7;manifest.write_text(json.dumps(body))
    assert not a.ddpcr_task_specs(manifest,workspace)[0]['ready']


def test_cancel_and_source_change_clean_only_current_snapshot(tmp_path,monkeypatch):
    spec=source(tmp_path/'source');workspace=tmp_path/'owned';workspace.mkdir();history=workspace/'history';history.write_text('keep')
    event=Event();event.set()
    with pytest.raises(InterruptedError):a.stage_ddpcr_contract(tmp_path/'source',workspace,spec,cancel_event=event)
    original=a._hash
    def mutate(path,event=None):
        value=original(path,event)
        if path.parent.name!='source' and path.name=='well_0.csv':
            source_path=tmp_path/'source'/'well0.csv';source_path.write_bytes(source_path.read_bytes()+b'\n')
        return value
    monkeypatch.setattr(a,'_hash',mutate)
    with pytest.raises(ValueError,match='changed during'):a.stage_ddpcr_contract(tmp_path/'source',workspace,spec)
    assert history.read_text()=='keep' and not list(workspace.rglob('input.method.json'))


def test_run_mutation_cancellation_output_budget_preserves_history(tmp_path,monkeypatch):
    _,workspace,manifest,_=staged(tmp_path);event=Event();event.set()
    with pytest.raises(InterruptedError):a.run_ddpcr_task(manifest,workspace/'cancelled',cancel_event=event)
    path=manifest.parent/json.loads(manifest.read_text())['wells'][0]['input']
    def mutate(progress):
        if progress['stage']=='droplet_density':path.write_bytes(path.read_bytes()+b'\n')
    with pytest.raises(ValueError,match='changed|SHA256'):a.run_ddpcr_task(manifest,workspace/'changed',progress_callback=mutate)
    assert not (workspace/'changed').exists() and not list(workspace.glob('.*.adapter-*'))
    separate=tmp_path/'separate';separate.mkdir();_,ws,m,_=staged(separate)
    monkeypatch.setattr(a,'MAX_ARTIFACT_BYTES',100)
    with pytest.raises(ValueError,match='artifact'):a.run_ddpcr_task(m,ws/'large')
    assert not (ws/'large').exists() and not list(ws.glob('.*.adapter-*'))


def test_manifest_64kb_and_33_well_scopes_are_not_silent_truncation(tmp_path):
    with pytest.raises(ValueError):source(tmp_path/'source',wells=33)
    workspace=tmp_path/'owned';workspace.mkdir();path=workspace/'oversized.method.json';path.write_bytes(b' '*64001)
    assert not a.ddpcr_task_specs(path,workspace)[0]['ready']


def test_native_controller_manifest_tamper_and_cross_owner_input_gate(tmp_path):
    _,workspace,manifest,_=staged(tmp_path)
    assert not a.ddpcr_task_specs(manifest,tmp_path/'other-owner')[0]['ready']
    (manifest.parent/'native.input.json').write_text('{}')
    assert not a.ddpcr_task_specs(manifest,workspace)[0]['ready']


@pytest.mark.parametrize('specimen',['FFPE','cell_line'])
def test_non_liquid_specimens_are_reference_only_not_observed_product(tmp_path,specimen):
    spec=source(tmp_path/'source',molecular_material='DNA')
    body=spec.model_dump(mode='json');body['wells'][0]['specimen_type']=specimen
    body['source_kind']='observed_assay'
    with pytest.raises(ValueError,match='liquid-biopsy'):a.ClusteringConfiguration.model_validate_json(json.dumps(body))
    for kind in ('synthetic_fixture','author_reference'):
        body['source_kind']=kind
        config=a.ClusteringConfiguration.model_validate_json(json.dumps(body))
        receipt=a.stage_ddpcr_contract(tmp_path/'source',tmp_path/'owned',config)
        assert json.loads(Path(receipt['manifest_path']).read_text())['source_kind']==kind
        assert a.ddpcr_task_specs(receipt['manifest_path'],tmp_path/'owned')[0]['ready']


def test_internal_symlinks_hardlinks_and_symlink_directory_components_rejected(tmp_path):
    spec=source(tmp_path/'source');body=spec.model_dump(mode='json')
    path=tmp_path/'source'/'well0.csv';link=path.with_name('internal.csv');link.symlink_to(path)
    body['wells'][0]['input']=link.name
    with pytest.raises(ValueError,match='symlink'):a.stage_ddpcr_contract(path.parent,tmp_path/'owned',a.ClusteringConfiguration.model_validate_json(json.dumps(body)))
    link.unlink();os.link(path,link)
    with pytest.raises(ValueError,match='hardlink'):a.stage_ddpcr_contract(path.parent,tmp_path/'owned',spec)
    link.unlink();alias=tmp_path/'source-alias';alias.symlink_to(path.parent,target_is_directory=True)
    with pytest.raises(ValueError,match='symlink'):a.stage_ddpcr_contract(alias,tmp_path/'owned',spec)
    workspace=tmp_path/'real-owned';workspace.mkdir();owned_link=tmp_path/'owned-link';owned_link.symlink_to(workspace,target_is_directory=True)
    with pytest.raises(ValueError,match='symlink'):a.stage_ddpcr_contract(path.parent,owned_link,spec)


def test_manifest_completion_output_symlinks_and_unlisted_cache_files_rejected(tmp_path):
    _,workspace,manifest,_=staged(tmp_path)
    link=manifest.with_name('link.method.json');link.symlink_to(manifest)
    assert not a.ddpcr_task_specs(link,workspace)[0]['ready']
    with pytest.raises(ValueError,match='symlink'):a.run_ddpcr_task(link,workspace/'bad-manifest')
    parent=workspace/'parent';parent.mkdir();parentlink=workspace/'parent-alias';parentlink.symlink_to(parent,target_is_directory=True)
    with pytest.raises(ValueError,match='symlink'):a.run_ddpcr_task(manifest,parentlink/'result')
    with pytest.raises(ValueError,match='outside'):a.run_ddpcr_task(manifest,tmp_path/'source'/'result')
    result=a.run_ddpcr_task(manifest,workspace/'result');output=Path(result['output_dir']);marker=output/'.complete.json'
    extra=output/'unlisted.txt';extra.write_text('foreign result')
    assert not a.ddpcr_completion_valid(marker,manifest,workspace)
    extra.unlink();sidecar=output/'._summary.json';sidecar.write_bytes(b'\x00\x05\x16\x07valid-AppleDouble')
    assert a.ddpcr_completion_valid(marker,manifest,workspace)
    sidecar.write_bytes(b'not-AppleDouble')
    assert not a.ddpcr_completion_valid(marker,manifest,workspace)
    sidecar.unlink();real=output/'.original-complete.json';marker.rename(real);marker.symlink_to(real)
    assert not a.ddpcr_completion_valid(marker,manifest,workspace)
    marker.unlink();real.rename(marker)
    assert not a.ddpcr_completion_valid(marker,link,workspace)


@pytest.mark.parametrize('phase',['configuration','readiness','execution'])
def test_wall_budget_includes_controller_hash_before_any_fit(tmp_path,monkeypatch,phase):
    spec=source(tmp_path/'source',max_wall_seconds=0.5);workspace=tmp_path/'owned'
    if phase!='configuration':manifest=Path(a.stage_ddpcr_contract(tmp_path/'source',workspace,spec)['manifest_path'])
    clock=[0.0];monkeypatch.setattr(a,'time',SimpleNamespace(monotonic=lambda:clock[0]))
    original=a._hash
    def slow_hash(path,event=None):
        clock[0]+=1.0
        return original(path,event)
    monkeypatch.setattr(a,'_hash',slow_hash)
    monkeypatch.setattr(core,'run_ddpcr_clustering',lambda *args,**kwargs:pytest.fail('expired hash phase reached fitting'))
    if phase=='configuration':
        with pytest.raises(TimeoutError,match='wall budget'):a.stage_ddpcr_contract(tmp_path/'source',workspace,spec)
        assert not list(workspace.rglob('input.method.json'))
    elif phase=='readiness':
        task=a.ddpcr_task_specs(manifest,workspace)[0]
        assert not task['ready'] and 'wall budget' in task['rationale']
    else:
        with pytest.raises(TimeoutError,match='wall budget'):a.run_ddpcr_task(manifest,workspace/'expired')
        assert not (workspace/'expired').exists()


def test_wall_budget_includes_schema_preflight_and_cleans_no_historical_run(tmp_path,monkeypatch):
    _,workspace,manifest,_=staged(tmp_path,max_wall_seconds=0.5)
    history=workspace/'history.txt';history.write_text('keep')
    clock=[0.0];monkeypatch.setattr(a,'time',SimpleNamespace(monotonic=lambda:clock[0]))
    original=core.read_amplitudes
    def slow_preflight(*args,**kwargs):
        value=original(*args,**kwargs);clock[0]+=1.0;return value
    monkeypatch.setattr(core,'read_amplitudes',slow_preflight)
    monkeypatch.setattr(core,'run_ddpcr_clustering',lambda *args,**kwargs:pytest.fail('expired preflight reached fitting'))
    with pytest.raises(TimeoutError,match='wall budget'):a.run_ddpcr_task(manifest,workspace/'expired')
    assert history.read_text()=='keep' and not (workspace/'expired').exists()


def test_plot_removal_cannot_be_hidden_by_editing_completion_artifact_list(tmp_path):
    _,workspace,manifest,_=staged(tmp_path)
    a.run_ddpcr_task(manifest,workspace/'result');marker=workspace/'result'/'.complete.json'
    body=json.loads(marker.read_text());plot=next((workspace/'result').glob('well-*.png'))
    plot.unlink();body['artifact_sha256'].pop(plot.name);marker.write_text(json.dumps(body))
    assert not a.ddpcr_completion_valid(marker,manifest,workspace)
