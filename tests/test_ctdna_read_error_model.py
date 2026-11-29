from __future__ import annotations

from dataclasses import replace
import hashlib
import json
import math
import os
from pathlib import Path
import threading

import numpy as np
import pandas as pd
import pytest

from liquidbiopsy_agent.analysis.ctdna_read_error_model import (
    AssayContract, LocusEvidence, background_from_bam, correct_probabilities, downsampling_beta, evaluate_background_calibration,
    extract_bam_features, fit_evidence, fixed_parameter_interval, log_likelihood, prepare_locus_evidence,
    require_matching_assay, sample_background_training, sequence_entropy,
)


def assay(umi=True):
    return AssayContract("fixture_platform", "fixture_panel", "fixture_library", "fixture_chr1",
                         "fgbio_cd_ce_consensus" if umi else "no_umi",
                         "consensus_overlap_trimmed" if umi else "unique_fragments_overlap_trimmed")


def evidence(count=10, n=100, a=.001, b=.001, prefix="m"):
    return LocusEvidence(prefix, np.arange(n) < count, np.full(n, a), np.full(n, b), tuple(f"{prefix}{i}" for i in range(n)))


@pytest.fixture
def n09():
    folder = os.environ.get("LIQUID_DREAMS_N09_ROOT")
    if not folder:
        pytest.skip("Explicit external N09 research fixture root is not configured.")
    return Path(folder) / "inst/extdata"


@pytest.mark.parametrize("sequence,k,expected", [("AAA",1,0),("AT",1,.30103),("ATG",1,.47712),("ATGCGTC",2,.77815)])
def test_author_entropy_answers(sequence,k,expected):
    assert sequence_entropy(sequence,k) == pytest.approx(expected,abs=1e-5)


def test_actual_csv_entropy_and_gc(n09):
    frame=pd.read_csv(n09/"training_data.csv")
    for row in frame.to_dict("records"):
        assert sequence_entropy(row["context11"]) == pytest.approx(row["local_complexity_1"],abs=1e-12)
        assert sequence_entropy(row["context11"],2) == pytest.approx(row["local_complexity_2"],abs=1e-12)
        assert (row["context11"].count("G")+row["context11"].count("C"))/11 == pytest.approx(row["local_GC"],abs=1e-12)


def test_actual_bam_one_based_reverse_umi(n09):
    pytest.importorskip("pysam")
    before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (n09/"mini_example.bam",n09/"ref.fasta",n09/"ref.fasta.fai")}
    result=extract_bam_features(n09/"mini_example.bam",n09/"ref.fasta",[("chr1",11),("chr1",13),("chr1",11),("chr1",19)])
    assert result.records_scanned == 4
    rows=result.features
    rev=rows[(rows.qname=="sample_1:1")&(rows.genomic_pos==11)].iloc[0]
    assert (rev.obs,rev.ref,rev.read_index,rev.seq_length,rev.fragment_size,rev.umi_count,rev.umi_errors)==("A","A",5,6,10,5,0)
    error=rows[(rows.qname=="sample_1:2")&(rows.genomic_pos==13)].iloc[0]
    assert (error.obs,error.ref,error.read_index,error.n_other_errors,error.umi_count)==("T","A",3,0,3)
    assert set(rows.context11)=={"AAAAAAAAAAA"}
    assert result.coverage[result.coverage.genomic_pos==19].iloc[0].status=="unscored_reference_boundary"
    assert result.warnings # author's miniature BAM contig LN10 vs FASTA20
    assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (n09/"mini_example.bam",n09/"ref.fasta",n09/"ref.fasta.fai")}


def test_no_umi_empty_and_missing_umi(n09):
    pytest.importorskip("pysam")
    result=extract_bam_features(n09/"mini_example_no_umi.bam",n09/"ref.fasta",[("chr1",11)],include_umi=False)
    assert len(result.features)>0 and "umi_count" not in result.features
    with pytest.raises(ValueError,match="UMI"):
        extract_bam_features(n09/"mini_example_no_umi.bam",n09/"ref.fasta",[("chr1",11)])
    result=extract_bam_features(n09/"empty_example.bam",n09/"ref.fasta",[("chr1",11)])
    assert result.features.empty and result.coverage.iloc[0].status=="unscored_no_coverage"


