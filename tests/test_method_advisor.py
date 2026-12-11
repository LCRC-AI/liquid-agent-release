from __future__ import annotations

from pathlib import Path

from liquidbiopsy_agent.agent.assistant import (
    AssistantTask,
    ResultPlanningInsights,
    _method_advice_followup_task_key,
    _method_advice_internal_followup_task_keys,
    execute_assistant_task,
    plan_assistant_tasks,
    scan_project_profile,
)
from liquidbiopsy_agent.agent.ledger import PlanLedger
from liquidbiopsy_agent.agent.result_evaluator import evaluate_project_results
from liquidbiopsy_agent.methods import recommend_liquid_biopsy_methods, write_method_advice_report
from liquidbiopsy_agent.shell import ShellState, _chat_fallback_response, _faq_question_profile


def test_method_advisor_handles_missing_optional_tools(tmp_path: Path) -> None:
    dataset = tmp_path / "demo"
    dataset.mkdir()
    (dataset / "fragments.bed").write_text("chr1\t10\t90\n", encoding="utf-8")

    advice = recommend_liquid_biopsy_methods(
        query="fragmentomics CNV methylation tools",
        input_path=dataset,
        limit=10,
    )

    keys = {method["key"] for method in advice["methods"]}
    assert "finaletoolkit_fragmentomics" in keys
    assert any(key in keys for key in {"ichorcna_tumor_fraction", "qdnaseq_shallow_wgs_cnv", "cnvkit_copy_number"})
    assert any(key in keys for key in {"qsea_cfmedip_methylation", "bismark_bisulfite_methylation"})


def test_low_pass_cnv_query_prioritizes_lpwgs_methods() -> None:
    advice = recommend_liquid_biopsy_methods(query="low-pass cfDNA WGS copy number CNV", limit=8)
    keys = [method["key"] for method in advice["methods"]]
    assert keys.index("ichorcna_tumor_fraction") < keys.index("cnvkit_copy_number")
    assert keys.index("qdnaseq_shallow_wgs_cnv") < keys.index("cnvkit_copy_number")


def test_named_fragmentomics_tools_are_prioritized() -> None:
    advice = recommend_liquid_biopsy_methods(query="cfDNAPro FinaleToolkit LBFextract fragmentomics", limit=8)
    keys = [method["key"] for method in advice["methods"]]
    assert keys[:3] == [
        "cfdnapro_fragmentomics",
        "finaletoolkit_fragmentomics",
        "lbfextract_fragmentomics",
    ]


def test_named_cnv_tools_are_prioritized() -> None:
    advice = recommend_liquid_biopsy_methods(query="WisecondorX HMMcopy low-pass CNV", limit=8)
    keys = [method["key"] for method in advice["methods"]]
    assert keys[:2] == [
        "wisecondorx_shallow_wgs_cnv",
        "hmmcopy_readcount_cnv_preprocessing",
    ]
    assert "ichorcna_tumor_fraction" in keys[:5]


def test_named_methylation_tools_are_prioritized() -> None:
    advice = recommend_liquid_biopsy_methods(query="FinaleMe cfTools cfSort methylation tissue of origin", limit=8)
    keys = [method["key"] for method in advice["methods"]]
    assert keys[:2] == [
        "cftools_methylation_deconvolution",
        "finaleme_fragmentation_methylation",
    ]
    finaleme = next(method for method in advice["methods"] if method["key"] == "finaleme_fragmentation_methylation")
    assert finaleme["availability"] in {"partial", "missing_external_tools"}


