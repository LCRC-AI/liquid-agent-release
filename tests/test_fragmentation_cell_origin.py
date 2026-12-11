"""D9 analytic/input/lifecycle evidence; no original-cohort oracle claim."""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
import threading
import zipfile

import numpy as np
import pytest
from scipy.stats import mannwhitneyu

from liquidbiopsy_agent.analysis import fragmentation_cell_origin as d


def parameters(**kwargs):
    return d.OriginParameters(minimum_genes=3, minimum_reference_fraction=.1,
        bootstrap_replicates=0, permutation_replicates=0, min_gene_fragments=1, **kwargs)


def reference(x=None):
    x = np.asarray(x if x is not None else [[1,5,1],[2,4,4],[3,3,2],[4,2,5],[5,1,3]], dtype=float)
    return d.ExpressionReference(tuple(f"G{i}" for i in range(len(x))), ("A", "B", "C"), x, {"transform":"identity", "reference_id":"analytic_reference"})


def test_wps_exact_interval_oracle_both_boundary_conventions():
    starts = np.array([40, 60, 61, 95, 120, 140])
    ends = starts+np.array([180,120,120,120,120,120])
    positions = np.array([120,180,121,119,150])
    for convention in ("half_open", "author_2016_inclusive"):
        offset = int(convention == "author_2016_inclusive")
        expected = []
        for pos in positions:
            good = bad = 0
            for start,end in zip(starts+offset, ends):
                if start < pos+60 and end > pos-60:
                    if start <= pos-60 and end >= pos+60:good+=1
                    else:bad+=1
            expected.append(good-bad)
        np.testing.assert_array_equal(d.window_protection(starts,ends,positions,convention=convention), expected)
    assert not np.array_equal(d.window_protection(starts,ends,positions), d.window_protection(starts,ends,positions,convention="author_2016_inclusive"))


def test_two_endpoints_disrupt_only_once_and_edges_are_explicit():
    # Tiny fragments are direct mathematical API only: the readers enforce120–180bp.
    assert d.window_protection([110],[130],[120]).tolist() == [-1]
    assert d.window_protection([60],[180],[120]).tolist() == [1]
    assert d.window_protection([60],[180],[120],convention="author_2016_inclusive").tolist() == [-1]
    assert d.window_protection([180],[300],[120]).tolist() == [0]


@pytest.mark.parametrize("args", [([-1],[130],[120]),([100],[90],[120]),([100],[230],[20]),([100,200],[230],[120])])
def test_invalid_wps_inputs(args):
    with pytest.raises(ValueError):d.window_protection(*args)


def test_gene_body_strand_and_author_10001_are_separate():
    plus=d.GeneRegion("A","chr1",100,20100,"+")
    minus=d.GeneRegion("B","chr1",100,20100,"-")
    assert plus.positions("half_open")[[0,-1]].tolist()==[100,10099]
    assert minus.positions("half_open")[[0,-1]].tolist()==[20099,10100]
    assert len(plus.positions("author_2016_inclusive"))==10001
    assert minus.positions("author_2016_inclusive")[-1]==10099
    short=d.GeneRegion("A","chr1",100,1100,"+")
    with pytest.raises(ValueError,match="Short"):short.positions("half_open")
    assert len(short.positions("half_open","author_tss_10kb_window"))==10000
    with pytest.raises(ValueError,match="contig start"):d.GeneRegion("A","chr1",0,20000,"+").positions("half_open")


def test_read_fragment_bed_length_budget_and_centres(tmp_path):
    path=tmp_path/"fragments.bed"
    path.write_text("chr1\t100\t220\nchr1\t200\t380\nchr1\t300\t301\n")
    result=d.read_fragment_bed(path,parameters())
    assert result.starts.tolist()==[100,200] and result.diagnostics["length_rejected"]==1
    with pytest.raises(ValueError,match="budget"):d.read_fragment_bed(path,parameters(max_fragments=1))
    path.write_text("chr1\t100\t100\n")
    with pytest.raises(ValueError,match="positive bounds"):d.read_fragment_bed(path,parameters())
    path.write_text("chr1\t100\t220\tname\n")
    with pytest.raises(ValueError,match="exactly"):d.read_fragment_bed(path,parameters())