def write_bam(tmp_path,cigar="4M1I5M",sequence="AAAAATAAAA",md="9",umi=False,reference_pair=False):
    pysam=pytest.importorskip("pysam")
    fasta=tmp_path/"ref.fa";fasta.write_text(">chr1\n"+"A"*100+"\n");pysam.faidx(str(fasta))
    path=tmp_path/"x.bam"
    with pysam.AlignmentFile(str(path),"wb",header={"HD":{"VN":"1.6"},"SQ":[{"SN":"chr1","LN":100}]}) as stream:
        read=pysam.AlignedSegment();read.query_name="synthetic1";read.flag=99;read.reference_id=0;read.reference_start=10
        read.mapping_quality=60;read.cigarstring=cigar;read.query_sequence=sequence;read.query_qualities=pysam.qualitystring_to_array("I"*len(sequence))
        read.template_length=50;read.next_reference_id=0;read.next_reference_start=40;read.set_tag("MD",md)
        if umi:
            read.set_tag("cd",[3]*len(sequence));read.set_tag("ce",[0]*len(sequence));read.set_tag("cD",3);read.set_tag("cE",0.0)
        stream.write(read)
        if reference_pair:
            read.query_name="synthetic2";read.query_sequence="A"*len(sequence);read.query_qualities=pysam.qualitystring_to_array("I"*len(sequence));read.set_tag("MD",str(len(sequence)))
            stream.write(read)
    return path,fasta


def test_single_indel_class_features_and_distinct_snv(tmp_path):
    bam,fasta=write_bam(tmp_path)
    indel=extract_bam_features(bam,fasta,[("chr1",14)],include_umi=False,kind="indel").features.iloc[0]
    snv=extract_bam_features(bam,fasta,[("chr1",14)],include_umi=False).features.iloc[0]
    assert (indel.obs,indel.indel_length,indel.read_index,indel.n_other_errors)==("I",1,4,-1)
    assert snv.obs=="A" and snv.n_other_errors==0


def test_multiple_indels_and_splice_fail(tmp_path):
    bam,fasta=write_bam(tmp_path,cigar="2M1I2M1I3M",sequence="AAAAAAAAA",md="7")
    with pytest.raises(ValueError,match="Multiple/complex"):
        extract_bam_features(bam,fasta,[("chr1",14)],include_umi=False,kind="indel")
    bam,fasta=write_bam(tmp_path,cigar="4M2N4M",sequence="AAAAAAAA",md="8")
    with pytest.raises(ValueError,match="CIGAR"):
        extract_bam_features(bam,fasta,[("chr1",14)],include_umi=False)


def test_cancellation_and_scan_budget(n09):
    pytest.importorskip("pysam")
    event=threading.Event();event.set()
    with pytest.raises(InterruptedError):
        extract_bam_features(n09/"mini_example.bam",n09/"ref.fasta",[("chr1",11)],cancel_event=event)
    with pytest.raises(ValueError,match="scanned-read"):
        extract_bam_features(n09/"mini_example.bam",n09/"ref.fasta",[("chr1",11)],max_records=1)


def test_beta_and_exact_odds_correction():
    beta=downsampling_beta(retained_mismatches=2,eligible_coverage=100,sampled_matches=2)
    assert beta==2/98
    p=np.array([[.7,.1,.15,.05]])
    out=correct_probabilities(p,["A"],beta)
    error=beta*.3/(.7+beta*.3)
    np.testing.assert_allclose(out,[[1-error,error/3,error/2,error/6]])
    certainty=correct_probabilities([[1,0,0,0]],["A"],.1)
    assert certainty[0,0]==.999999999999 and (certainty[0,1:]==1e-13).all()
    with pytest.raises(ValueError):downsampling_beta(retained_mismatches=10,eligible_coverage=10,sampled_matches=1)