def test_new_methylation_transformer_and_deconvolution_methods_are_routed() -> None:
    transformer = recommend_liquid_biopsy_methods(query="MethylBERT read-level methylation Transformer", limit=6)
    transformer_keys = [method["key"] for method in transformer["methods"]]
    assert transformer_keys[0] == "methylbert_read_level_deconvolution"
    assert "celfeer_read_level_deconvolution" in transformer_keys

    foundation = recommend_liquid_biopsy_methods(
        query="CpGPT MethylGPT MethFormer methylation foundation model",
        limit=6,
    )
    foundation_keys = [method["key"] for method in foundation["methods"]]
    assert "cpgpt_methylation_foundation_model" in foundation_keys[:3]
    assert "methylgpt_methylome_foundation_model" in foundation_keys[:4]
    assert "methformer_methylation_transformer" in foundation_keys[:4]

    deconv = recommend_liquid_biopsy_methods(
        query="cfDecon CelFiE-ISH CelFEER UXM MethAtlas cfNOMe MetDecode methylation deconvolution",
        limit=12,
    )
    deconv_keys = {method["key"] for method in deconv["methods"]}
    assert {
        "cfdecon_deep_methylation_deconvolution",
        "celfie_ish_haplotype_deconvolution",
        "celfeer_read_level_deconvolution",
        "uxm_fragment_level_deconvolution",
        "methatlas_tissue_deconvolution",
        "cfnome_tissue_and_nucleosome_workflow",
        "metdecode_multicancer_deconvolution",
    }.issubset(deconv_keys)


def test_new_cnv_and_fragmentomics_methods_are_routed() -> None:
    cnv = recommend_liquid_biopsy_methods(query="PureCN FACETS BayesCNV CopywriteR targeted ctDNA CNV", limit=10)
    cnv_keys = [method["key"] for method in cnv["methods"]]
    assert cnv_keys[:4] == [
        "copywriter_offtarget_cnv",
        "facets_allele_specific_cnv",
        "purecn_targeted_copy_number",
        "bayescnv_targeted_panel_cnv",
    ]

    frag = recommend_liquid_biopsy_methods(
        query="cfDNA UniFlow cfDNAFE cfDNAanalyzer EMIT DeepFRAG fragmentomics",
        limit=10,
    )
    frag_keys = {method["key"] for method in frag["methods"]}
    assert {
        "cfdna_uniflow_wgs_workflow",
        "cfdnafe_multiomics_features",
        "cfdnaanalyzer_feature_suite",
        "emit_end_motif_transformer",
        "deepfrag_fragmentomics_detection",
    }.issubset(frag_keys)


def test_cross_language_external_methods_require_real_resources() -> None:
    advice = recommend_liquid_biopsy_methods(
        query="cfDNA UniFlow cfDNAanalyzer FACETS PureCN BayesCNV MethAtlas",
        limit=12,
    )
    methods = {method["key"]: method for method in advice["methods"]}

    assert "workflow config" in methods["cfdna_uniflow_wgs_workflow"]["external_missing"]
    assert methods["cfdna_uniflow_wgs_workflow"]["availability"] != "external_runtime_installed"
    assert "cfDNAanalyzer workflow" in methods["cfdnaanalyzer_feature_suite"]["missing_required"]
    assert "MethAtlas reference atlas" in methods["methatlas_tissue_deconvolution"]["external_missing"]
    assert methods["methatlas_tissue_deconvolution"]["availability"] != "external_runtime_installed"
    assert "targeted-panel feature table" in methods["bayescnv_targeted_panel_cnv"]["external_missing"]
    assert methods["bayescnv_targeted_panel_cnv"]["availability"] != "external_runtime_installed"
    assert methods["facets_allele_specific_cnv"]["availability"] != "ready"
    assert methods["purecn_targeted_copy_number"]["availability"] != "ready"


def test_methylation_query_respects_assay_type() -> None:
    cfmedip = recommend_liquid_biopsy_methods(query="cfMeDIP methylation enrichment methods", limit=4)
    cfmedip_keys = [method["key"] for method in cfmedip["methods"]]
    assert "qsea_cfmedip_methylation" in cfmedip_keys[:3]
    assert "medips_cfmedip_qc" in cfmedip_keys[:3]
    assert cfmedip_keys.index("qsea_cfmedip_methylation") < cfmedip_keys.index("bismark_bisulfite_methylation")

    bisulfite = recommend_liquid_biopsy_methods(query="bisulfite WGBS methylation extraction", limit=4)
    bisulfite_keys = [method["key"] for method in bisulfite["methods"]]
    assert "bismark_bisulfite_methylation" in bisulfite_keys[:3]
    assert "methyldackel_extraction" in bisulfite_keys[:3]