def _bam(path, items):
    pysam=pytest.importorskip("pysam")
    with pysam.AlignmentFile(path,"wb",header={"HD":{"VN":"1.6"},"SQ":[{"SN":"chr1","LN":50000},{"SN":"chr2","LN":50000}]}) as bam:
        for name, flag, pos, mate, tlen, contig, matecontig, cigar in items:
            row=pysam.AlignedSegment()
            row.query_name=name;row.flag=flag;row.reference_id=contig;row.reference_start=pos
            row.mapping_quality=60;row.cigartuples=cigar;row.next_reference_id=matecontig;row.next_reference_start=mate;row.template_length=tlen
            qlen=sum(n for op,n in cigar if op in (0,1,4,7,8))
            row.query_sequence="A"*qlen;row.query_qualities=pysam.qualitystring_to_array("I"*qlen)
            bam.write(row)


def test_actual_bam_reverse_read1_min_start_tlen_and_bed_wps_equivalence(tmp_path):
    path=tmp_path/"molecules.bam"
    # read1 is on the right with negativeTLEN; read2 is on the left.
    _bam(path,[("reverse",83,230,100,-180,0,0,[(0,50)]),("reverse",163,100,230,180,0,0,[(0,50)]),
        ("forward",99,400,530,180,0,0,[(0,50)]),("forward",147,530,400,-180,0,0,[(0,50)])])
    bam=d.read_paired_bam(path,parameters())
    assert bam.starts.tolist()==[100,400] and bam.ends.tolist()==[280,580]
    bed=tmp_path/"molecules.bed";bed.write_text("chr1\t100\t280\nchr1\t400\t580\n")
    plain=d.read_fragment_bed(bed,parameters())
    for mode in ("half_open","author_2016_inclusive"):
        np.testing.assert_array_equal(d.window_protection(bam.starts,bam.ends,np.arange(60,700),convention=mode),
            d.window_protection(plain.starts,plain.ends,np.arange(60,700),convention=mode))


@pytest.mark.parametrize("flag,contig,matecontig,cigar,tlen",[
    (97,0,0,[(0,50)],180), # not proper
    (99|1024,0,0,[(0,50)],180), (99|512,0,0,[(0,50)],180),
    (99|256,0,0,[(0,50)],180), (99|2048,0,0,[(0,50)],180),
    (99,0,1,[(0,50)],180), (99,0,0,[(4,5),(0,45)],180),
    (99,0,0,[(0,50)],119), (99,0,0,[(0,50)],181), (99|8,0,0,[(0,50)],180),
])
def test_bam_excluded_alignment_branches(tmp_path,flag,contig,matecontig,cigar,tlen):
    path=tmp_path/"excluded.bam"
    _bam(path,[("bad",flag,100,230,tlen,contig,matecontig,cigar)])
    assert d.read_paired_bam(path,parameters()).diagnostics["accepted_fragments"]==0


def test_bam_identity_bounds_and_alignment_budgets(tmp_path):
    path=tmp_path/"ambiguous.bam"
    row=("same",99,100,230,180,0,0,[(0,50)])
    _bam(path,[row,row])
    with pytest.raises(ValueError,match="Duplicate primary"):d.read_paired_bam(path,parameters())
    with pytest.raises(ValueError,match="budget"):d.read_paired_bam(path,parameters(max_alignments=1))
    _bam(path,[("bad",99,49900,49930,180,0,0,[(0,50)])])
    with pytest.raises(ValueError,match="incoherent"):d.read_paired_bam(path,parameters())


def test_low_coverage_not_zero_spectrum_and_header_contigs():
    g=(d.GeneRegion("A","chr1",100,20000,"+"),d.GeneRegion("B","chr2",100,20000,"+"))
    table=d.FragmentTable(("chr1",),np.array([200]),np.array([380]),{})
    profiles,qc=d.gene_wps(table,g,parameters())
    assert list(profiles)==["A"] and qc[1]["status"]=="low_coverage"
    bad=d.FragmentTable(("chr1",),np.array([200]),np.array([380]),{"contigs":{"1":50000}})
    with pytest.raises(ValueError,match="contig"):d.gene_wps(bad,g,parameters())


def test_explicit_short_gene_target_extension_or_exclusion_qc():
    gene=(d.GeneRegion("short","chr1",100,500,"+"),)
    table=d.FragmentTable(("chr1",),np.array([800]),np.array([980]),{})
    profiles,qc=d.gene_wps(table,gene,parameters())
    assert "short" in profiles and qc[0]["target_extends_beyond_annotated_gene"]
    profiles,qc=d.gene_wps(table,gene,parameters(short_gene_policy="exclude"))
    assert not profiles and qc[0]["status"]=="short_gene_excluded"


