"""D9 owned typed task engineering; synthetic fragments are not patient evidence."""
from pathlib import Path
import hashlib
import json
import os
from threading import Event
from types import SimpleNamespace

import pytest

from liquidbiopsy_agent.analysis import fragmentation_origin_task_adapter as a
from liquidbiopsy_agent.analysis import fragmentation_cell_origin as core
from liquidbiopsy_agent.analysis import ddpcr_task_adapter as shared
from test_fragmentation_cell_origin import fixture_manifest


def source(tmp_path,samples=1):
    path,body=fixture_manifest(tmp_path)
    body['parameters'].update(max_fragments=1000000,max_alignments=10000000)
    body.pop('gene_regions_sha256');body['expression_reference'].pop('input_sha256')
    original=body['samples'][0];original.pop('input_sha256')
    body['samples']=[]
    for i in range(samples):
        name=f'fragments{i}.bed';(path.parent/name).write_bytes((path.parent/'fragments.bed').read_bytes())
        body['samples'].append({**original,'sample_id':f'S{i}','input':name})
    spec=a.OriginConfiguration.model_validate_json(json.dumps(body))
    return spec,path


def staged(tmp_path,**kwargs):
    spec,original=source(tmp_path,**kwargs);workspace=tmp_path/'owned'
    receipt=a.stage_origin_contract(original.parent,workspace,spec)
    return spec,workspace,Path(receipt['manifest_path']),receipt


def test_configuration_real_reference_readiness_no_wps_fft_score_fit(tmp_path,monkeypatch):
    spec,original=source(tmp_path);before={p.name:p.read_bytes() for p in original.parent.iterdir()}
    for name in ['run_fragmentation_cell_origin','periodogram','band_intensity','gene_wps','score_cell_origins','compare_cohort_ranks']:
        monkeypatch.setattr(core,name,lambda *args,**kwargs:pytest.fail('configuration/readiness executed scientific analysis'))
    workspace=tmp_path/'owned';receipt=a.stage_origin_contract(original.parent,workspace,spec)
    manifest=Path(receipt['manifest_path']);task=a.origin_task_specs(manifest,workspace)[0]
    assert task['ready'] and task['key'].startswith('method_origin_') and receipt['analysis_started'] is False
    body=json.loads(manifest.read_text())
    for role in ['gene_regions','expression_reference','sample_0']:assert len(receipt['input_sha256'][role])==64
    assert body['samples'][0]['patient_id'] is None and body['samples'][0]['input_index'] is None
    assert {p.name:p.read_bytes() for p in original.parent.iterdir()}==before
    assert not list(workspace.rglob('origin.json'))


def test_actual_wps_fft_numeric_artifacts_history_hash_completion(tmp_path):
    _,workspace,manifest,_=staged(tmp_path);before={p.name:p.read_bytes() for p in manifest.parent.iterdir()}
    task=a.origin_task_specs(manifest,workspace)[0];progress=[]
    result=a.run_origin_task(**task['parameters'],progress_callback=progress.append);output=Path(result['output_dir'])
    assert a.REQUIRED_FILES<={p.name for p in output.iterdir()}
    assert result['validation_level']=='V1' and len(result['generated_files'])==7
    assert result['execution_state']=='experimental_ranking_complete'
    data=json.loads((output/'origin.json').read_text());assert len(data['samples'][0]['gene_intensities'])==3
    assert data['samples'][0]['origin']['cells'][0]['rank']==1
    assert a.origin_completion_valid(output/'.complete.json',manifest,workspace)
    assert not a.origin_completion_valid(output/'.complete.json',manifest,tmp_path/'other-owner')
    assert progress[-1]['stage']=='origin_task_publish'
    assert {p.name:p.read_bytes() for p in manifest.parent.iterdir()}==before
    with pytest.raises(ValueError,match='history'):a.run_origin_task(**task['parameters'])
    (output/'gene_intensities.tsv').write_bytes((output/'gene_intensities.tsv').read_bytes()+b'changed')
    assert not a.origin_completion_valid(output/'.complete.json',manifest,workspace)


