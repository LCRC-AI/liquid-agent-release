from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import threading

import numpy as np
import pandas as pd
import pytest

torch=pytest.importorskip("torch")
from liquidbiopsy_agent.analysis.ctdna_read_error_model import AssayContract, PAPER_FEATURES
from liquidbiopsy_agent.analysis.dreams_network import (
    CONTEXT_VOCABULARY, DreamsModel, DreamsNet, DreamsSchema, KerasAdam, KerasNumericBatchNorm,
    dreams_loss, encode_features, fit_schema, labels_for_observations, load_dreams_model, read_dreams_h5, save_dreams_model, train_dreams,
)


@pytest.fixture
def n09():
    folder=os.environ.get("LIQUID_DREAMS_N09_ROOT")
    if not folder:pytest.skip("Explicit external N09 research fixture root is not configured.")
    return Path(folder)


def frame(role="train",kind="snv"):
    return pd.DataFrame({"read_index":[1.,5.,2.,8.],"fragment_size":[100.,120.,140.,160.],"local_GC":[.2,.4,.6,.8],
                         "strand":["fwd","rev","fwd","rev"],"ref":["A","T","C","G"],"trinucleotide_ctx":["AAA","ATA","CCC","GGG"],
                         "first_in_pair":[0,1,0,1],"umi_count":[3.,4.,5.,6.],"seq_length":[20.,20.,20.,20.],"n_other_errors":[0.,1.,2.,0.],
                         "obs":["A","A","C","G"] if kind=="snv" else ["A","D","I","T"],
                         "patient_id":[role+str(i) for i in range(4)],"molecule_id":[role+"m"+str(i) for i in range(4)],
                         "role":role,"is_background":True,"known_variants_excluded":True})


def assay():
    return AssayContract("fixture_platform","fixture_panel","fixture_library","fixture_build","fgbio_cd_ce_consensus","consensus_overlap_trimmed")


def test_source_context_vocabulary_first_base_varies_fastest_and_label_order():
    assert CONTEXT_VOCABULARY[:8]==("AAA","TAA","CAA","GAA","ATA","TTA","CTA","GTA")
    assert len(set(CONTEXT_VOCABULARY))==64
    assert labels_for_observations(["A","T","C","G"],"snv").tolist()==[0,1,2,3]
    assert labels_for_observations(["A","C","G","T","D","I"],"indel").tolist()==[0,0,0,0,1,2]


def test_feature_order_and_training_only_vocabulary():
    data=frame()
    schema=fit_schema(data,("strand","fragment_size","ref","read_index","trinucleotide_ctx"),hidden=(8,4,2))
    assert schema.numeric==("fragment_size","read_index")
    assert schema.categorical==(("ref",("A","C","G","T")),("strand",("fwd","rev")))
    numeric,context,categorical=encode_features(data,schema)
    np.testing.assert_array_equal(numeric[0].numpy(),[100,1])
    np.testing.assert_array_equal(categorical[0].numpy(),[1,0,0,0,1,0])
    assert context[0]==0
    changed=data.copy();changed.loc[0,"strand"]="unknown"
    with pytest.raises(ValueError,match="Unknown"):
        encode_features(changed,schema)
    changed=data.copy();changed.loc[0,"trinucleotide_ctx"]="NAA"
    with pytest.raises(ValueError,match="Trinucleotide"):
        encode_features(changed,schema)


def test_keras_batch_norm_population_statistics_and_frozen_eval():
    bn=KerasNumericBatchNorm(2).double()
    values=torch.tensor([[1.,2.],[3.,6.]],dtype=torch.float64)
    out=bn(values)
    expected=np.array([[-1,-2],[1,2]])/np.sqrt([1.001,4.001])
    np.testing.assert_allclose(out.detach().numpy(),expected,atol=1e-14)
    np.testing.assert_allclose(bn.moving_mean.numpy(),[.02,.04])
    np.testing.assert_allclose(bn.moving_variance.numpy(),[1.,1.03])
    before=bn.moving_mean.clone();bn.eval();bn(values*100)
    assert torch.equal(before,bn.moving_mean)
    bn.train();assert torch.isfinite(bn(values[:1])).all() # singleton population variance zero, unlike default TorchBatchNorm


