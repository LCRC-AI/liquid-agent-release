from __future__ import annotations
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import pickle
import pickletools
import struct
import threading
import time
import zipfile

import numpy as np
import pytest
torch=pytest.importorskip("torch")
from liquidbiopsy_agent.analysis.cfrna_genellm import (
    EncoderConfig, GeneLLMAssay, GeneLLMEncoder, GeneLLMRead, GeneLLMVocabulary,
    RELEASED_HASHES, assign_centroids, create_token_batch, encoder_shapes, guard,
    infer_sample, load_released_resources, load_vocabulary, normalize_occupancy,
)
from liquidbiopsy_agent.analysis.genellm_serialization import inert_pickle, load_tensor_archive, read_example_prefix


def micro_state(config):
    rng=np.random.default_rng(41)
    result={}
    for key,shape in encoder_shapes(config).items():
        value=np.ones(shape,dtype=np.float32) if key.endswith('.g') else rng.normal(0,.03,shape).astype(np.float32)
        result[key]=torch.from_numpy(value)
    return result


def vocabulary():
    # Primitive tokenizer test fixture, not a substitute released model vocabulary.
    return GeneLLMVocabulary({'<PAD>':0,'<UNK>':1,'<SOS>':2,'<EOS>':3,'AAAAAAA':4,'CCCCCCC':5},(), 'synthetic')


def assay():
    return GeneLLMAssay('plasma_cfRNA','human','declared_fixture_platform','declared_fixture_library','GENCODE43','fastp0.23.3+STAR2.7.10b','stored_read_orientation')


@pytest.mark.parametrize('payload',[
    b'\x80\x02cposix\nsystem\n.', b'\x80\x02cos\nsystem\n.',
    b'\x80\x02csubprocess\nPopen\n.', b'\x80\x02c__builtin__\neval\n.',
    b'\x80\x02cunknown\nconstructor\n.', b'\x80\x05\x93.',
])
def test_inert_loader_rejects_executable_globals_and_stack_global(payload):
    with pytest.raises(ValueError):inert_pickle(payload,tensors=True)


def test_inert_vocab_primitives_duplicate_trailing_and_budget():
    value={'word2index':{'AAAAAAA':4},'index2word':['AAAAAAA']}
    assert inert_pickle(pickle.dumps(value,protocol=5))==value
    with pytest.raises(ValueError,match='Trailing'):
        inert_pickle(pickle.dumps(value,protocol=5)+b'garbage')
    with pytest.raises(ValueError,match='megabyte'):inert_pickle(b'x'*2_000_001)
    # A duplicate key is not silently overwritten.
    with pytest.raises(ValueError,match='Duplicate'):
        inert_pickle(b'\x80\x02}q\x00(X\x01\x00\x00\x00aq\x01K\x01h\x01K\x02u.')