def test_write_method_advice_report_outputs_json_and_markdown(tmp_path: Path) -> None:
    dataset = tmp_path / "demo"
    dataset.mkdir()
    (dataset / "sample.vcf").write_text("##fileformat=VCFv4.2\n", encoding="utf-8")
    out = tmp_path / "advice"

    summary = write_method_advice_report(
        output_dir=out,
        query="ctDNA variant UMI low VAF tools",
        input_path=dataset,
        limit=8,
    )

    assert summary["method_count"] > 0
    assert Path(summary["summary_json"]).is_file()
    assert Path(summary["summary_md"]).is_file()
    assert "liquid_biopsy_method_advisor" in summary["analysis_modules"]
    assert any("variant" in str(item) or "fgbio" in str(item) for item in summary["top_methods"])


def test_result_evaluator_parses_method_advice_content(tmp_path: Path) -> None:
    dataset = tmp_path / "demo"
    dataset.mkdir()
    (dataset / "sample.vcf").write_text("##fileformat=VCFv4.2\n", encoding="utf-8")
    out = dataset / "analysis" / "method_advisor" / "run"

    write_method_advice_report(
        output_dir=out,
        query="ctDNA variant UMI low VAF tools",
        input_path=dataset,
        limit=8,
    )
    profile = scan_project_profile(dataset)
    evaluation = evaluate_project_results(
        profile,
        executed_runs=[{"task_key": "liquid_biopsy_method_advisor"}],
        failed_runs=[],
    )

    assert evaluation["artifact_counts"]["method_advice_reports"] == 1
    assert evaluation["method_advice"][0]["top_methods"]
    assert any("Method-advice report parsed" in finding for finding in evaluation["main_findings"])
    assert any("fallback" in followup.lower() or "external method" in followup.lower() for followup in evaluation["recommended_followups"])


def test_method_advice_internal_fallback_maps_to_internal_task_keys() -> None:
    methylation_insights = ResultPlanningInsights(
        available=True,
        method_advice=[
            {
                "detected_focus": ["methylation"],
                "internal_defaults": ["Use internal methylation summaries and metadata-aware review first."],
                "top_methods": [
                    {
                        "key": "methylbert_read_level_deconvolution",
                        "title": "MethylBERT read-level methylation Transformer",
                        "signal_family": "methylation",
                        "internal_fallback": "Use Bismark/MethylDackel/cfTools-style summaries first.",
                    }
                ],
            }
        ],
    )
    assert _method_advice_internal_followup_task_keys(methylation_insights)[:2] == [
        "cfdna_analysis",
        "cfdna_visualization",
    ]

    variant_insights = ResultPlanningInsights(
        available=True,
        method_advice=[
            {
                "query": "ctDNA variant UMI low VAF tools",
                "top_methods": [
                    {
                        "key": "fgbio_umi_consensus",
                        "signal_family": "ctDNA variants",
                        "internal_fallback": "Use preprocess_variant_signal.py and run_cfdna_raw_signal_analysis_suite once VCF/MAF/variant tables exist.",
                    }
                ],
            }
        ],
    )
    assert _method_advice_internal_followup_task_keys(variant_insights)[:2] == [
        "cfdna_raw_signal_analysis",
        "cfdna_raw_signal_visualization",
    ]


def test_method_advice_followup_respects_ready_tasks_and_explicit_intent(tmp_path: Path) -> None:
    dataset = tmp_path / "demo"
    dataset.mkdir()
    (dataset / "sample.vcf").write_text("##fileformat=VCFv4.2\n", encoding="utf-8")
    profile = scan_project_profile(dataset)
    insights = ResultPlanningInsights(
        available=True,
        method_advice=[
            {
                "query": "ctDNA variant UMI low VAF tools",
                "top_methods": [
                    {
                        "key": "fgbio_umi_consensus",
                        "signal_family": "ctDNA variants",
                        "internal_fallback": "Use run_cfdna_raw_signal_analysis_suite once VCF/MAF/variant tables exist.",
                    }
                ],
            }
        ],
    )
    tasks = [
        AssistantTask(
            key="cfdna_raw_signal_analysis",
            title="Run raw-signal analysis",
            rationale="Variant tables are available.",
            command_preview="run",
            programmatic_api="api",
            ready=True,
        )
    ]

    assert (
        _method_advice_followup_task_key(
            profile,
            tasks,
            intents=[],
            result_insights=insights,
        )
        == "cfdna_raw_signal_analysis"
    )
    assert (
        _method_advice_followup_task_key(
            profile,
            tasks,
            intents=["review_results"],
            result_insights=insights,
        )
        is None
    )