def test_hidden_only_regularization_and_exact_ce():
    schema=DreamsSchema((),(("ref",("A","C","G","T")),),0,(2,),"snv")
    net=DreamsNet(schema).double()
    logits=torch.tensor([[2.,1.,0.,-1.]],dtype=torch.float64)
    labels=torch.tensor([0])
    ce=-2+np.log(np.exp([2,1,0,-1]).sum())
    actual=dreams_loss(logits,labels,net,.1)
    expected=ce+.1*float(net.layers[0].weight.square().sum().detach())
    assert float(actual.detach())==pytest.approx(expected,abs=1e-14)
    with torch.no_grad():net.layers[-1].weight.add_(100)
    assert float(dreams_loss(logits,labels,net,.1).detach())==pytest.approx(expected,abs=1e-14)


def test_keras_adam_epsilon_hat_updates_independent_formula():
    p=torch.nn.Parameter(torch.tensor([1.,2.],dtype=torch.float64))
    optimizer=KerasAdam([p],lr=.01,epsilon=.1)
    expected=np.array([1.,2.]);m=np.zeros(2);v=np.zeros(2)
    for step,gradient in enumerate((np.array([.3,-.2]),np.array([.5,.1])),1):
        p.grad=torch.tensor(gradient,dtype=torch.float64);optimizer.step()
        m=.9*m+.1*gradient;v=.999*v+.001*gradient**2
        expected-=.01*np.sqrt(1-.999**step)/(1-.9**step)*m/(np.sqrt(v)+.1)
        np.testing.assert_allclose(p.detach().numpy(),expected,atol=1e-14)


@pytest.mark.parametrize("relative",["inst/extdata/model_test.h5","tests/testthat/inst/extdata/model_test.h5"])
def test_actual_author_h5_layers_probabilities_loss_against_numpy(n09,relative):
    h5py=pytest.importorskip("h5py")
    path=n09/relative;digest=hashlib.sha256(path.read_bytes()).hexdigest()
    model=read_dreams_h5(path,expected_sha256=digest,research_permission_confirmed=True)
    data=pd.DataFrame({"ref":["A","C","G","T"],"strand":["fwd","rev","fwd","rev"]})
    trace=model.predict(data,return_trace=True)
    with h5py.File(path,"r") as h5:
        encoded=np.eye(4,dtype=np.float32)
        if len(model.network.schema.categorical)==2:
            encoded=np.c_[encoded,np.array([[1,0],[0,1],[1,0],[0,1]],dtype=np.float32)]
        np.testing.assert_array_equal(trace["encoded_input"],encoded)
        values=encoded
        for i in range(1,4):
            values=np.maximum(values@h5[f"model_weights/hidden_{i}/hidden_{i}/kernel:0"][:]+h5[f"model_weights/hidden_{i}/hidden_{i}/bias:0"][:],0)
            np.testing.assert_allclose(trace[f"hidden_{i}"],values,atol=3e-7,rtol=3e-6)
        logits=values@h5["model_weights/output/output/kernel:0"][:]+h5["model_weights/output/output/bias:0"][:]
        exp=np.exp(logits-logits.max(1,keepdims=True));probabilities=exp/exp.sum(1,keepdims=True)
        np.testing.assert_allclose(trace["logits"],logits,atol=3e-7,rtol=3e-6)
        np.testing.assert_allclose(trace["probabilities"],probabilities,atol=3e-7,rtol=3e-6)
        labels=labels_for_observations(data.ref.tolist(),"snv")
        loss=dreams_loss(torch.tensor(trace["logits"]),labels,model.network)
        expected=-np.log(probabilities[np.arange(4),[0,2,3,1]]).mean() # input vocab ACGT, output ATCG
        assert float(loss)==pytest.approx(float(expected),abs=4e-7)
    assert model.assay is None and model.kind=="snv" and model.source_scope=="author_public_categorical_SNV_test_weights"


