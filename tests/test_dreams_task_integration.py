"""Actual BAM/model lifecycle engineering; synthetic reads are not assay evidence."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
from threading import Event
from types import SimpleNamespace

import pytest

from liquidbiopsy_agent.analysis import dreams_task_adapter as a
from liquidbiopsy_agent.analysis import ddpcr_task_adapter as shared
from liquidbiopsy_agent.analysis import ctdna_read_error_model as core


def _bam(path,role,*,error=True,umi=False,assembly='GRCh38',quality='I',empty=False):
    pysam=pytest.importorskip('pysam');rows=[]
    with pysam.AlignmentFile(str(path),'wb',header={'HD':{'VN':'1.6','SO':'coordinate'},'SQ':[{'SN':'chr1','LN':1000,'AS':assembly}]}) as bam:
        if not empty:
            for i in range(2):
                read=pysam.AlignedSegment();read.query_name=f'{role}_read{i}';read.flag=99;read.reference_id=0;read.reference_start=10
                read.next_reference_id=0;read.next_reference_start=200;read.template_length=200;read.mapping_quality=60;read.cigarstring='9M'
                mismatch=error and i==0;read.query_sequence='AAAATAAAA' if mismatch else 'AAAAAAAAA';read.query_qualities=pysam.qualitystring_to_array(quality*9)
                read.set_tag('MD','4A4' if mismatch else '9')
                if umi:read.set_tag('cd',[3]*9);read.set_tag('ce',[0]*9);read.set_tag('cD',3);read.set_tag('cE',0.0)
                bam.write(read)
                rows.append({'sample_id':role,'qname':read.query_name,'read_group':'','molecule_id':f'{role}_m{i}','patient_id':role+'_patient',
                    'role':role,'is_background':'true' if role!='inference' else 'false','known_variants_excluded':'true'})
    pysam.index(str(path));return rows


def fixture(tmp_path,*,umi=False,**updates):
    pysam=pytest.importorskip('pysam');source=tmp_path/'source';source.mkdir()
    fasta=source/'ref.fa';fasta.write_text('>chr1\n'+'A'*1000+'\n');pysam.faidx(str(fasta))
    (source/'panel.tsv').write_text('chr\tgenomic_pos\n'+''.join(f'chr1\t{p}\n' for p in range(11,20)))
    (source/'excluded.tsv').write_text('chr\tgenomic_pos\n')
    registration=[];samples=[]
    for role in ('train','validation'):
        registration.extend(_bam(source/f'{role}.bam',role,error=role=='train',umi=umi))
        samples.append({'sample_id':role,'role':role,'specimen_type':'plasma','input':f'{role}.bam','input_index':f'{role}.bam.bai'})
    import pandas as pd
    pd.DataFrame(registration).to_csv(source/'registration.csv',index=False)
    body={'mode':'train_background','source_kind':'synthetic_fixture','assay':{'platform':'synthetic_paired_platform','panel':'synthetic_chr1_panel',
        'library_protocol':'synthetic_explicit_library','reference_build':'GRCh38','umi_convention':'fgbio_cd_ce_consensus' if umi else 'no_umi',
        'molecule_preparation':'consensus_overlap_trimmed' if umi else 'unique_fragments_overlap_trimmed','material':'cfDNA'},
        'samples':samples,'reference_fasta':'ref.fa','reference_fai':'ref.fa.fai','panel_positions':'panel.tsv','known_variant_exclusions':'excluded.tsv',
        'molecule_registration':'registration.csv','parameters':{'model_features':['read_index','strand']+(['umi_count'] if umi else []),'hidden':[8,4],
            'epochs':2,'batch_size':8,'seed':3,'max_records':100,'max_rows':100,'max_positions':20},'max_total_rows':100}
    body.update(updates);return source,a.DreamsConfiguration.model_validate_json(json.dumps(body))


def staged(tmp_path,**kwargs):
    source,spec=fixture(tmp_path,**kwargs);workspace=tmp_path/'owned'
    receipt=a.stage_dreams_contract(source,workspace,spec)
    return source,spec,workspace,Path(receipt['manifest_path']),receipt


def inferred(source,spec,model_output,workspace,*,mutations=True):
    import pandas as pd
    rows=_bam(source/'inference.bam','inference',umi=spec.assay.umi_convention=='fgbio_cd_ce_consensus')
    pd.DataFrame(rows).to_csv(source/'registration-inference.csv',index=False)
    for name in ('model.json','weights.npz','model.contract.json'):(source/name).write_bytes((model_output/name).read_bytes())
    (source/'mutations.tsv').write_text('chr\tgenomic_pos\tref\talt\nchr1\t15\tA\tT\n')
    body=spec.model_dump(mode='json');body.update(mode='infer_snv',molecule_registration='registration-inference.csv',model_metadata='model.json',
        model_weights='weights.npz',model_contract='model.contract.json',mutation_catalog='mutations.tsv' if mutations else None,
        samples=[{'sample_id':'inference','role':'inference','specimen_type':'plasma','input':'inference.bam','input_index':'inference.bam.bai'}])
    configuration=a.DreamsConfiguration.model_validate_json(json.dumps(body));receipt=a.stage_dreams_contract(source,workspace,configuration)
    return Path(receipt['manifest_path'])


def test_controller_hashes_all_actual_resources_and_ready_never_fits(tmp_path,monkeypatch):
    from liquidbiopsy_agent.analysis import dreams_network as network
    source,spec=fixture(tmp_path);before={p.name:p.read_bytes() for p in source.iterdir()}
    for module,names in [(network,['train_dreams','fit_schema']), (core,['sample_background_training','fit_evidence','evaluate_background_calibration'])]:
        for name in names:monkeypatch.setattr(module,name,lambda *args,**kwargs:pytest.fail('configuration/readiness attempted a scientific fit'))
    receipt=a.stage_dreams_contract(source,tmp_path/'owned',spec);manifest=Path(receipt['manifest_path']);task=a.dreams_task_specs(manifest,tmp_path/'owned')[0]
    assert receipt['analysis_started'] is False and task['ready'] and task['key'].startswith('method_dreams_')
    body=json.loads(manifest.read_text());assert body['samples'][0]['input_index_sha256']==hashlib.sha256((source/'train.bam.bai').read_bytes()).hexdigest()
    assert body['reference_fai_sha256']==hashlib.sha256((source/'ref.fa.fai').read_bytes()).hexdigest()
    assert {p.name:p.read_bytes() for p in source.iterdir()}==before and not list((tmp_path/'owned').rglob('weights.npz'))


@pytest.mark.parametrize('umi',[False,True])
def test_actual_training_model_calibration_and_registered_snv_inference(tmp_path,umi):
    source,spec,workspace,manifest,_=staged(tmp_path,umi=umi);before={p.name:p.read_bytes() for p in source.iterdir()};progress=[]
    result=a.run_dreams_task(manifest,workspace/'training',progress_callback=progress.append);output=Path(result['output_dir'])
    assert a._required(spec)<={p.name for p in output.iterdir()} and a.dreams_completion_valid(output/'.complete.json',manifest,workspace)
    calibration=json.loads((output/'background_calibration.json').read_text());assert calibration['calibration']['rows']==18
    assert calibration['validation_sampling']=='none' and calibration['calibration']['clinical_threshold'] is None
    contract=json.loads((output/'model.contract.json').read_text());assert contract['model_weights_sha256']==hashlib.sha256((output/'weights.npz').read_bytes()).hexdigest()
    model=json.loads((output/'model.json').read_text());assert model['training_patient_ids']==['train_patient']
    assert set(model['training_molecule_ids'])=={'train_m0','train_m1'} and model['clinical_validation'] is False
    assert progress[-1]['stage']=='dreams_publish' and {p.name:p.read_bytes() for p in source.iterdir()}==before
    with pytest.raises(ValueError,match='history'):a.run_dreams_task(manifest,output)
    infer=inferred(source,spec,output,workspace);assert a.dreams_task_specs(infer,workspace)[0]['ready']
    result=a.run_dreams_task(infer,workspace/'inference');evidence=json.loads((workspace/'inference'/'snv_evidence.json').read_text())
    assert evidence['evidence'][0]['clinical_tumor_fraction'] is None and evidence['evidence'][0]['cancer_probability'] is None
    assert 'tf_est' not in evidence['evidence'][0] and 'source_model_mixture_parameter' in evidence['evidence'][0]
    assert a.dreams_completion_valid(workspace/'inference'/'.complete.json',infer,workspace)


@pytest.mark.parametrize('change',[{'kind':'indel'},{'human_review_confirmed':True},{'research_permission_confirmed':True},{'max_total_rows':'100'}])
def test_strict_contract_indel_or_permission_flags_never_become_ready(tmp_path,change):
    with pytest.raises(ValueError):fixture(tmp_path,**change)


def test_actual_missing_umi_wrong_reference_empty_reads_and_quality_gated(tmp_path):
    source,spec=fixture(tmp_path,umi=True);_bam(source/'train.bam','train',umi=False)
    receipt=a.stage_dreams_contract(source,tmp_path/'owned',spec);assert not a.dreams_task_specs(receipt['manifest_path'],tmp_path/'owned')[0]['ready']
    _bam(source/'train.bam','train',umi=True,empty=True)
    receipt=a.stage_dreams_contract(source,tmp_path/'owned',spec);assert not a.dreams_task_specs(receipt['manifest_path'],tmp_path/'owned')[0]['ready']
    _bam(source/'train.bam','train',umi=True,assembly='GRCh37')
    receipt=a.stage_dreams_contract(source,tmp_path/'owned',spec);task=a.dreams_task_specs(receipt['manifest_path'],tmp_path/'owned')[0]
    assert not task['ready'] and 'assembly' in task['rationale']
    _bam(source/'train.bam','train',umi=True,quality='!')
    receipt=a.stage_dreams_contract(source,tmp_path/'owned',spec);assert not a.dreams_task_specs(receipt['manifest_path'],tmp_path/'owned')[0]['ready']


def test_ambiguous_actual_reference_is_not_ready_with_numeric_features(tmp_path):
    pysam=pytest.importorskip('pysam');source,spec=fixture(tmp_path)
    (source/'ref.fa').write_text('>chr1\n'+'A'*10+'N'+'A'*989+'\n');pysam.faidx(str(source/'ref.fa'))
    for role in ('train','validation'):
        path=source/f'{role}.bam'
        with pysam.AlignmentFile(str(path),'rb') as reader:
            header=reader.header;reads=list(reader)
        with pysam.AlignmentFile(str(path),'wb',header=header) as writer:
            for i,read in enumerate(reads):
                read.query_sequence='AAAATAAAA' if i==0 else 'AAAAATAAA'
                read.query_qualities=pysam.qualitystring_to_array('I'*9)
                read.set_tag('MD','0N3A4' if i==0 else '0N4A3');writer.write(read)
        pysam.index(str(path))
    receipt=a.stage_dreams_contract(source,tmp_path/'owned',spec)
    task=a.dreams_task_specs(receipt['manifest_path'],tmp_path/'owned')[0]
    assert not task['ready'] and 'reference' in task['rationale'].lower()


def test_actual_registration_patient_molecule_and_exclusion_boundaries(tmp_path):
    import pandas as pd
    source,spec=fixture(tmp_path);original=pd.read_csv(source/'registration.csv',dtype=str,keep_default_na=False)
    for field,value in [('patient_id','same_patient'),('molecule_id','same_molecule')]:
        table=original.copy();table[field]=value;table.to_csv(source/'registration.csv',index=False)
        receipt=a.stage_dreams_contract(source,tmp_path/'owned',spec);assert not a.dreams_task_specs(receipt['manifest_path'],tmp_path/'owned')[0]['ready']
    original.to_csv(source/'registration.csv',index=False)
    (source/'excluded.tsv').write_text('chr\tgenomic_pos\nchr1\t15\n')
    receipt=a.stage_dreams_contract(source,tmp_path/'owned',spec);task=a.dreams_task_specs(receipt['manifest_path'],tmp_path/'owned')[0]
    assert not task['ready'] and 'error+matching' in task['rationale']


def test_file_role_alias_internal_symlink_hardlink_and_source_output_gate(tmp_path):
    source,spec=fixture(tmp_path);body=spec.model_dump(mode='json');body['known_variant_exclusions']='panel.tsv'
    with pytest.raises(ValueError,match='alias'):a.stage_dreams_contract(source,tmp_path/'owned',a.DreamsConfiguration.model_validate_json(json.dumps(body)))
    link=source/'internal.tsv';link.symlink_to(source/'panel.tsv');body=spec.model_dump(mode='json');body['panel_positions']=link.name
    with pytest.raises(ValueError,match='symlink'):a.stage_dreams_contract(source,tmp_path/'owned',a.DreamsConfiguration.model_validate_json(json.dumps(body)))
    link.unlink();os.link(source/'panel.tsv',link)
    with pytest.raises(ValueError,match='hardlink'):a.stage_dreams_contract(source,tmp_path/'owned',spec)
    link.unlink();receipt=a.stage_dreams_contract(source,tmp_path/'owned',spec);manifest=Path(receipt['manifest_path'])
    with pytest.raises(ValueError,match='outside'):a.run_dreams_task(manifest,source/'result')


def test_changed_parameters_and_reference_hashes_invalidate_identity(tmp_path):
    source,spec,workspace,manifest,_=staged(tmp_path);first=a.dreams_task_specs(manifest,workspace)[0]['key']
    body=spec.model_dump(mode='json');body['parameters']['seed']=7
    receipt=a.stage_dreams_contract(source,workspace,a.DreamsConfiguration.model_validate_json(json.dumps(body)))
    assert a.dreams_task_specs(receipt['manifest_path'],workspace)[0]['key']!=first
    path=manifest.parent/json.loads(manifest.read_text())['reference_fai'];path.write_bytes(path.read_bytes()+b'changed')
    assert not a.dreams_task_specs(manifest,workspace)[0]['ready']


def test_cancel_mutation_output_budget_and_cache_exact_artifacts(tmp_path,monkeypatch):
    source,spec,workspace,manifest,_=staged(tmp_path);history=workspace/'history.txt';history.write_text('keep')
    event=Event();event.set()
    with pytest.raises(InterruptedError):a.run_dreams_task(manifest,workspace/'cancelled',cancel_event=event)
    path=manifest.parent/json.loads(manifest.read_text())['molecule_registration']
    def mutate(progress):
        if progress['stage']=='dreams_train':path.write_bytes(path.read_bytes()+b'\n')
    with pytest.raises(ValueError,match='changed|SHA256'):a.run_dreams_task(manifest,workspace/'changed',progress_callback=mutate)
    assert history.read_text()=='keep' and not (workspace/'changed').exists() and not list(workspace.glob('.*.adapter-*'))
    other=tmp_path/'other';other.mkdir();_,_,ws,m,_=staged(other)
    result=a.run_dreams_task(m,ws/'valid');output=Path(result['output_dir']);extra=output/'foreign.tsv';extra.write_text('unexpected')
    assert not a.dreams_completion_valid(output/'.complete.json',m,ws)
    extra.unlink();(output/'error_qc.png').unlink();marker=json.loads((output/'.complete.json').read_text());marker['artifact_sha256'].pop('error_qc.png');(output/'.complete.json').write_text(json.dumps(marker))
    assert not a.dreams_completion_valid(output/'.complete.json',m,ws)
    monkeypatch.setattr(shared,'MAX_ARTIFACT_BYTES',100)
    with pytest.raises(ValueError,match='artifact'):a.run_dreams_task(m,ws/'oversized')
    assert not (ws/'oversized').exists()


@pytest.mark.parametrize('phase',['configuration','readiness','execution'])
def test_whole_task_deadline_includes_hashing_before_fit(tmp_path,monkeypatch,phase):
    source,spec=fixture(tmp_path,max_wall_seconds=0.5);workspace=tmp_path/'owned'
    if phase!='configuration':manifest=Path(a.stage_dreams_contract(source,workspace,spec)['manifest_path'])
    clock=[0.0];monkeypatch.setattr(shared,'time',SimpleNamespace(monotonic=lambda:clock[0]));original=shared._hash
    def slow_hash(path,event=None):clock[0]+=1;return original(path,event)
    monkeypatch.setattr(shared,'_hash',slow_hash)
    if phase=='configuration':
        with pytest.raises(TimeoutError):a.stage_dreams_contract(source,workspace,spec)
    elif phase=='readiness':
        task=a.dreams_task_specs(manifest,workspace)[0];assert not task['ready'] and 'wall budget' in task['rationale']
    else:
        with pytest.raises(TimeoutError):a.run_dreams_task(manifest,workspace/'expired')
    assert not (workspace/'expired').exists()


def test_model_resources_must_match_exact_assay_panel_and_training_identity(tmp_path):
    import pandas as pd
    source,spec,workspace,manifest,_=staged(tmp_path);a.run_dreams_task(manifest,workspace/'training')
    infer=inferred(source,spec,workspace/'training',workspace);body=json.loads(infer.read_text())
    # Change the actual registered held-out patient, freeze a new controller
    # snapshot, then inspect. This tests scientific leakage, not SHA tampering.
    registration=pd.read_csv(source/'registration-inference.csv',dtype=str,keep_default_na=False);registration['patient_id']='train_patient';registration.to_csv(source/'registration-inference.csv',index=False)
    configbody=spec.model_dump(mode='json');configbody.update(mode='infer_snv',molecule_registration='registration-inference.csv',model_metadata='model.json',model_weights='weights.npz',model_contract='model.contract.json',
        samples=[{'sample_id':'inference','role':'inference','specimen_type':'plasma','input':'inference.bam'}])
    config=a.DreamsConfiguration.model_validate_json(json.dumps(configbody));receipt=a.stage_dreams_contract(source,workspace,config)
    task=a.dreams_task_specs(receipt['manifest_path'],workspace)[0];assert not task['ready'] and 'shares training' in task['rationale']
    registration['patient_id']='infer_patient';registration.to_csv(source/'registration-inference.csv',index=False)
    configbody['assay']['platform']='different_platform';receipt=a.stage_dreams_contract(source,workspace,a.DreamsConfiguration.model_validate_json(json.dumps(configbody)))
    assert not a.dreams_task_specs(receipt['manifest_path'],workspace)[0]['ready']
    configbody['assay']=spec.assay.model_dump(mode='json');(source/'panel.tsv').write_text('chr\tgenomic_pos\nchr1\t15\n')
    receipt=a.stage_dreams_contract(source,workspace,a.DreamsConfiguration.model_validate_json(json.dumps(configbody)));task=a.dreams_task_specs(receipt['manifest_path'],workspace)[0]
    assert not task['ready'] and 'file hashes' in task['rationale']


def test_full_numeric_context_categorical_umi_feature_path(tmp_path):
    source,spec=fixture(tmp_path,umi=True);body=spec.model_dump(mode='json');body['parameters']['model_features']=list(core.PAPER_FEATURES)
    spec=a.DreamsConfiguration.model_validate_json(json.dumps(body));workspace=tmp_path/'owned';receipt=a.stage_dreams_contract(source,workspace,spec)
    assert a.dreams_task_specs(receipt['manifest_path'],workspace)[0]['ready']
    a.run_dreams_task(receipt['manifest_path'],workspace/'training');model=json.loads((workspace/'training'/'model.json').read_text())
    assert model['schema']['embedding_dim']==3 and 'umi_count' in model['schema']['numeric']
    assert [name for name,_ in model['schema']['categorical']]==['first_in_pair','strand']


def test_no_coverage_catalog_site_is_unscored_not_negative(tmp_path):
    source,spec=fixture(tmp_path);(source/'panel.tsv').write_text((source/'panel.tsv').read_text()+'chr1\t100\n')
    workspace=tmp_path/'owned';receipt=a.stage_dreams_contract(source,workspace,spec);a.run_dreams_task(receipt['manifest_path'],workspace/'training')
    inferred(source,spec,workspace/'training',workspace)
    (source/'mutations.tsv').write_text('chr\tgenomic_pos\tref\talt\nchr1\t100\tA\tT\n')
    # Re-stage the exact configured role paths with actual changed catalog hash.
    body=spec.model_dump(mode='json');body.update(mode='infer_snv',molecule_registration='registration-inference.csv',model_metadata='model.json',
        model_weights='weights.npz',model_contract='model.contract.json',mutation_catalog='mutations.tsv',
        samples=[{'sample_id':'inference','role':'inference','specimen_type':'plasma','input':'inference.bam'}])
    receipt=a.stage_dreams_contract(source,workspace,a.DreamsConfiguration.model_validate_json(json.dumps(body)))
    assert a.dreams_task_specs(receipt['manifest_path'],workspace)[0]['ready']
    a.run_dreams_task(receipt['manifest_path'],workspace/'uncovered');fit=json.loads((workspace/'uncovered'/'snv_evidence.json').read_text())['evidence'][0]
    assert fit['status']=='unscored_no_coverage' and fit['source_model_mixture_parameter'] is None and fit['source_asymptotic_pvalue'] is None


def test_actual_model_weights_contract_and_catalog_alias_are_not_trusted(tmp_path):
    source,spec,workspace,manifest,_=staged(tmp_path);a.run_dreams_task(manifest,workspace/'training')
    inferred(source,spec,workspace/'training',workspace)
    body=spec.model_dump(mode='json');body.update(mode='infer_snv',molecule_registration='registration-inference.csv',model_metadata='model.json',
        model_weights='weights.npz',model_contract='model.contract.json',mutation_catalog='mutations.tsv',evidence_mode='catalog',
        samples=[{'sample_id':'inference','role':'inference','specimen_type':'plasma','input':'inference.bam'}])
    (source/'mutations.tsv').write_text('chr\tgenomic_pos\tref\talt\nchr1\t15\tA\tT\nchr1\t16\tA\tT\n')
    receipt=a.stage_dreams_contract(source,workspace,a.DreamsConfiguration.model_validate_json(json.dumps(body)));task=a.dreams_task_specs(receipt['manifest_path'],workspace)[0]
    assert not task['ready'] and 'share molecules' in task['rationale']
    (source/'mutations.tsv').write_text('chr\tgenomic_pos\tref\talt\nchr1\t15\tA\tT\n')
    contract=json.loads((source/'model.contract.json').read_text());contract['model_weights_sha256']='0'*64;(source/'model.contract.json').write_text(json.dumps(contract))
    receipt=a.stage_dreams_contract(source,workspace,a.DreamsConfiguration.model_validate_json(json.dumps(body)));assert not a.dreams_task_specs(receipt['manifest_path'],workspace)[0]['ready']


def test_counterfactual_reference_oov_is_blocked_in_readiness(tmp_path):
    source,spec=fixture(tmp_path);body=spec.model_dump(mode='json');body['parameters']['model_features']=['ref']
    spec=a.DreamsConfiguration.model_validate_json(json.dumps(body));workspace=tmp_path/'owned';receipt=a.stage_dreams_contract(source,workspace,spec)
    a.run_dreams_task(receipt['manifest_path'],workspace/'training');infer=inferred(source,spec,workspace/'training',workspace)
    task=a.dreams_task_specs(infer,workspace)[0]
    assert not task['ready'] and 'Unknown categorical token' in task['rationale']


def test_independent_background_tasks_without_snv_catalog_have_no_fake_evidence(tmp_path):
    source,spec,workspace,manifest,_=staged(tmp_path);a.run_dreams_task(manifest,workspace/'training')
    infer=inferred(source,spec,workspace/'training',workspace,mutations=False)
    assert a.dreams_task_specs(infer,workspace)[0]['ready']
    a.run_dreams_task(infer,workspace/'errors-only');evidence=json.loads((workspace/'errors-only'/'snv_evidence.json').read_text())
    assert evidence['status']=='not_requested' and evidence['evidence']==[] and evidence['indel_available'] is False


def test_declared_inference_schema_and_model_metadata_budget_are_real_gates(tmp_path,monkeypatch):
    source,spec,workspace,manifest,_=staged(tmp_path);a.run_dreams_task(manifest,workspace/'training')
    infer=inferred(source,spec,workspace/'training',workspace);body=spec.model_dump(mode='json')
    body.update(mode='infer_snv',molecule_registration='registration-inference.csv',model_metadata='model.json',model_weights='weights.npz',model_contract='model.contract.json',
        samples=[{'sample_id':'inference','role':'inference','specimen_type':'plasma','input':'inference.bam'}])
    body['parameters']['model_features']=['ref']
    receipt=a.stage_dreams_contract(source,workspace,a.DreamsConfiguration.model_validate_json(json.dumps(body)));task=a.dreams_task_specs(receipt['manifest_path'],workspace)[0]
    assert not task['ready'] and 'contradicts' in task['rationale']
    monkeypatch.setattr(a,'MAX_MODEL_METADATA_BYTES',100)
    task=a.dreams_task_specs(manifest,workspace)[0]
    assert not task['ready'] and 'snapshot budget' in task['rationale']


def test_actual_mi_family_tags_cannot_be_split_into_invented_molecules(tmp_path):
    pysam=pytest.importorskip('pysam');source,spec=fixture(tmp_path,umi=True)
    rewritten=source/'rewritten.bam'
    with pysam.AlignmentFile(str(source/'train.bam'),'rb') as original,pysam.AlignmentFile(str(rewritten),'wb',header=original.header) as output:
        for read in original.fetch(until_eof=True):read.set_tag('MI','same-actual-family');output.write(read)
    (source/'train.bam').write_bytes(rewritten.read_bytes());pysam.index(str(source/'train.bam'))
    receipt=a.stage_dreams_contract(source,tmp_path/'owned',spec);task=a.dreams_task_specs(receipt['manifest_path'],tmp_path/'owned')[0]
    assert not task['ready'] and 'MI family' in task['rationale']


def test_missing_torch_never_becomes_ready_or_installs_a_runtime(tmp_path,monkeypatch):
    _,_,workspace,manifest,_=staged(tmp_path);original=a.find_spec
    monkeypatch.setattr(a,'find_spec',lambda name:None if name=='torch' else original(name))
    task=a.dreams_task_specs(manifest,workspace)[0]
    assert not task['ready'] and 'Missing actual local dependencies: torch' in task['rationale']
    with pytest.raises(ValueError,match='dependencies'):a.run_dreams_task(manifest,workspace/'missing-runtime')
    assert not (workspace/'missing-runtime').exists() and not list(workspace.rglob('weights.npz'))


def test_schema_import_does_not_load_optional_model_or_mass_spec_runtimes():
    script='''import builtins,sys
original=builtins.__import__
blocked={"torch","lightning","h5py","asari","mofapy2","lmfit"}
def no_optional(name,*args,**kwargs):
    if name.split(".")[0] in blocked:raise ModuleNotFoundError("optional runtime intentionally absent")
    return original(name,*args,**kwargs)
builtins.__import__=no_optional
from liquidbiopsy_agent.analysis.dreams_task_adapter import DreamsConfiguration
assert DreamsConfiguration.model_json_schema()["title"]=="DreamsConfiguration"
assert not blocked.intersection(sys.modules)
print("Dependency-light schema import passed.")
'''
    result=subprocess.run([sys.executable,'-B','-c',script],capture_output=True,text=True,check=False)
    assert result.returncode==0,result.stderr
    assert 'Dependency-light schema import passed.' in result.stdout


def test_synthetic_model_relabel_and_clinical_contract_are_blocked(tmp_path):
    source,spec,workspace,manifest,_=staged(tmp_path);a.run_dreams_task(manifest,workspace/'training')
    inferred(source,spec,workspace/'training',workspace);body=spec.model_dump(mode='json')
    body.update(mode='infer_snv',source_kind='observed_assay',molecule_registration='registration-inference.csv',model_metadata='model.json',
        model_weights='weights.npz',model_contract='model.contract.json',samples=[{'sample_id':'inference','role':'inference','specimen_type':'plasma','input':'inference.bam'}])
    receipt=a.stage_dreams_contract(source,workspace,a.DreamsConfiguration.model_validate_json(json.dumps(body)));task=a.dreams_task_specs(receipt['manifest_path'],workspace)[0]
    assert not task['ready'] and 'engineering model' in task['rationale']
    body['source_kind']='synthetic_fixture';contract=json.loads((source/'model.contract.json').read_text());contract['clinical_validation']=True;(source/'model.contract.json').write_text(json.dumps(contract))
    receipt=a.stage_dreams_contract(source,workspace,a.DreamsConfiguration.model_validate_json(json.dumps(body)));task=a.dreams_task_specs(receipt['manifest_path'],workspace)[0]
    assert not task['ready'] and 'clinical_validation' in task['rationale'] and 'input_value' not in task['rationale']


def test_shared_completion_sidecar_is_exactly_bound_not_allowed_by_filename(tmp_path):
    _,_,workspace,manifest,_=staged(tmp_path);a.run_dreams_task(manifest,workspace/'training');output=workspace/'training'
    completion=json.loads((output/'.complete.json').read_text())
    receipt={'task_key':a.TASK_PREFIX+completion['task_identity'],'input_contract':{'path':manifest.relative_to(workspace).as_posix(),'sha256':completion['manifest_sha256']},
        'files':[{'name':name,'bytes':(output/name).stat().st_size,'sha256':digest} for name,digest in completion['artifact_sha256'].items()]}
    sidecar=output/'method_completion.json';sidecar.write_text(json.dumps(receipt))
    assert a.dreams_completion_valid(output/'.complete.json',manifest,workspace)
    receipt['task_key']='method_unrelated_'+completion['task_identity'];sidecar.write_text(json.dumps(receipt))
    assert not a.dreams_completion_valid(output/'.complete.json',manifest,workspace)
    receipt['task_key']=a.TASK_PREFIX+completion['task_identity'];receipt['input_contract']['sha256']='0'*64;sidecar.write_text(json.dumps(receipt))
    assert not a.dreams_completion_valid(output/'.complete.json',manifest,workspace)