def test_method_advice_content_enters_next_plan_and_ledger_signature(tmp_path: Path) -> None:
    dataset = tmp_path / "demo"
    dataset.mkdir()
    (dataset / "sample.vcf").write_text("##fileformat=VCFv4.2\n", encoding="utf-8")
    write_method_advice_report(
        output_dir=dataset / "analysis" / "method_advisor" / "run",
        query="ctDNA variant UMI low VAF tools",
        input_path=dataset,
        limit=8,
    )
    profile = scan_project_profile(dataset)
    evaluation = evaluate_project_results(
        profile,
        executed_runs=[{"task_key": "liquid_biopsy_method_advisor"}],
        failed_runs=[],
    )
    ledger = PlanLedger(dataset)
    ledger.write_evaluation(evaluation)

    refreshed = scan_project_profile(dataset)
    plan = plan_assistant_tasks(refreshed, goal="Continue from the method advice.")
    record = ledger.write_plan(plan, refreshed, result_evaluation=evaluation)

    assert any("Method-advice evidence considered" in note for note in plan.notes)
    assert any("Method-advice internal follow-up candidates" in note for note in plan.notes)
    assert record["method_advice"]
    assert record["method_advice"][0]["top_methods"]
    assert "method_advice" in record["plan_signature"]


def test_assistant_plan_and_execute_method_advisor(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    dataset = tmp_path / "demo"
    dataset.mkdir()
    (dataset / "fragments.bed").write_text("chr1\t10\t90\n", encoding="utf-8")

    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(profile, goal="compare mature fragmentomics and CNV methods", llm_client=None)
    task = next(task for task in plan.tasks if task.key == "liquid_biopsy_method_advisor")
    assert task.ready

    summary = execute_assistant_task(task, profile=profile)
    assert Path(summary["summary_json"]).is_file()
    assert summary["top_methods"]


def test_planner_keeps_method_advice_when_encoding_candidate_is_incomplete(tmp_path: Path) -> None:
    dataset = tmp_path / "demo"
    dataset.mkdir()
    (dataset / "sample.bam").write_text("", encoding="utf-8")

    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(profile, goal="Run an end-to-end liquid biopsy analysis plan", llm_client=None)
    keys = [task.key for task in plan.tasks]
    assert "liquid_biopsy_method_advisor" in keys
    assert any("Skipped blood encoding candidate" in note for note in profile.notes)


def test_planner_recognizes_new_named_method_tokens(tmp_path: Path) -> None:
    dataset = tmp_path / "empty"
    dataset.mkdir()

    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(
        profile,
        goal="Should I use WisecondorX, cfTools, or FinaleMe for this liquid biopsy project?",
        llm_client=None,
    )
    task = next(task for task in plan.tasks if task.key == "liquid_biopsy_method_advisor")
    assert task.ready


def test_shell_distinguishes_method_and_encoder_questions() -> None:
    state = ShellState(llm_provider="none")
    method_profile = _faq_question_profile("what fragmentomics and CNV tools do you support?")
    encoder_profile = _faq_question_profile("what encoder models can you provide?")
    named_tool_profile = _faq_question_profile("can you advise cfdnapro, wisecondorx, finaleme, or cftools?")
    assert method_profile["wants_methods"] is True
    assert named_tool_profile["wants_methods"] is True
    assert encoder_profile["wants_methods"] is False
    assert encoder_profile["wants_encoders"] is True

    method_answer = _chat_fallback_response(state, "what fragmentomics and CNV tools do you support?")
    named_tool_answer = _chat_fallback_response(state, "Should I use cfDNAPro, WisecondorX, FinaleMe or cfTools?")
    encoder_answer = _chat_fallback_response(state, "what encoder models can you provide?")
    assert "FinaleToolkit" in method_answer or "finaletoolkit" in method_answer.lower()
    assert "internal" in method_answer.lower() or "fallback" in method_answer.lower()
    assert "cfDNAPro" in named_tool_answer
    assert "WisecondorX" in named_tool_answer
    assert "fallback" in named_tool_answer.lower()
    assert "ntv2" in encoder_answer.lower()
    assert method_answer != encoder_answer