def test_h5_permission_hash_unknown_architecture_and_external_links(n09,tmp_path):
    h5py=pytest.importorskip("h5py")
    path=n09/"inst/extdata/model_test.h5";digest=hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(PermissionError):read_dreams_h5(path,expected_sha256=digest)
    with pytest.raises(ValueError,match="SHA256"):read_dreams_h5(path,expected_sha256="0"*64,research_permission_confirmed=True)
    copy=tmp_path/"bad.h5";copy.write_bytes(path.read_bytes())
    with h5py.File(copy,"a") as h5:h5["external"]=h5py.ExternalLink("private.h5","/data")
    with pytest.raises(ValueError,match="external links"):
        read_dreams_h5(copy,expected_sha256=hashlib.sha256(copy.read_bytes()).hexdigest(),research_permission_confirmed=True)
    copy.write_bytes(path.read_bytes())
    with h5py.File(copy,"a") as h5:
        config=json.loads(h5.attrs["model_config"]);config["config"]["layers"][-1]["config"]["activation"]="sigmoid";h5.attrs["model_config"]=json.dumps(config)
    with pytest.raises(ValueError,match="activation"):
        read_dreams_h5(copy,expected_sha256=hashlib.sha256(copy.read_bytes()).hexdigest(),research_permission_confirmed=True)


@pytest.mark.parametrize("kind",["snv","indel"])
def test_training_full_branches_patient_only_reproducible_no_global_rng(kind):
    data,valid=frame(kind=kind),frame("validation",kind=kind)
    state=torch.random.get_rng_state().clone();numpy_state=np.random.get_state();threads=torch.get_num_threads()
    result=train_dreams(data,valid,model_features=PAPER_FEATURES,assay=assay(),hidden=(8,4,2),kind=kind,epochs=4,batch_size=3,seed=5)
    again=train_dreams(data,valid,model_features=PAPER_FEATURES,assay=assay(),hidden=(8,4,2),kind=kind,epochs=4,batch_size=3,seed=5)
    assert torch.equal(state,torch.random.get_rng_state()) and torch.get_num_threads()==threads
    assert np.array_equal(numpy_state[1],np.random.get_state()[1])
    assert result.history==again.history and result.epochs_completed==4
    assert result.model.network.embedding is not None and result.model.network.numeric_bn is not None
    np.testing.assert_array_equal(result.model.predict(valid),again.model.predict(valid))
    assert result.model.predict(valid).shape==(4,4 if kind=="snv" else 3)
    assert result.split_receipt["vocabulary_scope"]=="training_only"
    assert set(result.model.training_patient_ids).isdisjoint(set(valid.patient_id))


def test_training_leakage_missing_background_unknown_validation_and_cancellation():
    data,valid=frame(),frame("validation")
    changed=valid.copy();changed.loc[0,"patient_id"]=data.patient_id.iloc[0]
    with pytest.raises(ValueError,match="leakage"):train_dreams(data,changed,model_features=("ref",),assay=assay(),epochs=1)
    changed=data.copy();changed.loc[0,"known_variants_excluded"]=False
    with pytest.raises(ValueError,match="exclusion"):train_dreams(changed,valid,model_features=("ref",),assay=assay(),epochs=1)
    changed=valid.copy();changed.loc[0,"strand"]="new"
    with pytest.raises(ValueError,match="Unknown"):train_dreams(data,changed,model_features=("strand",),assay=assay(),epochs=1)
    event=threading.Event();event.set()
    with pytest.raises(InterruptedError):train_dreams(data,valid,model_features=("ref",),assay=assay(),cancel_event=event)