def test_32_sample_plots_and_38_owned_artifacts_are_completely_hashed(tmp_path):
    _,workspace,manifest,_=staged(tmp_path,samples=32)
    result=a.run_origin_task(manifest,workspace/'result')
    assert len(result['generated_files'])==38
    marker=json.loads((workspace/'result'/'.complete.json').read_text())
    assert len(marker['artifact_sha256'])==38
    assert len(list((workspace/'result').glob('origin-*.png')))==32
    assert a.origin_completion_valid(workspace/'result'/'.complete.json',manifest,workspace)


def _make_bam(source_dir,bed):
    pysam=pytest.importorskip('pysam');rows=[]
    for i,line in enumerate(bed.read_text().splitlines()):
        chrom,left,right=line.split('\t');left,right=int(left),int(right);rid=int(chrom[-1])-1
        for flag,pos,mate,tlen in [(99,left,right-50,right-left),(147,right-50,left,left-right)]:
            row=pysam.AlignedSegment();row.query_name=f'molecule{i}';row.flag=flag;row.reference_id=rid;row.reference_start=pos
            row.next_reference_id=rid;row.next_reference_start=mate;row.template_length=tlen;row.mapping_quality=60
            row.cigartuples=[(0,50)];row.query_sequence='A'*50;row.query_qualities=pysam.qualitystring_to_array('I'*50);rows.append(row)
    path=source_dir/'actual.bam'
    with pysam.AlignmentFile(path,'wb',header={'HD':{'VN':'1.6','SO':'coordinate'},'SQ':[{'SN':f'chr{i}','LN':50000} for i in range(1,4)]}) as bam:
        for row in sorted(rows,key=lambda r:(r.reference_id,r.reference_start,r.query_name,r.flag)):bam.write(row)
    pysam.index(str(path));return path


def test_actual_bam_bai_roles_hashed_frozen_verified_and_executed(tmp_path):
    spec,original=source(tmp_path);bam=_make_bam(original.parent,original.parent/'fragments0.bed')
    values=spec.model_dump(mode='json');values['samples'][0].update(input=bam.name,representation='proper_paired_bam',input_index=bam.name+'.bai')
    config=a.OriginConfiguration.model_validate_json(json.dumps(values));workspace=tmp_path/'owned'
    receipt=a.stage_origin_contract(original.parent,workspace,config);manifest=Path(receipt['manifest_path'])
    assert receipt['input_sha256']['sample_0']==hashlib.sha256(bam.read_bytes()).hexdigest()
    assert receipt['input_sha256']['sample_0_index']==hashlib.sha256(Path(str(bam)+'.bai').read_bytes()).hexdigest()
    assert a.origin_task_specs(manifest,workspace)[0]['ready']
    result=a.run_origin_task(manifest,workspace/'result');data=json.loads((Path(result['output_dir'])/'origin.json').read_text())
    assert data['samples'][0]['fragments']['representation']=='proper_paired_bam'
    index=manifest.parent/json.loads(manifest.read_text())['samples'][0]['input_index'];index.write_bytes(index.read_bytes()+b'changed')
    assert not a.origin_task_specs(manifest,workspace)[0]['ready']
    assert not a.origin_completion_valid(workspace/'result'/'.complete.json',manifest,workspace)


def test_actual_empty_bam_and_conflicting_assembly_tag_fail_readiness(tmp_path):
    pysam=pytest.importorskip('pysam');spec,original=source(tmp_path)
    path=original.parent/'empty.bam'
    with pysam.AlignmentFile(path,'wb',header={'SQ':[{'SN':f'chr{i}','LN':50000} for i in range(1,4)]}):pass
    body=spec.model_dump(mode='json');body['samples'][0].update(input=path.name,representation='proper_paired_bam')
    config=a.OriginConfiguration.model_validate_json(json.dumps(body));workspace=tmp_path/'owned'
    receipt=a.stage_origin_contract(original.parent,workspace,config)
    assert not a.origin_task_specs(receipt['manifest_path'],workspace)[0]['ready']
    with pysam.AlignmentFile(path,'wb',header={'SQ':[{'SN':f'chr{i}','LN':50000,'AS':'GRCh37'} for i in range(1,4)]}):pass
    receipt=a.stage_origin_contract(original.parent,workspace,config)
    task=a.origin_task_specs(receipt['manifest_path'],workspace)[0]
    assert not task['ready'] and 'assembly tag' in task['rationale']