def test_raw_zip_tensor_values_shared_offsets_and_no_torch_load(tmp_path,monkeypatch):
    base=torch.arange(20,dtype=torch.float32)
    path=tmp_path/'arrays.pt';torch.save({'first':base[:3],'second':base[4:10].reshape(2,3),'bfloat':torch.tensor([1.5],dtype=torch.bfloat16)},path)
    monkeypatch.setattr(torch,'load',lambda *a,**kw: (_ for _ in ()).throw(AssertionError('unsafe torch.load')))
    loaded=load_tensor_archive(path,expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    assert torch.equal(loaded['second'],base[4:10].reshape(2,3)) and loaded['bfloat'].dtype==torch.bfloat16
    with pytest.raises(ValueError,match='SHA256'):load_tensor_archive(path,expected_sha256='0'*64)
    link=tmp_path/'link.pt';link.symlink_to(path)
    with pytest.raises(ValueError,match='nonsymlink'):load_tensor_archive(link,expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def test_raw_tensor_stride_and_nonfinite_rejected(tmp_path):
    for value,expected in ((torch.ones(3,4).T,'stride'),(torch.tensor([float('nan')]),'Nonfinite')):
        path=tmp_path/'invalid.pt';torch.save({'array':value},path)
        with pytest.raises(ValueError,match=expected):load_tensor_archive(path,expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def test_archive_unknown_duplicate_missing_storage_rejected(tmp_path):
    raw=io.BytesIO();torch.save({'array':torch.ones(2)},raw)
    for condition in ('extra','duplicate','missing'):
        path=tmp_path/f'{condition}.pt'
        with zipfile.ZipFile(io.BytesIO(raw.getvalue())) as src, zipfile.ZipFile(path,'w') as dst:
            for info in src.infolist():
                if condition=='missing' and '/data/' in info.filename:continue
                dst.writestr(info.filename,src.read(info))
            if condition=='extra':dst.writestr('../private','untrusted')
            if condition=='duplicate':
                with pytest.warns(UserWarning,match='Duplicate'):
                    dst.writestr(src.infolist()[0].filename,src.read(src.infolist()[0]))
        with pytest.raises(ValueError):load_tensor_archive(path,expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())


@pytest.mark.parametrize('field',['storage_count','tensor_offset'])
def test_forged_storage_count_and_offset_reject_before_allocation(tmp_path,field):
    raw=io.BytesIO();torch.save({'v':torch.ones(2)},raw)
    path=tmp_path/'forged.pt'
    with zipfile.ZipFile(io.BytesIO(raw.getvalue())) as src, zipfile.ZipFile(path,'w') as dst:
        for info in src.infolist():
            value=src.read(info)
            if info.filename.endswith('/data.pkl'):
                operations=list(pickletools.genops(value));persistent=next(i for i,(op,_,_) in enumerate(operations) if op.name=='BINPERSID')
                index=next(i for i,(op,arg,_) in enumerate(operations) if op.name=='BININT1' and arg==2) if field=='storage_count' else next(i for i in range(persistent+1,len(operations)) if operations[i][0].name=='BININT1')
                offset=operations[index][2];value=value[:offset]+b'J'+struct.pack('<i',2_000_000_000 if field=='storage_count' else 3)+value[offset+2:]
            dst.writestr(info.filename,value)
    with pytest.raises(ValueError,match='persistent storage|storage bounds'):
        load_tensor_archive(path,expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def test_tokenization_overlap_sos_padding_truncation_unknown_and_orientation():
    vocab=vocabulary()
    assert vocab.tokenize('AAAAAAAA')==[4,4]
    tokens,receipt=create_token_batch([[4],[5,5,5]],vocab)
    assert tokens.tolist()==[[2,4,0,0],[2,5,5,5]] and receipt['input_includes_eos'] is False
    _,receipt=create_token_batch([[4]*1005],vocab);assert receipt['truncated_reads']==1 and receipt['batch_padded_length']==1001
    for read in ('aaaaaaa','AAAAAAN','ACGTACG'):
        with pytest.raises(ValueError):vocab.tokenize(read)
    with pytest.raises(ValueError):create_token_batch([[]],vocab)


def test_population_norm_gelu_attention_full_micro_forward_against_numpy():
    c=EncoderConfig(vocab_size=12,context_length=20,width=8,heads=2,layers=2)
    state=micro_state(c);model=GeneLLMEncoder(state,config=c,precision='float32')
    tokens=torch.tensor([[2,4,5,0],[2,6,7,8]])
    trace=model.forward(tokens,return_trace=True);s={k:v.numpy() for k,v in state.items()};x=s['wte'][tokens.numpy()]+s['wpe'][np.arange(4)]
    np.testing.assert_array_equal(trace['embedding'],x)
    def norm(x,p):return (x-x.mean(-1,keepdims=True))/np.sqrt(((x-x.mean(-1,keepdims=True))**2).mean(-1,keepdims=True)+1e-5)*s[p+'.g']+s[p+'.b']
    def conv(x,p):return x@s[p+'.w'][0]+s[p+'.b']
    for i in range(c.layers):
        p=f'blocks.{i}.';q,k,v=[a.reshape(2,4,2,4).transpose(0,2,1,3) for a in np.split(conv(norm(x,p+'ln_1'),p+'attn.conv1d_c_attn'),3,-1)]
        weights=q@k.transpose(0,1,3,2)/np.sqrt(4);mask=np.tril(np.ones((4,4),dtype=np.float32));weights=weights*mask-1e10*(1-mask)
        exp=np.exp(weights-weights.max(-1,keepdims=True));attention=exp/exp.sum(-1,keepdims=True)
        attended=(attention@v).transpose(0,2,1,3).reshape(2,4,8);x=x+conv(attended,p+'attn.conv1d_c_proj')
        h=conv(norm(x,p+'ln_2'),p+'mlp.c_fc');h=.5*h*(1+np.tanh(np.sqrt(2/np.pi)*(h+.044715*h**3)));x=x+conv(h,p+'mlp.c_proj')
        np.testing.assert_allclose(trace[f'block_{i}'],x,atol=2e-7,rtol=2e-6)
    np.testing.assert_allclose(trace['pooled'],norm(x,'ln')[:,-1,:],atol=7e-7,rtol=2e-6)


def test_last_padded_slot_batch_dependence_is_retained_and_causal():
    c=EncoderConfig(vocab_size=12,context_length=20,width=8,heads=2,layers=2)
    model=GeneLLMEncoder(micro_state(c),config=c,precision='float32')
    short=model.forward(torch.tensor([[2,4]]));padded=model.forward(torch.tensor([[2,4,0,0],[2,5,5,5]]))[0]
    assert not torch.allclose(short[0],padded,atol=1e-5)
    first=model.forward(torch.tensor([[2,4,5]]),return_trace=True)['normalized']
    changed=model.forward(torch.tensor([[2,4,8]]),return_trace=True)['normalized']
    assert torch.equal(first[:,:2],changed[:,:2]) # no attention to future


def test_network_resource_shape_budget_cancel_and_timeout():
    c=EncoderConfig(vocab_size=12,context_length=20,width=8,heads=2,layers=2);state=micro_state(c)
    with pytest.raises(ValueError,match='names'):GeneLLMEncoder({**state,'unexpected':torch.zeros(1)},config=c)
    model=GeneLLMEncoder(state,config=c,precision='float32');event=threading.Event();event.set()
    with pytest.raises(InterruptedError):model.forward(torch.tensor([[2,4]]),cancel_event=event)
    with pytest.raises(TimeoutError):model.forward(torch.tensor([[2,4]]),deadline=time.monotonic()-1)
    with pytest.raises(ValueError):model.forward(torch.tensor([[12]]))
    with pytest.raises(ValueError):EncoderConfig(width=8,heads=3)
    with pytest.raises(PermissionError):load_released_resources('/unused')


def test_hard_nearest_centroid_first_tie_and_source_minmax():
    x=torch.tensor([[1.,0.],[0.,1.],[.5,.5]])
    centers=torch.tensor([[1.,0.],[0.,1.]])
    assert assign_centroids(x,centers).tolist()==[0,1,0]
    np.testing.assert_array_equal(normalize_occupancy(torch.tensor([1,3,5])),[0,.5,1])
    with pytest.raises(ValueError,match='Constant'):normalize_occupancy(torch.tensor([0,0]))


@pytest.fixture(scope='module')
def n14():
    root=os.environ.get('LIQUID_GENELLM_N14_ROOT')
    if not root:pytest.skip('Explicit separately acquired N14 local-research root is not configured.')
    return Path(root)


@pytest.fixture(scope='module')
def actual_resources(n14):
    return load_released_resources(n14,research_permission_confirmed=True,timeout_seconds=300)


def test_actual_released_weights_full_encoder_and_all_ten_heads_match_author_cpu_methods(actual_resources,n14):
    oracle_root = os.environ.get('LIQUID_GENELLM_AUTHOR_REFERENCE')
    if not oracle_root:
        pytest.skip('The separately acquired hash-pinned author comparison source is required.')
    reference_root = Path(oracle_root)
    path = reference_root/'d8-author-cpu-reference.py'
    spec=importlib.util.spec_from_file_location('d8_author_cpu_reference',path);reference=importlib.util.module_from_spec(spec);spec.loader.exec_module(reference)
    resource=actual_resources
    assert resource.receipt['encoder_parameter_tensors']==148 and resource.receipt['classifier_parameter_tensors_checked']==820
    assert resource.receipt['classifier_parameter_tensors_used']==460 and resource.receipt['classifier_unused_transformer_tensors']==360
    reads,_=read_example_prefix(n14/'P0230523001003_1_1.pickle.gz',expected_sha256='bed94f5bb2efa5c06edb323cdc6e7f108e174f439b85baaa791f092df818c27a',max_reads=2)
    complement=str.maketrans('ACGT','TGCA')
    assert all(resource.vocabulary.word2index[w]==resource.vocabulary.word2index[w.translate(complement)[::-1]] for w in resource.vocabulary.word2index if len(w)==7)
    tokens,_=create_token_batch([resource.vocabulary.tokenize(read) for read in reads],resource.vocabulary)
    torch_state=torch.random.get_rng_state().clone();before_threads=torch.get_num_threads();torch.set_num_threads(1)
    try:
        model,hp=reference.reference_encoder(resource.encoder.state,reference_root/'source-audit/d8-src__genegpt.py','9c691d5f5821668c2d43ec103f25a481284b94d8176f5726b48927d3b9cdf88f')
        trace=resource.encoder.forward(tokens,return_trace=True);stages={};handles=[]
        for i,block in enumerate(model.blocks):
            handles.append(block.register_forward_hook(lambda m,x,o,i=i:stages.__setitem__(f'block_{i}',o[0].clone())))
        with torch.no_grad():expected=model.model2(hp,tokens,gpuid=torch.device('cpu'))
        for handle in handles:handle.remove()
        for key,value in stages.items():torch.testing.assert_close(trace[key],value,atol=0,rtol=0)
        torch.testing.assert_close(trace['pooled'],expected,atol=0,rtol=0)
        counts=torch.bincount(assign_centroids(expected,resource.centroids),minlength=1994);normalized=normalize_occupancy(counts)
        actual=resource.classifier.forward(normalized,return_trace=True)
        reference_logits=[]
        for estimator in range(10):
            model=reference.reference_classifier(resource.classifier.active,reference_root/'source-audit/d8-src__last_layer_resnet_kmeans.py','0e4610c3df26121618b3de84ef924d86e83bec872139180ceeafe5ad66672f05',estimator)
            with torch.no_grad():_,(logit,_)=model.build(normalized)
            torch.testing.assert_close(actual['estimator_logits'][estimator],logit,atol=0,rtol=0);reference_logits.append(logit)
            with pytest.raises(IndexError):torch.nn.functional.softmax(model(normalized)[0],dim=1) # released wrapper dimension defect
        torch.testing.assert_close(actual['mean_scores'],torch.stack(reference_logits).softmax(-1).mean(0),atol=0,rtol=0)
        numerical_path=os.environ.get('LIQUID_GENELLM_NUMERICAL_RECEIPT')
        if numerical_path:
            import resource as process_resource
            receipt={"source_record":"18822017","source_doi":"10.1038/s41467-026-74411-3","validation_level":"V1",
                     "reference_scope":"Hash-pinned original model2/Block/Norm/Attn/MLP and original ResNet.build CPU method execution; constructors/top-level/scripts/CUDA/serialized code not executed.",
                     "encoder_precision":"bfloat16","reads":len(reads),"input_shape":list(tokens.shape),
                     "encoder_stage_max_abs_errors":{key:float((trace[key].float()-value.float()).abs().max()) for key,value in stages.items()},
                     "encoder_pool_max_abs_error":float((trace['pooled'].float()-expected.float()).abs().max()),
                     "all_ten_estimator_max_abs_errors":[float((actual['estimator_logits'][i]-v).abs().max()) for i,v in enumerate(reference_logits)],
                     "ensemble_score_max_abs_error":float((actual['mean_scores']-torch.stack(reference_logits).softmax(-1).mean(0)).abs().max()),
                     "all_resource_hashes_verified":resource.receipt['hashes'],"encoder_tensors_used":148,"classifier_tensors_checked":820,
                     "classifier_tensors_used":460,"classifier_serialized_unused_transformer_tensors":360,
                     "centroids_source_rows":2000,"active_rows":1994,"public_example_entire_decoded":False,
                     "source_ensemble_dimension_failure_reproduced":True,"clinical_calibration":False,"original_cuda_cdist_reference":False,
                     "rss_peak_native_units":process_resource.getrusage(process_resource.RUSAGE_SELF).ru_maxrss,
                     "rss_unit":"bytes_on_macos_kibibytes_on_linux","torch":torch.__version__}
            Path(numerical_path).write_text(json.dumps(receipt,indent=2)+'\n')
    finally:torch.set_num_threads(before_threads)
    assert torch.equal(torch_state,torch.random.get_rng_state())


def test_actual_example_filtering_cpu_reproducibility_score_gate_and_assay_boundary(actual_resources,n14):
    values,prefix=read_example_prefix(n14/'P0230523001003_1_1.pickle.gz',expected_sha256='bed94f5bb2efa5c06edb323cdc6e7f108e174f439b85baaa791f092df818c27a',max_reads=4)
    assert prefix['entire_sample_decoded'] is False and prefix['expanded_bytes_read']<=2_000_001
    reads=[GeneLLMRead(f'public_fixture_read_{i}',value,True,True) for i,value in enumerate(values)]
    reads+=[GeneLLMRead('short','A',True,True),GeneLLMRead('ambiguous','AAAAAAN',True,True),GeneLLMRead('unmapped','AAAAAAA',False,True),GeneLLMRead('noqc','AAAAAAA',True,False)]
    result=infer_sample(reads,actual_resources,assay=assay(),max_reads=4,batch_size=2)
    assert result.representation.sum()==4 and result.source_model_scores is None
    assert result.read_statistics['short']==1 and result.read_statistics['ambiguous']==1 and result.read_statistics['unmapped']==1 and result.read_statistics['quality_not_preprocessed']==1
    again=infer_sample(reads,actual_resources,assay=assay(),max_reads=4,batch_size=2,research_scores=True)
    np.testing.assert_array_equal(result.representation,again.representation)
    assert sum(again.source_model_scores.values())==pytest.approx(1,abs=1e-6) and again.receipt['scores_are_disease_probabilities'] is False
    single_batches=infer_sample(reads,actual_resources,assay=assay(),max_reads=4,batch_size=1)
    np.testing.assert_array_equal(result.representation,single_batches.representation) # these actual reads have equal lengths
    hashed=infer_sample(reads,actual_resources,assay=assay(),max_reads=3,batch_size=2,selection='stable_id_hash',seed=42)
    reordered=infer_sample(list(reversed(reads)),actual_resources,assay=assay(),max_reads=3,batch_size=2,selection='stable_id_hash',seed=42)
    np.testing.assert_array_equal(hashed.representation,reordered.representation)
    assert infer_sample([],actual_resources,assay=assay()).status=='unscored_no_eligible_reads'
    with pytest.raises(ValueError):GeneLLMAssay('count_matrix','human','platform','library','build','preprocessing','stored_read_orientation')
    with pytest.raises(ValueError):GeneLLMAssay('plasma_cfRNA','mouse','platform','library','build','preprocessing','stored_read_orientation')
    with pytest.raises(ValueError,match='IDs'):infer_sample(reads+reads,actual_resources,assay=assay())
    event=threading.Event();event.set()
    with pytest.raises(InterruptedError):infer_sample(reads,actual_resources,assay=assay(),cancel_event=event)
