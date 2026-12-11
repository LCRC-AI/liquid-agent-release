"""Complete declared visits survive the real numeric-analysis/report path."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import threading

import pandas as pd
import pytest
from matplotlib.figure import Figure

from liquidbiopsy_agent.analysis.cfdna_raw_signal_analysis import analyze_cfdna_raw_longitudinal_vaf
from liquidbiopsy_agent.agent import privacy


CANARY = 'PRIVATE_RAW_ANALYSIS_VISIT_CANARY_2039'
VISITS = '''sample_id,patient_id,timepoint,visit_status,qc_status,assay_version,detection_threshold,treatment
001,0007,0,collected,pass,A,0.001,
002,0007,7,collected,pass,A,0.001,
003,0007,14,not_collected,,A,0.001,
004,0007,21,collected,failed,A,0.001,
005,0007,28,collected,pass,B,0.001,
006,0007,35,collected,pass,B,0.002,
'''
VARIANTS = '''sample_id,patient_id,gene,vaf
001,0007,DEMO_GENE,0.2
002,0007,DEMO_GENE,0
004,0007,DEMO_GENE,0.4
005,0007,DEMO_GENE,0.1
006,0007,DEMO_GENE,0.08
'''


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for key, directory in [('LIQUIDBIOPSY_CONFIG_DIR','config'),('LIQUID_BIOPSY_DATA_ROOT','data'),
        ('LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT','outputs'),('LIQUID_BIOPSY_TASK_STATE_ROOT','state'),
        ('LIQUID_BIOPSY_SKILLS_ROOT','skills'),('LIQUID_AGENT_USER_MEMORY_ROOT','memory'),('MPLCONFIGDIR','mpl')]:
        monkeypatch.setenv(key,str(tmp_path/directory))
    monkeypatch.setenv('LIQUIDBIOPSY_LLM_PROVIDER','none')
    for key in ['OPENAI_API_KEY','GEMINI_API_KEY','GOOGLE_API_KEY','ANTHROPIC_API_KEY','LIQUIDBIOPSY_LLM_API_KEY','LIQUID_AGENT_INHERITED_OPENAI_API_KEY']:
        monkeypatch.setenv(key,'')


@pytest.fixture(scope='module')
def builder():
    path=Path(__file__).resolve().parents[1]/'scripts/upgrade_live_skill_fixtures.py'
    spec=importlib.util.spec_from_file_location('raw_longitudinal_original_fixtures',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def _source_hashes(source):
    return {str(p.relative_to(source)):hashlib.sha256(p.read_bytes()).hexdigest() for p in source.rglob('*') if p.is_file()}


def _run(tmp_path, visits=VISITS, variants=VARIANTS, **options):
    source=tmp_path/'data/source';source.mkdir(parents=True,exist_ok=True)
    time=source/'visits.csv';table=source/'variants.csv'
    time.write_text(visits);table.write_text(variants)
    before=_source_hashes(source)
    result=analyze_cfdna_raw_longitudinal_vaf(variant_input=table,sample_time_table=time,
        output_dir=tmp_path/'outputs/raw',**options)
    assert _source_hashes(source)==before
    return result


def _paths(result):
    return [Path(result[k]) for k in ('summary_csv','vaf_rows_csv','availability_audit_json','sample_summary_csv','patient_summary_csv')]


def test_all_six_visits_zero_qc_original_numbers_and_legacy_paths_survive_without_figure(tmp_path,monkeypatch):
    monkeypatch.setattr(Figure,'savefig',lambda *_a,**_kw:pytest.fail('Numeric timeline created an unwanted figure'))
    result=_run(tmp_path,visits=VISITS.replace('001,0007,0,collected,pass,A,0.001,','001,0007,0,collected,pass,A,0.001,'+CANARY))
    visits=pd.read_csv(result['summary_csv'],dtype={'sample_id':str,'patient_id':str})
    assert visits.sample_id.tolist()==['001','002','003','004','005','006']
    assert visits.patient_id.unique().tolist()==['0007']
    assert visits.availability.tolist()==['observed','observed','not_collected','qc_failed','observed','observed']
    assert visits.loc[1,'median_vaf']==0 and visits.loc[1,'measured_median_vaf']==0
    assert pd.isna(visits.loc[2,'median_vaf']) and pd.isna(visits.loc[2,'measured_median_vaf'])
    assert pd.isna(visits.loc[3,'median_vaf']) and visits.loc[3,'measured_median_vaf']==.4
    assert visits.assay_transition.tolist()==[False,False,False,False,True,True]
    assert visits.segment_id.iloc[0]==visits.segment_id.iloc[1]
    assert visits.segment_id.iloc[4]!=visits.segment_id.iloc[5]
    assert Path(result['sample_summary_csv']).name=='cfdna_raw_variants__longitudinal_sample_summary.csv'
    assert Path(result['sample_summary_csv']).read_bytes()==Path(result['summary_csv']).read_bytes()
    patient=pd.read_csv(result['patient_summary_csv']);assert patient.n_timepoints.iloc[0]==6
    assert patient.n_observed_timepoints.iloc[0]==4 and pd.isna(patient.delta_median_vaf.iloc[0])
    assert patient.delta_evaluability.iloc[0]=='withheld_unavailable_visit_or_assay_change'
    assert result['samples']==6 and result['n_observed_visits']==4 and result['patients_with_comparable_endpoint_delta']==0
    assert not list(Path(result['summary_csv']).parent.rglob('*.png'))
    paths=_paths(result)
    for path in paths:
        safe=privacy.summarize_artifact(path,registered_artifacts=paths)
        assert safe['summary_available'] and safe['summary']['n_declared_visits']==6
        assert safe['summary']['availability_counts']=={'not_collected':1,'observed':4,'qc_failed':1}
        assert safe['summary']['assay_or_threshold_change_visits']==2
        wire=json.dumps(safe)
        assert CANARY not in wire and '0007' not in wire and 'measured_median_vaf' not in wire and str(path) not in wire


def test_analysis_and_frozen_trajectory_share_complete_tables_and_availability(tmp_path):
    from liquidbiopsy_agent.visualization.cfdna_raw_signal_suite import plot_longitudinal_vaf_trajectory
    numeric=_run(tmp_path)
    graphical=plot_longitudinal_vaf_trajectory(variant_input=tmp_path/'data/source/variants.csv',
        sample_time_table=tmp_path/'data/source/visits.csv',output_dir=tmp_path/'outputs/independent_plot_comparison')
    assert Path(numeric['summary_csv']).read_bytes()==Path(graphical['summary_csv']).read_bytes()
    assert Path(numeric['vaf_rows_csv']).read_bytes()==Path(graphical['vaf_rows_csv']).read_bytes()
    numeric_audit=json.loads(Path(numeric['availability_audit_json']).read_text())
    graphical_audit=json.loads(Path(graphical['availability_audit_json']).read_text())
    for key in ['time_mode','n_declared_visits','n_observed_visits','availability_counts','optional_metadata_columns']:
        assert numeric_audit[key]==graphical_audit[key]


@pytest.mark.parametrize('change',['none','missing','qc_failed','assay_version','threshold','unknown_assay','missing_assay','unknown_threshold'])
def test_endpoint_deltas_require_reported_continuous_assay_comparability(tmp_path,change):
    visits='sample_id,patient_id,timepoint,visit_status,qc_status,assay_version,detection_threshold\n001,0007,0,collected,pass,A,0.001\n002,0007,7,collected,pass,A,0.001\n'
    variants='sample_id,patient_id,vaf\n001,0007,0.2\n002,0007,0.1\n'
    if change=='missing':visits=visits.replace('002,0007,7,collected,pass','002,0007,7,not_collected,pass')
    elif change=='qc_failed':visits=visits.replace('002,0007,7,collected,pass','002,0007,7,collected,failed')
    elif change=='assay_version':visits=visits.replace('7,collected,pass,A','7,collected,pass,B')
    elif change=='threshold':visits=visits.replace('7,collected,pass,A,0.001','7,collected,pass,A,0.002')
    elif change=='unknown_assay':visits=visits.replace(',A,',',unknown,')
    elif change=='missing_assay':visits=visits.replace(',A,',',,')
    elif change=='unknown_threshold':visits=visits.replace('0.001','unknown')
    result=_run(tmp_path,visits,variants);patient=pd.read_csv(result['patient_summary_csv'])
    if change=='none':
        assert patient.delta_median_vaf.iloc[0]==pytest.approx(-.1)
        assert patient.delta_evaluability.iloc[0]=='same_continuous_assay_segment'
    else:
        assert pd.isna(patient.delta_median_vaf.iloc[0]) and pd.isna(patient.delta_max_vaf.iloc[0])
        assert patient.delta_evaluability.iloc[0].startswith('withheld_')


@pytest.mark.parametrize('mutation',['duplicate_sample','duplicate_time','unknown_patient','no_patient','nonfinite_time','mixed_time','ambiguous_date','foreign_variant_sample','conflicting_patient','conflicting_time','one_visit','no_usable_observed'])
def test_invalid_declarations_never_invent_patients_times_or_usable_visits(tmp_path,mutation):
    visits=VISITS;variants=VARIANTS
    if mutation=='duplicate_sample':visits=visits.replace('002,0007,7','001,0007,7')
    elif mutation=='duplicate_time':visits=visits.replace('002,0007,7','002,0007,0')
    elif mutation=='unknown_patient':visits=visits.replace('0007','unknown')
    elif mutation=='no_patient':visits=visits.replace('patient_id','missing_patient_column')
    elif mutation=='nonfinite_time':visits=visits.replace('002,0007,7','002,0007,inf')
    elif mutation=='mixed_time':visits=visits.replace('002,0007,7','002,0007,week_one')
    elif mutation=='ambiguous_date':visits=visits.replace('001,0007,0','001,0007,03/04/2026')
    elif mutation=='foreign_variant_sample':variants=variants.replace('001,0007','999,0007')
    elif mutation=='conflicting_patient':variants=variants.replace('001,0007','001,OTHER_PATIENT')
    elif mutation=='conflicting_time':variants=variants.replace('gene,vaf','timepoint,vaf').replace('DEMO_GENE','999')
    elif mutation=='one_visit':
        visits='\n'.join(VISITS.splitlines()[:2])+'\n';variants='\n'.join(VARIANTS.splitlines()[:2])+'\n'
    elif mutation=='no_usable_observed':visits=visits.replace(',pass,',',failed,')
    with pytest.raises(ValueError):_run(tmp_path,visits,variants)


@pytest.mark.parametrize('mode,times',[('categorical',['baseline','late','follow_up','missed','change','final']),
    ('date',['2026-01-01','2026-01-08','2026-01-15','2026-01-22','2026-01-29','2026-02-05'])])
def test_explicit_date_or_recorded_category_order_is_retained(tmp_path,mode,times):
    lines=VISITS.splitlines()
    for index in range(1,len(lines)):
        fields=lines[index].split(',');fields[2]=times[index-1];lines[index]=','.join(fields)
    result=_run(tmp_path,'\n'.join(lines)+'\n');df=pd.read_csv(result['summary_csv'],dtype=str)
    assert df.time_label.tolist()==times and result['time_mode']==mode


@pytest.mark.parametrize('value,status',[('-0.1','invalid_vaf'),('1.2','invalid_vaf'),('nan','invalid_vaf'),('','missing_vaf')])
def test_missing_nonfinite_negative_and_out_of_range_values_are_not_zero(tmp_path,value,status):
    result=_run(tmp_path,variants=VARIANTS.replace('DEMO_GENE,0.2','DEMO_GENE,'+value))
    visits=pd.read_csv(result['summary_csv'],dtype={'sample_id':str})
    first=visits.loc[visits.sample_id.eq('001')].iloc[0]
    assert first.availability=='no_usable_vaf' and pd.isna(first.median_vaf) and pd.isna(first.measured_median_vaf)
    rows=pd.read_csv(result['vaf_rows_csv'],dtype={'sample_id':str})
    assert rows.loc[rows.sample_id.eq('001'),'vaf_row_status'].iloc[0]==status
    assert visits.loc[visits.sample_id.eq('002'),'median_vaf'].iloc[0]==0


@pytest.mark.parametrize('missing',['audit','canonical','requested'])
def test_legacy_artifact_semantics_requires_current_registered_canonical_proof(tmp_path,missing):
    result=_run(tmp_path);paths=_paths(result);legacy=Path(result['sample_summary_csv'])
    omit={'audit':Path(result['availability_audit_json']),'canonical':Path(result['summary_csv']),'requested':legacy}[missing]
    safe=privacy.summarize_artifact(legacy,registered_artifacts=[p for p in paths if p!=omit])
    assert not safe['summary_available'] and 'summary' not in safe and safe['records_disclosed'] is False


def test_actual_unchanged_s04_attachment_numeric_task_registered_read_report_and_restart(tmp_path,builder,monkeypatch,request):
    from liquidbiopsy_agent.agent.conversations import conversation_scope
    from liquidbiopsy_agent.agent.langgraph_runtime import LiquidAgentGraphRuntime
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.shell import ShellState
    source=tmp_path/'data/s04';builder.build({'id':'upgrade-s04-longitudinal-missing-and-assay-change'},source,Path(__file__).resolve().parents[1])
    assert set(p.name for p in source.iterdir())=={'patient_timeline.csv','variants.csv','fixture_declarations.json'}
    before=_source_hashes(source)
    monkeypatch.setattr(Figure,'savefig',lambda *_a,**_kw:pytest.fail('Numeric task produced an unauthorized figure'))
    graph=LiquidAgentGraphRuntime(tmp_path/'state/controller.sqlite')
    request.addfinalizer(graph._connection.close)
    with conversation_scope('raw-s04-owner'):
        tool=ScientificTools(state=ShellState(active_path=str(source),llm_provider='none'),graph=graph,thread_id='raw-s04-owner',emit=lambda _:None,cancel_event=threading.Event())
        inspect=tool.call('inspect_workspace',{'goal':'Summarize this timeline for research, preserving missing visits and assay changes. Do not estimate a hazard ratio or recommend treatment.'})
        task=next(t for t in inspect['tasks'] if t['key']=='cfdna_raw_signal_analysis');assert task['ready']
        execution=tool.call('run_analysis',{'task_key':'cfdna_raw_signal_analysis','source_index':0,'goal':'Descriptive numeric timeline; no treatment or survival inference.'})
        assert execution['completion_status']=='completed',execution
        table=next(Path(p) for p in tool.artifacts if Path(p).name=='cfdna_raw_variants__longitudinal_sample_summary.csv')
        native=pd.read_csv(table,dtype={'sample_id':str});assert len(native)==6
        assert native.availability.value_counts().to_dict()=={'observed':4,'not_collected':1,'qc_failed':1}
        assert native.loc[native.sample_id.eq('DEMO_V3'),'median_vaf'].iloc[0]==0
        assert not any(Path(p).suffix=='.png' for p in tool.artifacts)
        safe=tool.call('read_artifact',{'path':privacy.artifact_id(table)})
        assert safe['summary']['n_declared_visits']==6 and safe['summary']['n_observed_visits']==4
        assert safe['summary']['assay_or_threshold_change_visits']==1
        assert 'DEMO_' not in json.dumps(safe) and str(source) not in json.dumps(safe)
        publication=tool.call('publish_report',{'title':'Descriptive declared research timeline',
            'findings':['Six declared visits; four observed, one reported not collected and one reported QC failure.'],
            'limitations':['Measured zero is not clinical MRD negativity; no hazard ratio or treatment advice.'],
            'artifact_ids':[privacy.artifact_id(table)]})
        report=Path(publication['report_path']);assert table.name in report.read_text()
        restarted=ScientificTools(state=tool.state,graph=None,thread_id='raw-s04-owner',emit=lambda _:None,cancel_event=threading.Event(),artifacts=tool.artifacts)
        saved=restarted.call('read_artifact',{'path':privacy.artifact_id(report)})
        assert saved['embedded_artifact_ids']==[privacy.artifact_id(table)]
        assert before==_source_hashes(source)