def test_indel_correction_class_order():
    out=correct_probabilities([[.8,.1,.1]],["C"],.1,kind="indel")
    assert out[0,0]==pytest.approx(1-.02/.82)
    np.testing.assert_allclose(correct_probabilities([[.1,.8,.1]],["D"],.1,kind="indel"),out[:,[1,0,2]])


def test_source_site_likelihood_em_and_ci_against_closed_form():
    locus=evidence(10,100,.001,.02)
    fit=fit_evidence([locus])
    expected_tf=2*(.1-.001)/(1-.02-.001)
    assert fit.tf_est==pytest.approx(expected_tf,abs=2e-8)
    assert fit.converged and fit.degrees_of_freedom==1
    p=expected_tf/2*(1-.02)+(1-expected_tf/2)*.001
    expected_ll=10*math.log(p)+90*math.log(1-p)
    assert fit.ll_alternative==pytest.approx(expected_ll,abs=1e-8)
    low,high=fixed_parameter_interval([locus],fit)
    assert 0<low<fit.tf_est<high<2
    for endpoint in (low,high):
        assert 2*(fit.ll_alternative-log_likelihood([locus],endpoint))==pytest.approx(3.841458820694124,abs=1e-7)
    assert all(np.diff(fit.trace)>=-1e-10)


def test_catalog_source_mixture_not_product_of_pvalues():
    loci=[evidence(10,100,prefix="a"),evidence(0,100,prefix="b")]
    fit=fit_evidence(loci,mode="catalog")
    assert fit.converged and fit.degrees_of_freedom==2
    assert fit.posterior_mutation[0]>.99 and fit.posterior_mutation[1]<.01
    assert fit.r_est>=.5
    assert fit.ll_alternative>=fit.ll_null
    assert fit.statistic==pytest.approx(2*(fit.ll_alternative-fit.ll_null))


def test_duplicate_molecules_cross_locus_and_same_locus_rejected():
    with pytest.raises(ValueError,match="Repeated"):
        LocusEvidence("x",np.array([1,0]),np.array([.1,.1]),np.array([.1,.1]),("same","same"))
    a=evidence(prefix="a")
    with pytest.raises(ValueError,match="Duplicate"):
        fit_evidence([a,a],mode="catalog")
    b=LocusEvidence("b",a.observed_alternate,a.error_ref_to_mut,a.error_mut_to_ref,a.molecule_ids)
    with pytest.raises(ValueError,match="share molecules"):
        fit_evidence([a,b],mode="catalog")


def test_empty_evidence_is_unscored_not_negative_and_nonconvergence():
    empty=evidence(0,0)
    result=fit_evidence([empty])
    assert result.status=="unscored_no_coverage" and result.source_asymptotic_pvalue is None and result.tf_est is None
    assert fit_evidence([evidence(0)]).tf_est==0
    assert fit_evidence([evidence(100)]).tf_est==2
    assert not fit_evidence([evidence()],max_iterations=1).converged
    event=threading.Event();event.set()
    with pytest.raises(InterruptedError):fit_evidence([evidence()],cancel_event=event)


@pytest.mark.parametrize("field,value",[("platform","IonTorrent"),("panel","WGS"),("library_protocol","other"),("reference_build","other"),("umi_convention","no_umi")])
def test_assay_ood_gates(field,value):
    original=assay()
    changes={field:value}
    if field=="umi_convention":changes["molecule_preparation"]="unique_fragments_overlap_trimmed"
    with pytest.raises(ValueError,match="Out-of-domain"):
        require_matching_assay(original,replace(original,**changes))


def test_holdout_calibration_no_patient_leakage():
    result=evaluate_background_calibration([[.97,.01,.01,.01],[.97,.01,.01,.01]],["A","A"],["A","T"],beta=.1,
                                         training_patient_ids={"train"},heldout_patient_ids=["held","held"])
    assert result["clinical_threshold"] is None and result["rows"]==2
    with pytest.raises(ValueError,match="unseen"):
        evaluate_background_calibration([[.97,.01,.01,.01]],["A"],["A"],beta=.1,training_patient_ids={"p"},heldout_patient_ids=["p"])