@pytest.mark.parametrize("n",[1,13,28,13000,13001,13002])
def test_next235_true_smooth_minimum(n):
    actual=d.next_235_length(n)
    def smooth(v):
        for factor in (2,3,5):
            while v%factor==0:v//=factor
        return v==1
    assert smooth(actual) and actual>=n
    assert not any(smooth(k) for k in range(n,actual))


def _independent_periodogram(x):
    # Direct recurrence and literal DFT; not lfilter/FFT/convolution wrappers.
    n=len(x); joined=list(x[:300])+list(x); filtered=[]
    coeff=[1/(5+4*i) for i in range(24)]
    for i,value in enumerate(joined):
        filtered.append(value+sum(c*filtered[i-j-1] for j,c in enumerate(coeff) if i>j))
    filtered=np.array(filtered[300:]);t=np.arange(n)-(n-1)/2
    filtered-=filtered.mean()+t*np.sum(t*filtered)/np.sum(t*t)
    m=int(.3*n);taper=np.array([.5*(1-np.cos(np.pi*(2*i+1)/(2*m))) for i in range(m)])
    window=np.r_[taper,np.ones(n-2*m),taper[::-1]]
    nf=d.next_235_length(n+int(.3*n));data=np.r_[filtered*window,np.zeros(nf-n)]
    z=np.array([sum(v*np.exp(-2j*np.pi*k*j/nf) for j,v in enumerate(data)) for k in range(nf)])
    power=abs(z)**2/n;power[0]=(power[1]+power[-1])/2
    smooth=np.array([(.25*power[(i-1)%nf]+.5*power[i]+.25*power[(i+1)%nf])/.625 for i in range(nf)])
    return smooth[1:nf//2+1]


def test_spectrum_direct_recurrence_and_literal_dft_oracle():
    x=np.sin(np.arange(300)*2*np.pi/197)+np.arange(300)*.002
    observed=d.periodogram(x)
    np.testing.assert_allclose(observed["power"],_independent_periodogram(x),atol=1e-10,rtol=1e-9)
    assert observed["nfft"]==400


def test_actual_10kb_period_band_metadata_and_amplitude_squared():
    x=np.sin(np.arange(10000)*2*np.pi/197)
    spec=d.periodogram(x)
    for band in ("author_labels_193_196_199","paper_results_196_199"):
        a,details=d.band_intensity(spec,band)
        b,_=d.band_intensity(d.periodogram(3*x),band)
        assert a>0 and b==pytest.approx(9*a,rel=1e-12)
        assert details["band"]==band and details["bins"]>0
    assert d.band_intensity(spec)[1]!=d.band_intensity(spec,"paper_results_196_199")[1]
    with pytest.raises(ValueError,match="no FFT bins"):d.band_intensity(d.periodogram(np.arange(300)),"author_labels_193_196_199")
    for bad in ([1,2],np.r_[np.zeros(299),np.nan]):
        with pytest.raises(ValueError):d.periodogram(bad)


def test_reference_transform_floor_gene_filter_and_scale_guards():
    ref=d.ExpressionReference(("a","b","c"),("1","2","3"),np.array([[0,1,2],[1,2,3],[4,5,6.]]),{})
    result=d.transform_reference(ref,"historical_hpa_log2_floor004")
    assert result.genes==("b","c") and result.values[0,0]==0
    ref=d.ExpressionReference(("a",),("1","2","3","4"),np.array([[0,1,2,3.]]),{})
    assert d.transform_reference(ref,"historical_hpa_log2_floor004").values[0,0]==pytest.approx(np.log2(.04))
    declaration={"input":"ref.tsv","input_sha256":"a"*64,"reference_id":"ref","reference_version":"v1","reference_build":"GRCh38",
        "gene_annotation_version":"Ensembl110","value_scale":"nCPM","transform":"historical_hpa_log2_floor004","source_uri":"https://example.org/ref","licence":"test","donor_partition":"external_reference"}
    with pytest.raises(ValueError,match="FPKM"):d.ReferenceDeclaration(**declaration)
    declaration.update(value_scale="TPM",transform="identity")
    with pytest.raises(ValueError,match="Identity"):d.ReferenceDeclaration(**declaration)


def test_actual_negative_correlation_order_ties_and_no_percentages():
    ref=reference();intensity={f"G{i}":i+1 for i in range(5)}
    out=d.score_cell_origins(intensity,ref,parameters())
    assert out["cells"][0]["cell_id"]=="B" and out["cells"][0]["pearson_correlation"]==pytest.approx(-1,abs=1e-14)
    assert out["cells"][-1]["cell_id"]=="A"
    assert "percentage" not in json.dumps(out)
    ties=d.rank_correlations([-.5,-.5,None,.8],("b","a","missing","c"))
    assert [r["cell_id"] for r in ties]==["a","b","c","missing"]
    assert ties[0]["rank"]==ties[1]["rank"]==1.5


def test_missing_constant_references_and_insufficient_genes():
    x=reference().values.copy();x[0,0]=np.nan;x[:,2]=1
    out=d.score_cell_origins({f"G{i}":i for i in range(5)},reference(x),parameters())
    assert out["cells"][-1]["rank"] is None and out["cells"][-1]["cell_id"]=="C"
    with pytest.raises(ValueError,match="coverage"):d.score_cell_origins({"G0":1},reference(),parameters())
    with pytest.raises(ValueError,match="constant"):d.score_cell_origins({f"G{i}":1 for i in range(5)},reference(),parameters())
    bad=reference();bad=d.ExpressionReference(("G0",)*5,bad.cells,bad.values,{})
    with pytest.raises(ValueError,match="Duplicate"):d.score_cell_origins({"G0":1},bad,parameters())
    with pytest.raises(ValueError,match="nonnegative"):d.score_cell_origins({f"G{i}":-i for i in range(5)},reference(),parameters())


def test_collinear_mixed_reference_keeps_ambiguity_not_fractions():
    x=reference().values.copy();x[:,2]=2*x[:,1]+3
    out=d.score_cell_origins({f"G{i}":i for i in range(5)},reference(x),parameters())
    diag=out["collinearity"]
    assert diag["condition_number"] is None and len(diag["ambiguous_pairs"])==3
    ranks={r["cell_id"]:r["rank"] for r in out["cells"]}
    assert ranks["B"]==ranks["C"]
    mix=x[:,0]*.4+x[:,1]*.6
    out=d.score_cell_origins(dict(zip(reference().genes,mix)),reference(x),parameters())
    assert out["collinearity"]["ambiguous_pairs"]
    assert all("fraction" not in row for row in out["cells"])


def test_seeded_block_stability_background_and_block_requirement():
    p=parameters().model_copy(update={"bootstrap_replicates":12,"permutation_replicates":12})
    ref=reference();values={f"G{i}":i for i in range(5)};blocks={f"G{i}":f"chr{i}" for i in range(5)}
    first=d.score_cell_origins(values,ref,p,gene_blocks=blocks)
    assert first==d.score_cell_origins(values,ref,p,gene_blocks=blocks)
    assert first["cells"][0]["bootstrap_scored_replicates"]==12
    assert 0<first["cells"][0]["permutation_lower_tail_p"]<=1
    with pytest.raises(ValueError,match="explicit"):d.score_cell_origins(values,ref,p)
    with pytest.raises(ValueError,match="three"):d.score_cell_origins(values,ref,p,gene_blocks={g:"one" for g in values})
    event=threading.Event();event.set()
    with pytest.raises(InterruptedError):d.score_cell_origins(values,ref,p,gene_blocks=blocks,cancel_event=event)


def test_score_time_budget_is_checked_without_synthesizing_results(monkeypatch):
    ticks=iter([0,0,2])
    monkeypatch.setattr(d.time,"monotonic",lambda:next(ticks))
    with pytest.raises(ValueError,match="time budget"):
        d.score_cell_origins({f"G{i}":i for i in range(5)},reference(),parameters(max_seconds=1))


def _cohort():
    return np.array([[1,4],[2,3],[2,3],[4,1],[3,2],[4,1.]]),("A","B"),("control",)*3+("case",)*3,tuple(f"P{i}" for i in range(6))


def test_cohort_mann_whitney_foldchange_bh_analytic_and_direction():
    ranks,cells,groups,patients=_cohort()
    out=d.compare_cohort_ranks(ranks,cells,groups,patients,group_order=("control","case"),feature_hashes=("f"*64,)*6,reference_hashes=("a"*64,)*6)
    row=out["cells"][0]
    oracle=mannwhitneyu(ranks[:3,0],ranks[3:,0],method="asymptotic",use_continuity=True)
    assert row["p"]==pytest.approx(oracle.pvalue) and row["statistic"]==oracle.statistic
    assert row["foldchange_second_over_first"]==pytest.approx(2.2)
    assert row["q_bh"]>=row["p"]
    np.testing.assert_allclose(d._bh(np.array([.04,.01,.03])),[.04,.03,.04])


def test_cohort_patient_confound_reference_gates_and_adjustment():
    ranks,cells,groups,patients=_cohort()
    kwargs={"group_order":("control","case"),"feature_hashes":("f"*64,)*6,"reference_hashes":("a"*64,)*6}
    with pytest.raises(ValueError,match="unique patient"):d.compare_cohort_ranks(ranks,cells,groups,("P",)*6,**kwargs)
    with pytest.raises(ValueError,match="confounded"):d.compare_cohort_ranks(ranks,cells,groups,patients,batches=groups,**kwargs)
    with pytest.raises(ValueError,match="identical"):d.compare_cohort_ranks(ranks,cells,groups,patients,**{**kwargs,"reference_hashes":("a"*64,)*5+("b"*64,)})
    out=d.compare_cohort_ranks(ranks,cells,groups,patients,covariates=[[0],[1],[2],[0],[1],[2]],**kwargs)
    assert out["method"]=="independent_covariate_OLS_rank_contrast" and out["cells"][0]["rank_contrast"]==pytest.approx(2)


def test_hpa_stream_real_format_subset_scale_metadata_and_zip_gate(tmp_path):
    def archive(name,member,text):
        path=tmp_path/name
        with zipfile.ZipFile(path,"w") as z:z.writestr(member,text)
        return path
    meta=archive("meta.zip","rna_single_cell_type_cell_types.tsv","Cell type\tCell type group\tCell type class\nA\tgroupA\timmune\nB\tgroupB\tepithelial\n")
    values=archive("hpa.zip","rna_single_cell_type.tsv","Gene\tGene name\tCell type\tnCPM\nG0\tg\tA\t3\nG0\tg\tB\t7\nG1\tg\tA\t0\nG1\tg\tB\t1\n")
    ref=d.read_hpa_single_cell(values,meta,("G0","G1","missing"),reference_version="fixture25.1",reference_build="GRCh38",gene_annotation_version="declared")
    assert ref.values[0].tolist()==[2,3] and np.isnan(ref.values[-1]).all()
    assert ref.metadata["paper_reference_equivalence"] is False and ref.metadata["cell_annotations"][0]["Cell type class"]=="immune"
    bad=archive("bad.zip","../rna_single_cell_type.tsv","bad")
    with pytest.raises(ValueError,match="expected"):d.read_hpa_single_cell(bad,meta,("G0","G1","missing"),reference_version="v",reference_build="b",gene_annotation_version="a")


def fixture_manifest(tmp_path):
    root=tmp_path/"source";root.mkdir()
    genes=root/"genes.tsv"
    genes.write_text("gene_id\tchromosome\tstart\tend\tstrand\nG0\tchr1\t1000\t21000\t+\nG1\tchr2\t1000\t21000\t+\nG2\tchr3\t1000\t21000\t+\n")
    bed=root/"fragments.bed"
    with bed.open("w") as stream:
        for i in range(3):
            for start in range(900,11200,193+i*3):
                for _ in range(i+1):stream.write(f"chr{i+1}\t{start}\t{start+180}\n")
    ref=root/"reference.tsv";ref.write_text("gene_id\tcell_A\tcell_B\nG0\t1\t9\nG1\t3\t5\nG2\t8\t2\n")
    def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
    payload={"source_kind":"synthetic_fixture","gene_regions":"genes.tsv","gene_regions_sha256":digest(genes),"reference_build":"GRCh38","gene_annotation_version":"synthetic_definition",
        "expression_reference":{"input":"reference.tsv","input_sha256":digest(ref),"reference_id":"synthetic","reference_version":"v1","reference_build":"GRCh38","gene_annotation_version":"synthetic_definition",
            "value_scale":"TPM","transform":"log2p1","source_uri":"https://example.org/synthetic","licence":"synthetic fixture","donor_partition":"external_reference"},
        "samples":[{"sample_id":"sample","input":"fragments.bed","input_sha256":digest(bed),"representation":"molecular_fragment_bed","reference_build":"GRCh38",
            "specimen_type":"plasma","library_strategy":"paired_end_WGS","assay_protocol":"synthetic fragment fixture"}],"parameters":parameters().model_dump()}
    path=root/"manifest.json";path.write_text(json.dumps(payload));return path,payload


def test_manifest_build_training_patient_and_representation_gates(tmp_path):
    _,payload=fixture_manifest(tmp_path)
    payload["samples"][0]["reference_build"]="GRCh37"
    with pytest.raises(ValueError,match="build mismatch"):d.OriginManifest.model_validate(payload)
    payload["samples"][0]["reference_build"]="GRCh38"
    payload["expression_reference"].update(donor_partition="training_only",training_patient_ids=["P1"],evaluated_patient_ids=["P1"])
    with pytest.raises(ValueError,match="overlap"):d.OriginManifest.model_validate(payload)
    payload["expression_reference"].update(evaluated_patient_ids=["P2"])
    with pytest.raises(ValueError,match="evaluated"):d.OriginManifest.model_validate(payload)
    payload["samples"][0]["patient_id"]="P2"
    d.OriginManifest.model_validate(payload)
    payload["samples"][0]["representation"]="centre_bed"
    with pytest.raises(ValueError):d.OriginManifest.model_validate(payload)


def test_full_executable_output_hash_plot_nooverwrite_and_progress(tmp_path):
    path,payload=fixture_manifest(tmp_path)
    progress=[];out=tmp_path/"output"
    result=d.run_fragmentation_cell_origin(path,out,progress_callback=progress.append)
    assert result["validation_level"]=="V1" and len(result["artifacts"])==5
    data=json.loads((out/"origin.json").read_text())
    assert data["samples"][0]["sample"]["patient_id"] is None
    assert data["parameters"]["coordinate_convention"]=="author_2016_inclusive"
    assert data["samples"][0]["origin"]["cells"][0]["rank"]==1
    assert (out/result["artifacts"][-1]).read_bytes().startswith(b"\x89PNG")
    assert progress[-1]["stage"]=="origin_publish" and (out/".complete.json").exists()
    with pytest.raises(FileExistsError):d.run_fragmentation_cell_origin(path,out)
    with pytest.raises(ValueError,match="outside"):d.run_fragmentation_cell_origin(path,path.parent/"bad-output")


def test_hash_mutation_cancellation_and_staging_cleanup(tmp_path):
    path,_=fixture_manifest(tmp_path)
    source=path.parent/"reference.tsv"
    event=threading.Event();event.set()
    with pytest.raises(InterruptedError):d.run_fragmentation_cell_origin(path,tmp_path/"cancel",cancel_event=event)
    assert not (tmp_path/"cancel").exists()
    def mutate(progress):
        if progress["stage"]=="origin_publish":source.write_text(source.read_text()+"\n")
    with pytest.raises(ValueError,match="changed during"):d.run_fragmentation_cell_origin(path,tmp_path/"mutated",progress_callback=mutate)
    assert not (tmp_path/"mutated").exists() and not list(tmp_path.glob(".*.staging-*"))
    with pytest.raises(ValueError,match="SHA256"):d.run_fragmentation_cell_origin(path,tmp_path/"stale")


def test_execution_never_overwrites_a_newly_appearing_output(tmp_path):
    path,_=fixture_manifest(tmp_path);output=tmp_path/"output"
    def occupy(progress):
        if progress["stage"]=="origin_publish":output.mkdir()
    with pytest.raises(FileExistsError,match="appeared"):d.run_fragmentation_cell_origin(path,output,progress_callback=occupy)
    assert output.is_dir() and not list(output.iterdir()) and not list(tmp_path.glob(".*.staging-*"))


def test_relative_path_symlink_escape_and_duplicate_region_reference_rows(tmp_path):
    root=tmp_path/"root";root.mkdir();outside=tmp_path/"outside";outside.write_text("data")
    (root/"link").symlink_to(outside)
    for name in ("../outside",str(outside),"link"):
        with pytest.raises(ValueError,match="relative"):d._input_path(root,name)
    genes=root/"genes.tsv";genes.write_text("gene_id\tchromosome\tstart\tend\tstrand\nG\tchr1\t1000\t21000\t+\nG\tchr1\t1000\t21000\t+\n")
    with pytest.raises(ValueError,match="Duplicate"):d.read_gene_regions(genes,parameters())