@pytest.mark.parametrize('field,value', [('molecular_material','cfRNA'),('representation','center_bed'),('library_strategy','RNA_seq')])
def test_incompatible_assay_material_representation_never_coerced(tmp_path,field,value):
    spec,_=source(tmp_path);body=spec.model_dump(mode='json');body['samples'][0][field]=value
    with pytest.raises(ValueError):a.OriginConfiguration.model_validate_json(json.dumps(body))


def test_json_tuple_arrays_strict_parameters_and_unknown_patient_boundaries(tmp_path):
    spec,_=source(tmp_path);body=spec.model_dump(mode='json')
    assert a.OriginConfiguration.model_validate_json(json.dumps(body)).samples[0].patient_id is None
    body['parameters']['max_fragments']='1000'
    with pytest.raises(ValueError):a.OriginConfiguration.model_validate_json(json.dumps(body))
    body['parameters']['max_fragments']=1000;body['expression_reference'].update(donor_partition='training_only',training_patient_ids=['P1'],evaluated_patient_ids=['P2'])
    with pytest.raises(ValueError,match='evaluated'):a.OriginConfiguration.model_validate_json(json.dumps(body))
    body['samples'][0]['patient_id']='P2';a.OriginConfiguration.model_validate_json(json.dumps(body))
    body['expression_reference']['evaluated_patient_ids']=['P1']
    with pytest.raises(ValueError,match='overlap'):a.OriginConfiguration.model_validate_json(json.dumps(body))


def test_real_gene_expression_schema_overlap_build_reference_gates(tmp_path):
    spec,original=source(tmp_path)
    body=spec.model_dump(mode='json');body['expression_reference']['reference_build']='GRCh37'
    with pytest.raises(ValueError,match='match'):a.OriginConfiguration.model_validate_json(json.dumps(body))
    (original.parent/'reference.tsv').write_text('gene_id\tA\tB\nunmatched1\t1\t2\nunmatched2\t2\t1\nunmatched3\t3\t1\n')
    workspace=tmp_path/'owned';receipt=a.stage_origin_contract(original.parent,workspace,spec)
    assert not a.origin_task_specs(receipt['manifest_path'],workspace)[0]['ready']
    with pytest.raises(ValueError,match='overlap'):a.run_origin_task(receipt['manifest_path'],workspace/'invalid')
    assert not (workspace/'invalid').exists()


def test_reference_roles_alias_paths_and_explicit_index_scope(tmp_path):
    spec,original=source(tmp_path);body=spec.model_dump(mode='json');body['expression_reference']['input']='genes.tsv'
    with pytest.raises(ValueError,match='alias'):a.stage_origin_contract(original.parent,tmp_path/'owned',a.OriginConfiguration.model_validate_json(json.dumps(body)))
    body=spec.model_dump(mode='json');body['gene_regions']='../outside.tsv'
    with pytest.raises(ValueError,match='relative'):a.stage_origin_contract(original.parent,tmp_path/'owned',a.OriginConfiguration.model_validate_json(json.dumps(body)))
    outside=tmp_path/'outside.tsv';outside.write_bytes((original.parent/'genes.tsv').read_bytes());(original.parent/'link.tsv').symlink_to(outside)
    body=spec.model_dump(mode='json');body['gene_regions']='link.tsv'
    with pytest.raises(ValueError,match='symlink'):a.stage_origin_contract(original.parent,tmp_path/'owned',a.OriginConfiguration.model_validate_json(json.dumps(body)))
    body=spec.model_dump(mode='json');body['samples'][0]['input_index']='fake.bai'
    with pytest.raises(ValueError,match='BAM'):a.OriginConfiguration.model_validate_json(json.dumps(body))


