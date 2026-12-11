"""D6 independent numerical/review gates; no author or clinical oracle claim."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import threading

import numpy as np
import pandas as pd
import pytest

from liquidbiopsy_agent.analysis import ddpcr_clustering as d


def cloud(centres, count=80, noise=12, seed=9):
    rng = np.random.default_rng(seed)
    return np.vstack([rng.normal(c, noise, (count, 2)) for c in centres])


def write_csv(path, values):
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Ch1 Amplitude", "Ch2 Amplitude"])
        writer.writerows(values)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest_fixture(tmp_path, *, controls=True, targets=("A", "B")):
    source = tmp_path/"source"
    source.mkdir()
    negative = np.array([1000., 1000.])
    primary = np.array([[6000., 1500.], [1500., 6000.], [8000., 1800.], [1600., 8000.]])[:len(targets)]
    refs = d.combination_centres(negative, primary)
    wells = []
    def well(name, values, role="sample", target=None):
        digest = write_csv(source/f"{name}.csv", values)
        result = {"well_id": name, "sample_id": name, "input": f"{name}.csv", "input_sha256": digest,
            "run_id": "run1", "role": role, "channel1": "HEX", "channel2": "FAM", "specimen_type": "synthetic plasma-like amplitude geometry",
            "partition_volume_nl": .85, "dilution_factor": 2}
        if target:
            result["target"] = target
        wells.append(result)
    well("sample", cloud(refs))
    if controls:
        well("neg", cloud([negative], count=100), "negative_control")
        for i, target in enumerate(targets):
            well("pos"+str(i), cloud([negative, primary[i]], count=100), "single_positive_control", target)
    payload = {"version": 1, "method_id": d.METHOD_ID, "molecular_material": "DNA", "representation": "two_channel_droplet_amplitudes",
        "platform": "Bio-Rad QX200", "assay_protocol": "synthetic numerical algorithm fixture, not a validated PCR assay",
        "source_kind": "synthetic_fixture", "targets": targets, "wells": wells}
    path = source/"droplets.json"
    path.write_text(json.dumps(payload))
    return path, payload


def review_fixture(classification, *, default="exclude", overrides=(), revision=1, previous=None):
    return d.DropletReview(version=1, method_id=d.METHOD_ID,
        classification_sha256=classification["classification_sha256"], reviewer="Numerical fixture reviewer",
        reviewed_at=datetime(2026,10,3,tzinfo=timezone.utc), revision=revision, previous_review_sha256=previous,
        label_evidence="Explicit test expert annotation; does not establish actual clinical control evidence.",
        default_decision=default, excluded_partition_policy="exclude_from_quantitative_denominator", overrides=overrides)


def simple_classification(tmp_path, targets=("A", "B"), masks=(0,1,2,3), statuses=None, controls=False):
    path, payload = manifest_fixture(tmp_path, controls=controls, targets=targets)
    well = payload["wells"][0]
    result = {"version":1, "method_id":d.METHOD_ID, "implementation_version":1, "targets":list(targets),
        "calibration":{"ready":controls, "reason":"No actual controls supplied."},
        "wells":[{"well":well,"events":[{"event_id":i+1,"amplitude":[1000.,1000.],"suggested_mask":m,
            "status":(statuses or ["unresolved"]*len(masks))[i]} for i,m in enumerate(masks)]}]}
    result["classification_sha256"] = d._digest(result)
    return result


def test_full_member_heat_kernel_oracle_and_density_preservation():
    points = np.array([[0.,0.],[0.,0.],[1.,0.]])
    graph = d.community_conductance(points, np.array([0,0,1]), 1, max_kernel_pairs=9)
    expected = np.array([[0.,2*np.exp(-.5)],[2*np.exp(-.5),0.]])
    np.testing.assert_allclose(graph, expected, atol=1e-14)
    degree = expected.sum(axis=1)
    np.testing.assert_allclose(d.normalized_adjacency(graph), expected/np.sqrt(degree[:,None]*degree[None,:]), atol=1e-14)
    assert np.linalg.eigvalsh(d.normalized_adjacency(graph))[-1] == pytest.approx(1, abs=1e-14)
    with_self = d.community_conductance(points, np.array([0,0,1]), 1, max_kernel_pairs=9, include_self=True)
    np.testing.assert_allclose(with_self, [[4,2*np.exp(-.5)],[2*np.exp(-.5),1]], atol=1e-14)


def test_conductance_budget_stops_before_representative_approximation():
    with pytest.raises(ValueError, match="budget"):
        d.community_conductance(np.ones((10,2)), np.zeros(10,dtype=int), 1, max_kernel_pairs=99)
    for graph in [np.array([[0.,0.],[0.,0.]]), np.array([[1.,2.],[0.,1.]]), np.array([[1.,-1.],[-1.,1.]])]:
        with pytest.raises(ValueError):
            d.normalized_adjacency(graph)


def test_faithful_sampling_preserves_every_actual_event_and_seed():
    x = np.array([[0.,0.],[0.,0.],[.1,0.],[5.,0.],[5.1,0.]])
    labels, representatives = d.faithful_communities(x, .25, 17)
    other, reps = d.faithful_communities(x, .25, 17)
    np.testing.assert_array_equal(labels, other)
    np.testing.assert_array_equal(representatives, reps)
    assert len(representatives) == 2
    assert labels[0] == labels[1] == labels[2] != labels[3] == labels[4]
    with pytest.raises(ValueError):
        d.faithful_communities(x, 0, 0)


def test_spectral_component_merging_uses_between_within_conductance():
    labels = np.array([0,1,2])
    graph = np.array([[10.,9.,.1],[9.,10.,.1],[.1,.1,2.]])
    merged = d._merge_spectral(labels, graph, .88)
    assert merged[0] == merged[1] != merged[2]
    assert len(np.unique(d._merge_spectral(labels, graph, .95))) == 3


def test_microcluster_covariance_shrinkage_hand_reference():
    x = np.array([[0.,0.],[2.,0.],[0.,4.],[2.,4.]])
    centres, covariance, weights = d.smooth_microcluster_covariances(x, np.array([0,0,1,1]), .5,.3)
    np.testing.assert_allclose(centres, [[1,0],[1,4]])
    # K2, n_k2 -> lambda=.5; S_k diag(1,0), S0 diag(4/6,16/6).
    expected = np.diag([.25+.15*4/6, .15*16/6])*np.sqrt(2)+np.eye(2)*1e-10
    np.testing.assert_allclose(covariance, [expected,expected], atol=1e-14)
    np.testing.assert_allclose(weights, [.5,.5])


def test_gaussian_kernel_gradient_finite_difference_not_em_classes():
    centres=np.array([[0.,0.],[2.,1.]])
    covariance=np.array([np.eye(2),np.diag([2.,.5])])
    weights=np.array([.4,.6]); point=np.array([.3,.8])
    _, gradient=d.gaussian_density(point,centres,covariance,weights)
    numerical=[]
    for axis in range(2):
        shift=np.eye(2)[axis]*1e-6
        numerical.append((d.gaussian_density(point+shift,centres,covariance,weights)[0]-d.gaussian_density(point-shift,centres,covariance,weights)[0])/2e-6)
    np.testing.assert_allclose(gradient,numerical,atol=1e-9)


@pytest.mark.parametrize("function", [d.sequential_density,d.faithful_spectral,d.microcluster_density_modes])
def test_three_independent_families_resolve_known_double_positive_geometry(function):
    centres=np.array([[1000,1000],[6000,1500],[1500,6000],[6500,6500]])
    points=cloud(centres)
    partition=function(points)
    assert len(partition.centres)==4
    assert sorted(np.bincount(partition.labels).tolist())==[80]*4
    truth=np.repeat(np.arange(4),80)
    assert d.adjusted_rand(partition.labels,truth)==1
    if function is d.sequential_density:
        assert len(partition.diagnostics['gates'])==3
    if function is d.faithful_spectral:
        assert partition.diagnostics['kernel_pairs']==len(points)**2
    if function is d.microcluster_density_modes:
        assert partition.diagnostics['microclusters']>4
        assert max(partition.diagnostics['gradient_norms'])<.001


@pytest.mark.parametrize("function", [d.sequential_density,d.faithful_spectral,d.microcluster_density_modes])
def test_no_positive_constant_population_is_retained_without_fake_clusters(function):
    result=function(np.full((40,2),1000.))
    assert len(result.centres)==1
    np.testing.assert_array_equal(result.labels,np.zeros(40))


def test_partition_euclidean_label_permutation_and_ari_exact_references():
    a=np.array([0,0,1,1]); b=np.array([5,5,8,8]); c=np.array([0,1,0,1])
    assert d.partition_euclidean(a,b)==0
    assert d.partition_euclidean(a,c)==2
    assert d.adjusted_rand(a,b)==1
    assert d.adjusted_rand(a,c)==pytest.approx(-.5)
    with pytest.raises(ValueError): d.adjusted_rand(np.array([]),np.array([]))


def test_ensemble_selects_existing_euclidean_medoid_and_retains_ari():
    labels=[np.array([0,0,1,1,2,2]),np.array([0,0,1,1,2,2]),np.array([0,1,0,1,2,2])]
    partitions=[d.Partition(f,p,np.zeros((3,2)),{}) for f,p in zip(d.FAMILIES,labels)]
    chosen,diagnostic=d.ensemble_medoid(partitions)
    assert chosen is partitions[0]
    assert diagnostic['tie_policy']=='First declared family'
    assert diagnostic['mean_pairwise_adjusted_rand']<1
    with pytest.raises(ValueError,match='three'): d.ensemble_medoid(partitions[:1])


def test_segment_projection_clamps_endpoints_and_exact_distance():
    distances,fractions=d.segment_geometry(np.array([[-1.,0.],[.5,.2],[2.,0.]]),np.array([0.,0.]),np.array([1.,0.]))
    np.testing.assert_allclose(distances,[1,.2,1]); np.testing.assert_allclose(fractions,[0,.5,1])
    with pytest.raises(ValueError): d.segment_geometry(np.ones((2,2)),np.zeros(2),np.zeros(2))


def test_rain_endpoint_ratio_differs_from_offline_projection_at_lower_cut():
    points=np.array([[2.,2.]])
    _,projection=d.segment_geometry(points,np.zeros(2),np.array([10.,0.]))
    endpoint=d.endpoint_distance_fraction(points,np.zeros(2),np.array([10.,0.]))
    assert projection[0]==.2
    assert endpoint[0]==pytest.approx(np.sqrt(8)/(np.sqrt(8)+np.sqrt(68)),abs=1e-14)
    assert endpoint[0]>.2  # Original endpoint rule chooses the upper population.


def test_regression_knee_has_explicit_original_minimum_fragment_rule():
    eigenvalues=np.r_[np.ones(4),np.linspace(.7,-.2,28)]
    k,diagnostic=d.regression_knee(eigenvalues,16)
    assert k==15 and diagnostic['split_index_one_based']==4
    assert diagnostic['absolute_residual_score']<1e-12


@pytest.mark.parametrize("targets", [1,2,3,4])
def test_one_to_four_nonorthogonal_combination_centres_have_literal_vector_oracle(targets):
    neg=np.array([100.,200.]); primary=neg+np.array([[1600,1600],[500,1500],[900,100],[100,3100]])[:targets]
    actual=d.combination_centres(neg,primary)
    assert len(actual)==2**targets
    np.testing.assert_array_equal(actual[-1],neg+(primary-neg).sum(axis=0))
    for mask in range(2**targets):
        expected=neg.copy()
        for i in range(targets):
            if mask & (1<<i): expected+=primary[i]-neg
        np.testing.assert_array_equal(actual[mask],expected)


def test_four_target_sixteen_populations_run_all_families():
    neg=np.array([1000.,1000.]); primary=neg+np.array([[2000,300],[500,1600],[7000,800],[600,7000]])
    refs=d.combination_centres(neg,primary)
    points=cloud(refs,count=256,noise=12)
    results=[function(points) for function in [d.sequential_density,d.faithful_spectral,d.microcluster_density_modes]]
    truth=np.repeat(np.arange(16),256)
    for result in results:
        assert len(result.centres)==16, result.family
        assert d.adjusted_rand(result.labels,truth)==1, result.family
        assigned=d.assign_targets(points,result,refs,d.ClusteringParameters())
        assert assigned['absent_combinations']==[]
        assert np.mean(assigned['labels']==truth)>.98
    medoid,agreement=d.ensemble_medoid(results)
    assert agreement['mean_pairwise_adjusted_rand']==1


def test_rain_is_preserved_and_incompatible_crossing_vectors_are_ambiguous():
    neg=np.array([100.,100.]); primary=neg+np.array([[16.,16.],[5.,15.],[9.,1.]])
    refs=d.combination_centres(neg,primary)
    points=cloud(refs,count=30,noise=.005)
    extra=np.array([neg+[13,13],neg+[8,8],neg+[100,100]])
    points=np.vstack([points,extra]); clusters=np.r_[np.repeat(np.arange(8),30),[1,1,7]]
    partition=d._partition(points,clusters,d.FAMILIES[0],{})
    assigned=d.assign_targets(points,partition,refs,d.ClusteringParameters())
    assert assigned['status'][-3]=='ambiguous'
    assert assigned['labels'][-3]==-1
    assert assigned['status'][-2]=='rain'
    assert assigned['status'][-1]=='rejected'


def test_absent_positive_and_double_positive_combinations_not_synthesized():
    refs=np.array([[1000.,1000.],[6000.,1500.],[1500.,6000.],[6500.,6500.]])
    points=cloud([refs[0]],100)
    partition=d._partition(points,np.zeros(len(points)),d.FAMILIES[0],{})
    result=d.assign_targets(points,partition,refs,d.ClusteringParameters())
    assert result['absent_combinations']==[1,2,3]
    assert np.all(result['labels']==0)


def test_controls_require_explicit_roles_and_allow_crosstalk(tmp_path):
    path,payload=manifest_fixture(tmp_path)
    spec=d.ClusteringManifest.model_validate(payload)
    data={w.well_id:d.read_amplitudes(path.parent/w.input) for w in spec.wells}
    calibration=d.calibrate_controls(data,spec)
    assert calibration['ready']
    primary=np.array(calibration['primary_centres'])
    assert primary[0,1]>1200 and primary[1,0]>1200  # mixed-channel single positives
    assert d.calibrate_controls(data,spec.model_copy(update={'wells':(spec.wells[0],)}))['ready'] is False


def test_overlapping_single_control_targets_remain_unidentified(tmp_path):
    path,payload=manifest_fixture(tmp_path)
    spec=d.ClusteringManifest.model_validate(payload)
    data={w.well_id:d.read_amplitudes(path.parent/w.input) for w in spec.wells}
    data['pos1']=data['pos0'].copy()
    result=d.calibrate_controls(data,spec)
    assert not result['ready'] and 'overlap' in result['reason']


def test_channel_swap_metadata_and_duplicate_target_roles_are_not_inferred(tmp_path):
    _,payload=manifest_fixture(tmp_path)
    payload['wells'][-1]['channel1']='FAM'; payload['wells'][-1]['channel2']='HEX'
    with pytest.raises(ValueError,match='ordered'): d.ClusteringManifest.model_validate(payload)
    payload['wells'][-1]['channel1']='HEX'; payload['wells'][-1]['channel2']='FAM'
    payload['targets']=['A','A']
    with pytest.raises(ValueError,match='unique'): d.ClusteringManifest.model_validate(payload)


@pytest.mark.parametrize("text", ['Ch2 Amplitude,Ch1 Amplitude\n1,2\n2,3\n3,4\n',
    'Ch1 Amplitude,Ch2 Amplitude\n1,NaN\n2,3\n3,4\n',
    'Ch1 Amplitude,Ch2 Amplitude\n1,2\n2,3,4\n3,4\n',
    'Ch1 Amplitude,Ch2 Amplitude\n-1,2\n2,3\n3,4\n',
    'Ch1 Amplitude,Ch2 Amplitude\n1,2\n2,\n3,4\n'])
def test_unverified_format_nonfinite_negative_incomplete_inputs_are_rejected(tmp_path,text):
    path=tmp_path/'bad.csv'; path.write_text(text)
    with pytest.raises(ValueError): d.read_amplitudes(path)


def test_human_annotation_can_count_independently_of_unresolved_auto_labels(tmp_path):
    classification=simple_classification(tmp_path)
    changes=[d.EventReview(well_id='sample',event_id=i+1,decision='accept',targets=tuple(t for j,t in enumerate(['A','B']) if mask & (1<<j)),reason='Known numerical truth manually reviewed') for i,mask in enumerate([0,1,2,3])]
    review=review_fixture(classification,overrides=changes)
    rows,lineage=d.reviewed_counts(classification,review)
    assert [r['positive_partitions'] for r in rows]==[2,2]
    assert [r['total_partitions'] for r in rows]==[4,4]
    assert lineage['sample']['control_uncertainty']
    assert all(x['initial_status']=='unresolved' and x['basis']=='explicit_manual_decision' for x in lineage['sample']['decisions'])


def test_four_target_manual_combinations_have_independent_per_target_counts(tmp_path):
    targets=('A','B','C','D')
    classification=simple_classification(tmp_path,targets=targets,masks=tuple(range(16)))
    overrides=[d.EventReview(well_id='sample',event_id=mask+1,decision='accept',
        targets=tuple(t for bit,t in enumerate(targets) if mask & (1<<bit)),
        reason='Literal independently reviewed binary combination') for mask in range(16)]
    rows,lineage=d.reviewed_counts(classification,review_fixture(classification,overrides=overrides))
    assert len(rows)==4
    assert all(row['positive_partitions']==8 and row['total_partitions']==16 for row in rows)
    assert lineage['sample']['accepted']==16 and lineage['sample']['excluded']==0
    assert lineage['sample']['decisions'][15]['targets']==list(targets)


def test_rain_ambiguity_rejection_not_silently_accepted_by_default(tmp_path):
    classification=simple_classification(tmp_path,controls=True,statuses=['core','rain','ambiguous','rejected'])
    review=review_fixture(classification,default='accept_core_suggestions')
    rows,lineage=d.reviewed_counts(classification,review)
    assert all(r['total_partitions']==1 and r['positive_partitions']==0 for r in rows)
    assert lineage['sample']['excluded']==3


def test_review_tampered_classification_or_unknown_events_rejected(tmp_path):
    classification=simple_classification(tmp_path)
    review=review_fixture(classification)
    classification['wells'][0]['events'][0]['suggested_mask']=3
    with pytest.raises(ValueError,match='hash'): d.reviewed_counts(classification,review)
    classification['classification_sha256']=d._digest({k:v for k,v in classification.items() if k!='classification_sha256'})
    review=review_fixture(classification,overrides=[d.EventReview(well_id='missing',event_id=1,decision='accept',reason='fixture')])
    with pytest.raises(ValueError): d.reviewed_counts(classification,review)


def test_review_no_accepted_partitions_missing_volume_and_unauthorized_handoff(tmp_path):
    classification=simple_classification(tmp_path)
    with pytest.raises(ValueError,match='No human'): d.reviewed_counts(classification,review_fixture(classification))
    classification['wells'][0]['well']['partition_volume_nl']=None
    classification['classification_sha256']=d._digest({k:v for k,v in classification.items() if k!='classification_sha256'})
    review=review_fixture(classification,overrides=[d.EventReview(well_id='sample',event_id=1,decision='accept',reason='fixture negative')])
    with pytest.raises(ValueError,match='volume'): d.reviewed_counts(classification,review)
    with pytest.raises(PermissionError,match='human'): d.apply_ddpcr_review('missing','missing',tmp_path/'out')


def test_review_timestamp_revision_and_duplicate_decisions_are_explicit(tmp_path):
    classification=simple_classification(tmp_path)
    payload=review_fixture(classification).model_dump(mode='json')
    payload['reviewed_at']='2026-10-03T00:00:00'
    with pytest.raises(ValueError,match='timezone'): d.DropletReview.model_validate(payload)
    payload['reviewed_at']='2026-10-03T00:00:00Z'; payload['revision']=2
    with pytest.raises(ValueError,match='prior'): d.DropletReview.model_validate(payload)
    payload['revision']=1
    payload['overrides']=[{'well_id':'sample','event_id':1,'decision':'exclude','reason':'fixture'}]*2
    with pytest.raises(ValueError,match='one explicit'): d.DropletReview.model_validate(payload)


def test_actual_review_count_handoff_existing_poisson_with_zero_and_saturated(tmp_path):
    from liquidbiopsy_agent.analysis.assay_tables import run_assay_table
    classification=simple_classification(tmp_path,targets=('A','B'),masks=(0,1,2,3))
    changes=[d.EventReview(well_id='sample',event_id=i+1,decision='accept',targets=('A',),reason='All accepted partitions A positive, B absent') for i in range(4)]
    review=review_fixture(classification,overrides=changes)
    inputs=tmp_path/'review-input'; inputs.mkdir()
    (inputs/'classification.json').write_text(json.dumps(classification))
    (inputs/'review-input.json').write_text(review.model_dump_json())
    reviewed=tmp_path/'reviewed'
    d.apply_ddpcr_review(inputs/'classification.json',inputs/'review-input.json',reviewed,human_review_confirmed=True)
    assay=reviewed/'assay.json'
    assay.write_text(json.dumps({'version':1,'assay':'digital-pcr','table':'reviewed_partitions.csv','value_kind':'partitions','units':'counts; explicitly recorded0.85nL partitions, dilution2','synthetic':True}))
    run_assay_table(assay,tmp_path/'quantitative')
    quantified=pd.read_csv(tmp_path/'quantitative'/'quantification.csv')
    assert pd.isna(quantified.loc[0,'estimate']) and 'saturated' in quantified.loc[0,'qc_flag']
    assert quantified.loc[1,'estimate']==0 and quantified.loc[1,'upper_95']>0
    assert 'No detection threshold or clinical status' in (tmp_path/'quantitative'/'report.md').read_text()


def test_review_versions_preserve_initial_labels_and_prior_hashes(tmp_path):
    classification=simple_classification(tmp_path)
    source=tmp_path/'review-source'; source.mkdir()
    classpath=source/'classification.json'; classpath.write_text(json.dumps(classification)); original=classpath.read_bytes()
    first=review_fixture(classification,overrides=[d.EventReview(well_id='sample',event_id=1,decision='accept',reason='Manual empty droplet')])
    reviewpath=source/'first.json'; reviewpath.write_text(first.model_dump_json())
    a=d.apply_ddpcr_review(classpath,reviewpath,tmp_path/'first-output',human_review_confirmed=True)
    second=review_fixture(classification,overrides=[d.EventReview(well_id='sample',event_id=1,decision='accept',targets=('A',),reason='Human correction: A positive')],revision=2,previous=a['review_sha256'])
    secondpath=source/'second.json'; secondpath.write_text(second.model_dump_json())
    b=d.apply_ddpcr_review(classpath,secondpath,tmp_path/'second-output',human_review_confirmed=True,previous_review_path=tmp_path/'first-output'/'review.json')
    assert a['review_sha256']!=b['review_sha256'] and classpath.read_bytes()==original
    assert json.loads((tmp_path/'first-output'/'review.json').read_text())['counts'][0]['positive_partitions']==0
    assert json.loads((tmp_path/'second-output'/'review.json').read_text())['counts'][0]['positive_partitions']==1
    with pytest.raises(FileExistsError): d.apply_ddpcr_review(classpath,reviewpath,tmp_path/'first-output',human_review_confirmed=True)


def test_end_to_end_candidates_have_real_plots_all_families_and_no_unreviewed_counts(tmp_path):
    path,payload=manifest_fixture(tmp_path)
    events=[]
    result=d.run_ddpcr_clustering(path,tmp_path/'candidate',progress_callback=events.append)
    stored=json.loads((tmp_path/'candidate'/'classification.json').read_text())
    assert result['controls_ready'] and result['review_state']=='human_review_required'
    assert result['input_well_count'] == len(payload['wells'])
    assert result['sample_well_count'] == result['well_count'] == 1
    assert result['control_well_count'] == len(payload['wells']) - 1
    assert {a['family'] for a in stored['wells'][0]['algorithms']}==set(d.FAMILIES)
    assert stored['wells'][0]['status_counts']['core']>=300
    assert stored['classification_sha256']==d._digest({k:v for k,v in stored.items() if k!='classification_sha256'})
    assert (tmp_path/'candidate'/stored['wells'][0]['plot']).stat().st_size>10000
    assert not (tmp_path/'candidate'/'reviewed_partitions.csv').exists()
    assert [e['stage'] for e in events]==['droplet_preflight','droplet_density','droplet_spectral','droplet_density_modes','droplet_publish']
    with pytest.raises(FileExistsError): d.run_ddpcr_clustering(path,tmp_path/'candidate')


@pytest.mark.parametrize('targets',[('A',),('A','B','C'),('A','B','C','D')])
def test_full_manifest_control_calibration_all_one_to_four_target_branches(tmp_path,targets):
    path,_=manifest_fixture(tmp_path,targets=targets)
    result=d.run_ddpcr_clustering(path,tmp_path/'candidate')
    stored=json.loads((tmp_path/'candidate'/'classification.json').read_text())
    assert result['controls_ready']
    assert stored['targets']==list(targets)
    assert len(stored['calibration']['combination_centres'])==2**len(targets)
    assert stored['platform']=='Bio-Rad QX200'
    assert stored['representation']=='two_channel_droplet_amplitudes'
    assert {a['family'] for a in stored['wells'][0]['algorithms']}==set(d.FAMILIES)
    assert stored['wells'][0]['all_events']==80*2**len(targets)
    assert all(e['status'] in {'core','rain','ambiguous','rejected'} for e in stored['wells'][0]['events'])
    assert not (tmp_path/'candidate'/'reviewed_partitions.csv').exists()


def test_missing_controls_actual_clustering_keeps_unknown_patient_and_target_status(tmp_path):
    path,payload=manifest_fixture(tmp_path,controls=False)
    d.run_ddpcr_clustering(path,tmp_path/'candidate')
    stored=json.loads((tmp_path/'candidate'/'classification.json').read_text())
    assert not stored['calibration']['ready'] and stored['wells'][0]['well']['patient_id'] is None
    assert stored['wells'][0]['status_counts']['unresolved']==320
    assert all(e['suggested_mask']==-1 for e in stored['wells'][0]['events'])


def test_input_hash_mutation_output_source_and_cancellation_publish_nothing(tmp_path):
    path,_=manifest_fixture(tmp_path)
    with pytest.raises(ValueError,match='source directories'): d.run_ddpcr_clustering(path,path.parent/'out')
    event=threading.Event(); event.set()
    with pytest.raises(InterruptedError): d.run_ddpcr_clustering(path,tmp_path/'cancelled',cancel_event=event)
    assert not (tmp_path/'cancelled').exists()
    def mutate(progress):
        if progress['stage']=='droplet_publish':
            with (path.parent/'sample.csv').open('a') as stream: stream.write('1,2\n')
    with pytest.raises(ValueError,match='changed'): d.run_ddpcr_clustering(path,tmp_path/'changed',progress_callback=mutate)
    assert not (tmp_path/'changed').exists() and not list(tmp_path.glob('.changed.staging-*'))
    with pytest.raises(ValueError,match='SHA256'): d.run_ddpcr_clustering(path,tmp_path/'stale')


def test_predefined_poisson_point_reference_and_double_positive_counts(tmp_path):
    classification=simple_classification(tmp_path)
    changes=[d.EventReview(well_id='sample',event_id=i+1,decision='accept',targets=tuple(t for j,t in enumerate(['A','B']) if mask & (1<<j)),reason='Synthetic known combination') for i,mask in enumerate([0,1,2,3])]
    rows,_=d.reviewed_counts(classification,review_fixture(classification,overrides=changes))
    for row in rows:
        assert row['positive_partitions']==2 and row['total_partitions']==4
        estimate=-np.log1p(-row['positive_partitions']/row['total_partitions'])*1000/row['partition_volume_nl']*row['dilution_factor']
        assert estimate==pytest.approx(np.log(2)*1000/.85*2,abs=1e-12)