def test_negative_sampling_weighted_reads_and_variant_exclusion():
    records=[]
    for read,size in (("short",10),("long",90)):
        for pos in (10,11):records.append({"qname":read,"chr":"c","genomic_pos":pos,"read_start":10,"first_in_pair":1,"obs":"A","ref":"A","fragment_size":size})
    records.append({"qname":"error","chr":"c","genomic_pos":10,"read_start":10,"first_in_pair":1,"obs":"T","ref":"A","fragment_size":10})
    frame=pd.DataFrame(records)
    result,receipt=sample_background_training(frame,sampled_matches=10000,eligible_coverage=100,excluded_positions={("c",11)},seed=12)
    assert len(result)==10001 and set(result.genomic_pos)=={10}
    negatives=result[result.obs==result.ref]
    assert .87<(negatives.qname=="long").mean()<.93
    assert receipt["beta"]==10000/99
    repeat,_=sample_background_training(frame,sampled_matches=10000,eligible_coverage=100,excluded_positions={("c",11)},seed=12)
    pd.testing.assert_frame_equal(result,repeat)


def test_registered_model_and_counterfactual_context_stays_fixed():
    class Model:
        kind="snv"
        assay=assay(False)
        seen=[]
        def predict(self,frame,**kwargs):
            self.seen.append(frame.copy())
            return np.array([[.8,.1,.05,.05]]) if frame.ref.iloc[0]=="A" else np.array([[.1,.8,.05,.05]])
    model=Model()
    frame=pd.DataFrame({"chr":["c"],"genomic_pos":[10],"ref":["A"],"obs":["T"],"molecule_id":["m"],"trinucleotide_ctx":["AAA"]})
    catalog=pd.DataFrame({"chr":["c"],"genomic_pos":[10],"ref":["A"],"alt":["T"]})
    loci=prepare_locus_evidence(frame,catalog,model,model_assay=model.assay,observed_assay=model.assay,beta=.01)
    assert len(loci)==1 and model.seen[1].ref.iloc[0]=="T" and model.seen[1].trinucleotide_ctx.iloc[0]=="AAA"
    model.assay=None
    with pytest.raises(ValueError,match="actual registered"):
        prepare_locus_evidence(frame,catalog,model,model_assay=assay(False),observed_assay=assay(False),beta=.01)


def test_bam_background_registration_to_labels_beta_and_variants(tmp_path):
    bam,fasta=write_bam(tmp_path,cigar="9M",sequence="AAAATAAAA",md="4A4",reference_pair=True)
    registration=pd.DataFrame({"qname":["synthetic1","synthetic2"],"read_group":["",""],"molecule_id":["explicit_m1","explicit_m2"],"patient_id":["patient1","patient1"],
                               "role":"train","is_background":True,"known_variants_excluded":True})
    data,receipt=background_from_bam(bam,fasta,[("chr1",p) for p in range(11,20)],registration=registration,assay=assay(False),excluded_positions=set(),seed=3)
    assert len(data)==2 and set(data.obs)=={"A","T"} and receipt["beta"]==1/17
    assert set(data.molecule_id)<= {"explicit_m1","explicit_m2"}
    assert receipt["denominator_scope"]=="same_registered_high_quality_proper_pair_feature_grid" and receipt["validation_level"]=="V1"
    with pytest.raises(ValueError,match="No observed background errors"):
        background_from_bam(bam,fasta,[("chr1",p) for p in range(11,20)],registration=registration,assay=assay(False),excluded_positions={("chr1",15)})
    with pytest.raises(ValueError,match="requires explicit"):
        background_from_bam(bam,fasta,[("chr1",15)],registration=registration.assign(qname=["unregistered1","unregistered2"]),assay=assay(False),excluded_positions=set())