def test_resource_gene_pairs_expected_hash_and_readonly_output_scopes(tmp_path,monkeypatch):
    spec,original=source(tmp_path);body=spec.model_dump(mode='json');body['gene_regions_sha256']='0'*64
    with pytest.raises(ValueError,match='controller'):a.stage_origin_contract(original.parent,tmp_path/'owned',a.OriginConfiguration.model_validate_json(json.dumps(body)))
    body=spec.model_dump(mode='json');body['max_total_bytes']=1
    with pytest.raises(ValueError,match='byte budget'):a.stage_origin_contract(original.parent,tmp_path/'owned',a.OriginConfiguration.model_validate_json(json.dumps(body)))
    receipt=a.stage_origin_contract(original.parent,tmp_path/'owned',spec);manifest=Path(receipt['manifest_path'])
    with pytest.raises(ValueError,match='outside'):a.run_origin_task(manifest,manifest.parent/'bad-output')
    monkeypatch.setattr(shared.shutil,'disk_usage',lambda p:type('Disk',(),{'free':0})())
    with pytest.raises(ValueError,match='free space'):a.stage_origin_contract(original.parent,tmp_path/'another-owned',spec)


def test_changed_parameters_new_task_identity_and_native_manifest_tamper(tmp_path):
    spec,workspace,manifest,_=staged(tmp_path);first=a.origin_task_specs(manifest,workspace)[0]['key']
    values=spec.model_dump(mode='json');values['parameters']['coordinate_convention']='half_open'
    changed=a.OriginConfiguration.model_validate_json(json.dumps(values));receipt=a.stage_origin_contract(tmp_path/'source',workspace,changed)
    assert a.origin_task_specs(receipt['manifest_path'],workspace)[0]['key']!=first
    assert not a.origin_task_specs(manifest,tmp_path/'different-owner')[0]['ready']
    (manifest.parent/'native.input.json').write_bytes((manifest.parent/'native.input.json').read_bytes()+b'\n')
    assert not a.origin_task_specs(manifest,workspace)[0]['ready']


def test_cancel_source_change_budget_cleanup_only_owned_partials(tmp_path,monkeypatch):
    _,workspace,manifest,_=staged(tmp_path);history=workspace/'historical.txt';history.write_text('keep')
    event=Event();event.set()
    with pytest.raises(InterruptedError):a.run_origin_task(manifest,workspace/'cancelled',cancel_event=event)
    path=manifest.parent/json.loads(manifest.read_text())['expression_reference']['input']
    def mutate(progress):
        if progress['stage']=='origin_spectrum':path.write_bytes(path.read_bytes()+b'\n')
    with pytest.raises(ValueError,match='changed|SHA256'):a.run_origin_task(manifest,workspace/'changed',progress_callback=mutate)
    assert history.read_text()=='keep' and not (workspace/'changed').exists() and not list(workspace.glob('.*.adapter-*'))
    second=tmp_path/'second';second.mkdir();_,ws,m,_=staged(second)
    monkeypatch.setattr(shared,'MAX_ARTIFACT_BYTES',100)
    with pytest.raises(ValueError,match='artifact'):a.run_origin_task(m,ws/'large')
    assert not (ws/'large').exists() and not list(ws.glob('.*.adapter-*'))


def test_no_length_inference_from_actual_center_bed_and_33_sample_cap(tmp_path):
    spec,original=source(tmp_path);(original.parent/'fragments0.bed').write_text('chr1\t1000\t1001\n')
    receipt=a.stage_origin_contract(original.parent,tmp_path/'owned',spec)
    assert not a.origin_task_specs(receipt['manifest_path'],tmp_path/'owned')[0]['ready']
    other=tmp_path/'other';other.mkdir()
    with pytest.raises(ValueError):source(other,samples=33)


def test_completeness_missing_reference_artifact_and_foreign_generated_file(tmp_path):
    _,workspace,manifest,_=staged(tmp_path);result=a.run_origin_task(manifest,workspace/'result')
    marker=workspace/'result'/'.complete.json';body=json.loads(marker.read_text());body['artifact_sha256']['../foreign.tsv']='0'*64;marker.write_text(json.dumps(body))
    assert not a.origin_completion_valid(marker,manifest,workspace)
    marker.write_text(json.dumps({**body,'artifact_sha256':{k:v for k,v in body['artifact_sha256'].items() if k not in ('../foreign.tsv','gene_intensities.tsv')}}))
    assert not a.origin_completion_valid(marker,manifest,workspace)