@pytest.mark.parametrize("kind",["snv","indel"])
def test_training_requires_real_errors_and_matches_but_no_error_holdout_is_valid(kind):
    data,valid=frame(kind=kind),frame("validation",kind=kind)
    valid["obs"]=valid.ref # an error-free held-out panel is not fabricated into errors
    result=train_dreams(data,valid,model_features=("ref",),assay=assay(),kind=kind,epochs=1)
    assert result.epochs_completed==1
    for observations in (data.ref, ["T","C","G","A"] if kind=="snv" else ["I"]*4):
        changed=data.copy();changed["obs"]=observations
        with pytest.raises(ValueError,match="error and matching"):
            train_dreams(changed,valid,model_features=("ref",),assay=assay(),kind=kind,epochs=1)
    changed=data.copy();changed.loc[0,"ref"]="N"
    with pytest.raises(ValueError,match="reference bases"):
        train_dreams(changed,valid,model_features=("read_index",),assay=assay(),kind=kind,epochs=1)


def test_stopping_and_numeric_statistics_not_changed_by_inference():
    result=train_dreams(frame(),frame("validation"),model_features=("read_index","ref"),assay=assay(),hidden=(4,),epochs=10,min_delta=.9,patience=1,batch_size=4)
    assert result.stopped_early and result.epochs_completed==2
    state={k:v.clone() for k,v in result.model.network.state_dict().items()}
    result.model.predict(frame("validation"))
    assert all(torch.equal(value,result.model.network.state_dict()[key]) for key,value in state.items())
    # TF2.6 callback checks wait>=patience after resetting wait on improvement.
    zero=train_dreams(frame(),frame("validation"),model_features=("ref",),assay=assay(),hidden=(4,),epochs=10,min_delta=.1,patience=0)
    assert zero.stopped_early and zero.epochs_completed==1


def test_snv_weights_cannot_be_indel_and_schema_unknown_features_reject():
    with pytest.raises(ValueError,match="features"):
        fit_schema(frame(),("mapping_quality",))
    with pytest.raises(ValueError,match="architecture"):
        DreamsSchema((),(("ref",("A",)),),0,(100000,),"snv")
    model=DreamsModel(DreamsNet(DreamsSchema((),(("ref",("A","C","G","T")),),0,(8,),"snv")))
    assert model.predict(frame().iloc[:0]).shape==(0,4)
    event=threading.Event();event.set()
    with pytest.raises(InterruptedError):model.predict(frame(),cancel_event=event)


def test_persist_reload_numeric_model_no_pickle_no_overwrite(tmp_path):
    result=train_dreams(frame(),frame("validation"),model_features=PAPER_FEATURES,assay=assay(),hidden=(8,4,2),epochs=2,batch_size=4)
    result.model.calibration_beta=.01
    target=tmp_path/"model"
    receipt=save_dreams_model(result.model,target)
    restored=load_dreams_model(target)
    np.testing.assert_array_equal(result.model.predict(frame()),restored.predict(frame()))
    assert restored.assay==result.model.assay and restored.calibration_beta==.01
    with pytest.raises(FileExistsError):save_dreams_model(result.model,target)
    meta=json.loads((target/"model.json").read_text());meta["clinical_validation"]=True;(target/"model.json").write_text(json.dumps(meta))
    with pytest.raises(ValueError,match="contract"):load_dreams_model(target)


def test_snapshot_invalid_weight_shape_even_with_rehashed_archive(tmp_path):
    result=train_dreams(frame(),frame("validation"),model_features=("ref",),assay=assay(),hidden=(4,),epochs=1)
    target=tmp_path/"model";save_dreams_model(result.model,target)
    path=target/"weights.npz"
    with np.load(path,allow_pickle=False) as archive:values={key:archive[key] for key in archive.files}
    values["layers.0.weight"]=np.zeros((1,1));np.savez(path,**values)
    meta=json.loads((target/"model.json").read_text());meta["weights_sha256"]=hashlib.sha256(path.read_bytes()).hexdigest();(target/"model.json").write_text(json.dumps(meta))
    with pytest.raises(ValueError,match="dimensions"):load_dreams_model(target)