def test_reference_internal_symlink_hardlink_and_owned_manifest_links_fail(tmp_path):
    spec,original=source(tmp_path);values=spec.model_dump(mode='json')
    reference=original.parent/'reference.tsv';link=original.parent/'internal.tsv';link.symlink_to(reference)
    values['expression_reference']['input']=link.name
    with pytest.raises(ValueError,match='symlink'):a.stage_origin_contract(original.parent,tmp_path/'owned',a.OriginConfiguration.model_validate_json(json.dumps(values)))
    link.unlink();os.link(reference,link)
    with pytest.raises(ValueError,match='hardlink'):a.stage_origin_contract(original.parent,tmp_path/'owned',spec)
    link.unlink();workspace=tmp_path/'owned';receipt=a.stage_origin_contract(original.parent,workspace,spec);manifest=Path(receipt['manifest_path'])
    manifest_link=manifest.with_name('linked.method.json');manifest_link.symlink_to(manifest)
    assert not a.origin_task_specs(manifest_link,workspace)[0]['ready']
    with pytest.raises(ValueError,match='symlink'):a.run_origin_task(manifest_link,workspace/'result')


def test_completion_exact_set_symlink_and_original_source_output_gate(tmp_path):
    _,workspace,manifest,_=staged(tmp_path)
    with pytest.raises(ValueError,match='outside'):a.run_origin_task(manifest,tmp_path/'source'/'result')
    a.run_origin_task(manifest,workspace/'result');marker=workspace/'result'/'.complete.json'
    extra=marker.parent/'unlisted.tsv';extra.write_text('unexpected\n')
    assert not a.origin_completion_valid(marker,manifest,workspace)
    extra.unlink();real=marker.parent/'.original-complete.json';marker.rename(real);marker.symlink_to(real)
    assert not a.origin_completion_valid(marker,manifest,workspace)


@pytest.mark.parametrize('phase',['configuration','readiness','execution'])
def test_origin_deadline_covers_all_fragment_and_reference_hashes(tmp_path,monkeypatch,phase):
    spec,original=source(tmp_path);values=spec.model_dump(mode='json');values['max_wall_seconds']=0.5
    spec=a.OriginConfiguration.model_validate_json(json.dumps(values));workspace=tmp_path/'owned'
    if phase!='configuration':manifest=Path(a.stage_origin_contract(original.parent,workspace,spec)['manifest_path'])
    clock=[0.0];fake_time=SimpleNamespace(monotonic=lambda:clock[0]);monkeypatch.setattr(shared,'time',fake_time);monkeypatch.setattr(a,'time',fake_time)
    original_hash=shared._hash
    def slow_hash(path,event=None):
        clock[0]+=1.0;return original_hash(path,event)
    monkeypatch.setattr(shared,'_hash',slow_hash)
    monkeypatch.setattr(core,'run_fragmentation_cell_origin',lambda *args,**kwargs:pytest.fail('expired hash phase reached WPS/FFT'))
    if phase=='configuration':
        with pytest.raises(TimeoutError,match='wall budget'):a.stage_origin_contract(original.parent,workspace,spec)
        assert not list(workspace.rglob('input.method.json'))
    elif phase=='readiness':
        task=a.origin_task_specs(manifest,workspace)[0]
        assert not task['ready'] and 'wall budget' in task['rationale']
    else:
        with pytest.raises(TimeoutError,match='wall budget'):a.run_origin_task(manifest,workspace/'expired')
        assert not (workspace/'expired').exists()


def test_origin_plot_is_required_even_if_completion_is_edited_after_removal(tmp_path):
    _,workspace,manifest,_=staged(tmp_path)
    a.run_origin_task(manifest,workspace/'result');marker=workspace/'result'/'.complete.json'
    body=json.loads(marker.read_text());plot=next((workspace/'result').glob('origin-*.png'))
    plot.unlink();body['artifact_sha256'].pop(plot.name);marker.write_text(json.dumps(body))
    assert not a.origin_completion_valid(marker,manifest,workspace)
