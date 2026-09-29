import json
import os
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from liquidbiopsy_agent.agent.assistant import (
    AssistantPlan,
    AssistantTask,
    ExecutionOutcome,
    ProjectProfile,
    _recommended_blood_task,
    _recommended_preprocessing_task,
    execute_assistant_task,
    execute_assistant_task_with_recovery,
    plan_assistant_tasks,
    scan_project_profile,
)
from liquidbiopsy_agent.agent.llm import describe_llm_provider
from liquidbiopsy_agent.preprocessing import PreprocessingCancelled, preprocess_blood_signal_dataset
from liquidbiopsy_agent.shell import (
    ShellState,
    _classify_exit_intent,
    _chat_fallback_response,
    _autopilot_candidate_tasks,
    _autopilot_stop_summary,
    _autopilot_working_note_lines,
    _collect_generated_file_paths,
    _deterministic_autopilot_choice,
    _dispatch_plain_text,
    _extract_skill_learning_source,
    _extract_skill_memory_note,
    _skill_memory_note_is_personal_preference,
    _extract_natural_path_request,
    _faq_question_profile,
    _faq_response_missing_required_content,
    _has_recommended_task_followup_intent,
    _handle_metadata_command,
    _handle_skills_command,
    _infer_topic_from_text,
    _grounded_autopilot_next_actions,
    _llm_autopilot_choice,
    _project_faq_compact_response,
    _run_autopilot,
    _run_chat,
    _should_route_to_chat,
    _write_autopilot_report,
)


class ShellRuntimeTests(unittest.TestCase):
    def _state(self) -> ShellState:
        state = ShellState()
        state.llm_provider = "none"
        return state

    def test_infer_project_topic_from_overview_prompt(self) -> None:
        self.assertEqual(_infer_topic_from_text("can you give me a detailed introducing for the functions you have in each chapter?"), "project")

    def test_project_followup_uses_current_topic(self) -> None:
        state = self._state()
        state.current_topic = "project"
        response = _project_faq_compact_response(state, "so give to me")
        self.assertIsNotNone(response)
        self.assertIn("project-overview thread", response)
        self.assertIn("four main chapters", response)
        self.assertNotIn("pathology", response.lower())
        self.assertNotIn("multimodal", response.lower())

    def test_project_overview_question_rejects_thin_llm_answer(self) -> None:
        profile = _faq_question_profile("what exactly can you do?")
        thin = "I am Liquid Agent, an assistant for liquid-biopsy workflows."
        self.assertTrue(_faq_response_missing_required_content(thin, profile))
        state = self._state()
        state.llm_provider = "gemini"
        response = _chat_fallback_response(state, "what exactly can you do?")
        self.assertIn("four chapters", response.lower())
        self.assertIn("blood preprocessing", response.lower())

    def test_chat_fallback_varies_by_support_intent(self) -> None:
        state = self._state()
        prompts = {
            "hello": "hello",
            "attach": "how do I attach a dataset folder?",
            "fragmentomics": "how do I run fragmentomics?",
            "vaf": "what is VAF?",
            "no_data": "what if I do not have data yet?",
            "results": "where do results show up?",
            "model": "how do I change model?",
        }
        responses = {name: _chat_fallback_response(state, prompt) for name, prompt in prompts.items()}

        self.assertEqual(len(set(responses.values())), len(responses))
        self.assertIn("local dataset folder", responses["hello"].lower())
        self.assertIn("choose a dataset folder", responses["attach"].lower())
        self.assertIn("fragment length", responses["fragmentomics"].lower())
        self.assertIn("variant allele fraction", responses["vaf"].lower())
        self.assertIn("without a dataset", responses["no_data"].lower())
        self.assertIn("right results area", responses["results"].lower())
        self.assertIn("model setting", responses["model"].lower())

    def test_chat_fallback_keeps_no_dataset_capability_answer_short(self) -> None:
        state = self._state()
        response = _chat_fallback_response(state, "hello, what can this agent do without a dataset?")

        self.assertLess(len(response), 900)
        self.assertIn("without a dataset", response.lower())
        self.assertNotIn("| dataset / accession |", response.lower())
        self.assertNotIn("Based on the current project documentation", response)

    def test_chat_uses_intent_answer_when_llm_returns_generic_intro(self) -> None:
        class FakeClient:
            enabled = True
            provider = "gemini"
            model = "gemini-test"
            base_url = None
            model_path = None

            def complete(self, prompt: str) -> str:
                if "Local Liquid Agent context:" in prompt:
                    return "VAF means **variant allele fraction**. It is useful for variant follow-up in cfDNA data."
                return (
                    "I am Liquid Agent, the interactive front end for the LiquidBiopsy Agent project. "
                    "I focus on liquid-biopsy workflows: blood-signal preprocessing, blood-biopsy signal encoding, "
                    "cfDNA downstream analysis, raw-signal inspection, visualization, and result review."
                )

            def status(self) -> dict[str, object]:
                return {"enabled": True, "provider": self.provider, "model": self.model}

        state = ShellState(llm_provider="gemini")
        with patch("liquidbiopsy_agent.shell.LLMClient", return_value=FakeClient()):
            _run_chat(Mock(), state, "what is VAF?")

        response = state.chat_history[-1]["content"]
        self.assertIn("variant allele fraction", response.lower())
        self.assertNotEqual(response, FakeClient().complete(""))

    def test_chat_reports_llm_error_before_local_fallback(self) -> None:
        class FailingClient:
            enabled = True
            provider = "openai"
            model = "gpt-test"
            base_url = None
            model_path = None

            def complete(self, _prompt: str) -> str:
                raise RuntimeError("401 unauthorized")

            def status(self) -> dict[str, object]:
                return {"enabled": True, "provider": self.provider, "model": self.model}

        state = ShellState(llm_provider="openai", llm_model="gpt-test")
        with patch("liquidbiopsy_agent.shell.LLMClient", return_value=FailingClient()):
            _run_chat(Mock(), state, "what is VAF?")

        response = state.chat_history[-1]["content"]
        self.assertIn("could not get a live llm response", response.lower())
        self.assertIn("api key", response.lower())
        self.assertIn("network", response.lower())
        self.assertIn("variant allele fraction", response.lower())

    def test_cfdna_followup_uses_current_topic(self) -> None:
        state = self._state()
        state.current_topic = "cfdna"
        response = _project_faq_compact_response(state, "what?")
        self.assertIsNotNone(response)
        self.assertIn("Continuing the cfDNA topic", response)
        self.assertIn("raw-signal suites", response)

    def test_recommended_task_followup_intent(self) -> None:
        self.assertTrue(_has_recommended_task_followup_intent("Run the recommended one."))
        self.assertTrue(_has_recommended_task_followup_intent("start it"))
        self.assertFalse(_has_recommended_task_followup_intent("how do I run it?"))

    def test_question_about_encoding_routes_to_chat_not_planning(self) -> None:
        state = self._state()
        state.active_path = "/tmp/demo"
        state.mode = "assistant"

        self.assertTrue(_should_route_to_chat(state, "Can I encode these samples?"))

    def test_exit_intent_rules_without_llm(self) -> None:
        state = self._state()
        self.assertEqual(_classify_exit_intent(state, "bye bye"), "exit")
        self.assertEqual(_classify_exit_intent(state, "how do I exit?"), "none")
        self.assertEqual(_classify_exit_intent(state, "maybe I should leave"), "confirm")
        self.assertEqual(_classify_exit_intent(state, "我先走了"), "exit")

    def test_natural_path_request_enters_assistant_and_offers_autopilot(self) -> None:
        state = self._state()
        console = Mock()
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset_dir = Path(tmpdir) / "dataset"
            def fake_set_active_path(current_state: ShellState, raw_path: str) -> str:
                current_state.active_path = str(dataset_dir.resolve())
                return current_state.active_path

            with (
                patch("liquidbiopsy_agent.shell._set_active_path", side_effect=fake_set_active_path),
                patch("liquidbiopsy_agent.shell._show_current_profile"),
                patch("liquidbiopsy_agent.shell._show_current_plan"),
                patch("liquidbiopsy_agent.shell._offer_autopilot") as mocked_offer,
            ):
                _dispatch_plain_text(console, state, f"I want to use this dataset folder: {dataset_dir}", session=None)
        self.assertEqual(state.mode, "assistant")
        self.assertEqual(state.active_path, str(dataset_dir.resolve()))
        mocked_offer.assert_called_once()

    def test_natural_path_request_accepts_relative_dataset_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset_dir = Path(tmpdir) / "demo_cfchip"
            dataset_dir.mkdir(parents=True)
            with patch.dict("os.environ", {"LIQUID_BIOPSY_DATA_ROOT": tmpdir}):
                self.assertEqual(
                    _extract_natural_path_request("I want to use this dataset folder: demo_cfchip"),
                    "demo_cfchip",
                )

    def test_dataset_context_question_uses_active_source_plan(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            data_root = Path(tmpdir) / "liquid-agent-data"
            dataset = data_root / "datasets" / "geo" / "GSE186575"
            suppl = dataset / "suppl"
            suppl.mkdir(parents=True)
            (suppl / "GSE186575_DNA-Met_CPM_matrix_promoter.tsv").write_text(
                "\n".join(
                    [
                        "gene|length\tCRC-PKU-01-wgs\tCRC-PKU-02-wgs\tNC-PKU-01-wgs\tNC-PKU-02-wgs",
                        "GENE_A|100\t10\t11\t2\t3",
                        "GENE_B|120\t9\t8\t3\t4",
                        "GENE_C|90\t2\t3\t9\t10",
                        "GENE_D|80\t5\t6\t5\t6",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            state = self._state()
            state.active_path = str(dataset)
            console = Mock()
            with (
                patch.dict("os.environ", {"LIQUID_BIOPSY_DATA_ROOT": str(data_root)}),
                patch("liquidbiopsy_agent.shell._print_markdown_block") as mocked_print,
            ):
                _dispatch_plain_text(
                    console,
                    state,
                    "What can you do with this dataset? Please inspect the current source.",
                    session=None,
                )

        self.assertEqual(state.mode, "assistant")
        self.assertEqual(state.current_phase, "chatting")
        mocked_print.assert_called()
        response = mocked_print.call_args.args[2].lower()
        self.assertIn("gse186575", response)
        self.assertIn("methylation signal matrix", response)
        self.assertIn("safe runnable options", response)
        self.assertNotIn("four chapters", response)

    def test_dataset_context_question_uses_llm_when_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            data_root = Path(tmpdir) / "liquid-agent-data"
            dataset = data_root / "datasets" / "geo" / "GSE186575"
            suppl = dataset / "suppl"
            suppl.mkdir(parents=True)
            (suppl / "GSE186575_DNA-Met_CPM_matrix_promoter.tsv").write_text(
                "gene\tCRC-PKU-01-wgs\tNC-PKU-01-wgs\nGENE_A\t10\t2\nGENE_B\t3\t9\n",
                encoding="utf-8",
            )

            class FakeClient:
                enabled = True
                provider = "gemini"
                model = "gemini-test"
                base_url = None
                model_path = None
                calls = 0

                def complete(self, prompt: str) -> str:
                    type(self).calls += 1
                    if "Local dataset context:" in prompt:
                        return "LLM dataset answer: `GSE186575` has a methylation matrix; next run `cfdna_analysis`."
                    return "{}"

                def status(self) -> dict[str, object]:
                    return {"enabled": True, "provider": self.provider, "model": self.model}

            FakeClient.calls = 0
            state = ShellState(active_path=str(dataset), llm_provider="gemini", llm_model="gemini-test")
            with (
                patch.dict("os.environ", {"LIQUID_BIOPSY_DATA_ROOT": str(data_root)}),
                patch("liquidbiopsy_agent.shell.LLMClient", lambda **_kwargs: FakeClient()),
                patch("liquidbiopsy_agent.shell._print_markdown_block") as mocked_print,
            ):
                _dispatch_plain_text(Mock(), state, "What can you do with this dataset?", session=None)

        self.assertGreaterEqual(FakeClient.calls, 1)
        response = state.chat_history[-1]["content"]
        self.assertIn("LLM dataset answer", response)
        self.assertIn("cfdna_analysis", response)
        self.assertEqual(mocked_print.call_args.args[2], response)

    def test_dataset_context_question_keeps_scan_context_when_llm_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            data_root = Path(tmpdir) / "liquid-agent-data"
            dataset = data_root / "datasets" / "geo" / "GSE186575"
            suppl = dataset / "suppl"
            suppl.mkdir(parents=True)
            (suppl / "GSE186575_DNA-Met_CPM_matrix_promoter.tsv").write_text(
                "gene\tCRC-PKU-01-wgs\tNC-PKU-01-wgs\nGENE_A\t10\t2\nGENE_B\t3\t9\n",
                encoding="utf-8",
            )

            class FailingClient:
                enabled = True
                provider = "openai"
                model = "gpt-test"
                base_url = None
                model_path = None

                def complete(self, _prompt: str) -> str:
                    raise RuntimeError("401 unauthorized")

                def status(self) -> dict[str, object]:
                    return {"enabled": True, "provider": self.provider, "model": self.model}

            state = ShellState(active_path=str(dataset), llm_provider="openai", llm_model="gpt-test")
            with (
                patch.dict("os.environ", {"LIQUID_BIOPSY_DATA_ROOT": str(data_root)}),
                patch("liquidbiopsy_agent.shell.LLMClient", lambda **_kwargs: FailingClient()),
                patch("liquidbiopsy_agent.shell._print_markdown_block"),
            ):
                _dispatch_plain_text(Mock(), state, "What can you do with this dataset?", session=None)

        response = state.chat_history[-1]["content"].lower()
        self.assertIn("could not get a live llm response", response)
        self.assertIn("api key", response)
        self.assertIn("network", response)
        self.assertIn("gse186575", response)
        self.assertIn("methylation signal matrix", response)

    def test_non_openai_provider_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "OpenAI"):
            describe_llm_provider("openrouter")

    def test_natural_language_skill_source_extraction(self) -> None:
        self.assertEqual(
            _extract_skill_learning_source("Please read papers in /tmp/papers and distill a skill."),
            "/tmp/papers",
        )
        self.assertEqual(
            _extract_skill_learning_source("learn from https://example.org/paper.html as a skill"),
            "https://example.org/paper.html",
        )
        self.assertEqual(
            _extract_skill_memory_note("Remember this expert preference: inspect raw signal summaries before encoding."),
            "inspect raw signal summaries before encoding.",
        )
        self.assertEqual(
            _extract_skill_memory_note("Remember my preference: show figures before long explanations."),
            "show figures before long explanations.",
        )
        self.assertTrue(_skill_memory_note_is_personal_preference("Remember my preference: keep the demo concise."))
        self.assertTrue(_skill_memory_note_is_personal_preference("记住我的偏好：先展示图，再解释。"))
        self.assertFalse(_skill_memory_note_is_personal_preference("Remember this expert preference: inspect QC first."))

    def test_skills_context_command_prints_retrieved_context(self) -> None:
        state = self._state()
        with (
            patch("liquidbiopsy_agent.shell.get_skill_context", return_value="Skill: Methylation\nUse assay-aware preprocessing."),
            patch("liquidbiopsy_agent.shell._print_lines_block") as mocked_print,
        ):
            _handle_skills_command(Mock(), state, "/skills context methylation preprocessing")

        mocked_print.assert_called_once()
        args, kwargs = mocked_print.call_args
        self.assertIn("Professional Skill Context", args[1])
        self.assertIn("methylation preprocessing", args[1])
        self.assertIn("Skill: Methylation", "\n".join(args[2]))
        self.assertEqual(kwargs["border_style"], "cyan")

    def test_skills_preference_command_saves_user_preference(self) -> None:
        state = self._state()
        with (
            patch("liquidbiopsy_agent.shell.remember_user_preference", return_value={"skill_id": "user-workflow-preferences"}),
            patch("liquidbiopsy_agent.shell._refresh_project_docs_context") as mocked_refresh,
            patch("liquidbiopsy_agent.shell._print_json_block") as mocked_print,
        ):
            _handle_skills_command(Mock(), state, "/skills preference show figures before long tables")

        mocked_refresh.assert_called_once()
        mocked_print.assert_called_once()
        self.assertEqual(mocked_print.call_args.args[1], "User Preference Saved")
        self.assertEqual(mocked_print.call_args.args[2]["skill_id"], "user-workflow-preferences")

    def test_skills_preference_command_passes_full_note(self) -> None:
        state = self._state()
        with (
            patch("liquidbiopsy_agent.shell.remember_user_preference", return_value={"skill_id": "user-workflow-preferences"}) as mocked_preference,
            patch("liquidbiopsy_agent.shell._refresh_project_docs_context"),
            patch("liquidbiopsy_agent.shell._print_json_block") as mocked_print,
        ):
            _handle_skills_command(Mock(), state, '/skills preference "show figures before long tables"')

        mocked_preference.assert_called_once()
        mocked_print.assert_called_once()
        self.assertEqual(mocked_preference.call_args.args[0], "show figures before long tables")
        self.assertEqual(mocked_print.call_args.args[1], "User Preference Saved")
        self.assertEqual(mocked_print.call_args.args[2]["skill_id"], "user-workflow-preferences")

    def test_recommended_blood_task_is_suppressed_for_feature_scope_without_raw_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            feature_dir = Path(tmpdir) / "blood_features__signal-cfchip_seq__encoder-ntv2__mode-mask_from_raw"
            feature_dir.mkdir(parents=True)
            profile = ProjectProfile(
                input_path=str(feature_dir),
                dataset_root=str(Path(tmpdir)),
                dataset_name="demo",
                blood_candidates=[],
                blood_feature_dirs=[str(feature_dir)],
                preprocessing_summary_files=[],
            )
            plan, input_path = _recommended_blood_task(profile)
        self.assertIsNone(plan)
        self.assertIsNone(input_path)

    def test_plan_does_not_rerun_completed_matrix_analysis_outputs(self) -> None:
        dataset_root = tempfile.mkdtemp(prefix="liquid_agent_matrix_plan_")
        profile = ProjectProfile(
            input_path=dataset_root,
            dataset_root=dataset_root,
            dataset_name="demo",
            signal_matrix_tables=[str(Path(dataset_root) / "suppl" / "counts_matrix.tsv")],
            cfdna_analysis_summary_files=[
                str(Path(dataset_root) / "analysis" / "cfdna" / "old" / "cfdna_analysis_summary.json")
            ],
            visualization_summary_files=[
                str(Path(dataset_root) / "visualisation" / "cfdna" / "old" / "cfdna_visualisation_summary.json")
            ],
        )

        plan = plan_assistant_tasks(profile, goal="Perform an end-to-end analysis.")

        self.assertEqual(plan.recommended_task_key, "liquid_biopsy_method_advisor")
        self.assertFalse(any(task.key == "review_results" for task in plan.tasks))
        self.assertTrue(any(task.key == "cfdna_analysis" and not task.ready for task in plan.tasks))
        self.assertTrue(any(task.key == "cfdna_visualization" and not task.ready for task in plan.tasks))
        self.assertTrue(any(task.key == "liquid_biopsy_method_advisor" and task.recommended for task in plan.tasks))

    def test_result_driven_plan_recommends_visualization_after_analysis_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset = Path(tmpdir)
            summary = dataset / "analysis" / "cfdna" / "assistant_run" / "cfdna_analysis_summary.json"
            summary.parent.mkdir(parents=True)
            summary.write_text(
                json.dumps(
                    {
                        "modules": {
                            "methylation_matrix": {
                                "samples": 8,
                                "labels_provided": True,
                                "outlier_samples": ["S4"],
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            matrix = dataset / "suppl" / "counts_matrix.tsv"
            matrix.parent.mkdir(parents=True)
            matrix.write_text("feature\tS1\tS2\nA\t1\t2\n", encoding="utf-8")
            profile = ProjectProfile(
                input_path=str(dataset),
                dataset_root=str(dataset),
                dataset_name="demo",
                signal_matrix_tables=[str(matrix)],
                cfdna_analysis_summary_files=[str(summary)],
            )

            plan = plan_assistant_tasks(profile, goal="Perform an end-to-end analysis.")

        self.assertEqual(plan.recommended_task_key, "cfdna_visualization")
        recommended = next(task for task in plan.tasks if task.recommended)
        self.assertTrue(any("Result-driven next step" in note for note in recommended.notes))
        self.assertTrue(any("outlier" in note.lower() for note in plan.notes))

    def test_result_driven_plan_recommends_raw_signal_followup_after_standard_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset = Path(tmpdir)
            analysis_summary = dataset / "analysis" / "cfdna" / "assistant_run" / "cfdna_analysis_summary.json"
            visual_summary = dataset / "visualisation" / "cfdna" / "assistant_run" / "cfdna_visualisation_summary.json"
            variant_table = dataset / "variants" / "vaf.tsv"
            analysis_summary.parent.mkdir(parents=True)
            visual_summary.parent.mkdir(parents=True)
            variant_table.parent.mkdir(parents=True)
            analysis_summary.write_text(
                json.dumps({"modules": {"cnv": {"samples": 6}, "fragmentomics": {"outlier_samples": ["P7"]}}}),
                encoding="utf-8",
            )
            visual_summary.write_text(json.dumps({"modules": {"cnv": {"plots": 2}}}), encoding="utf-8")
            variant_table.write_text("sample_id\tgene\tvaf\nS1\tTP53\t0.12\n", encoding="utf-8")
            profile = ProjectProfile(
                input_path=str(dataset),
                dataset_root=str(dataset),
                dataset_name="demo",
                signal_matrix_tables=[str(dataset / "matrix.tsv")],
                variant_inputs=[str(variant_table)],
                cfdna_analysis_summary_files=[str(analysis_summary)],
                visualization_summary_files=[str(visual_summary)],
            )

            plan = plan_assistant_tasks(profile, goal="Perform an end-to-end analysis.")

        self.assertEqual(plan.recommended_task_key, "cfdna_raw_signal_analysis")
        self.assertTrue(any("raw-signal" in note.lower() for note in plan.notes))

    def test_scan_profile_detects_assistant_markdown_reports_for_planning(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset = Path(tmpdir)
            report = dataset / "assistant" / "reports" / "autopilot_report_20260618.md"
            report.parent.mkdir(parents=True)
            report.write_text(
                "# Liquid Agent Autopilot Report\n\nNo executable task completed. Missing supported inputs.",
                encoding="utf-8",
            )

            profile = scan_project_profile(dataset)
            plan = plan_assistant_tasks(profile, goal="what next?")

        self.assertEqual(profile.assistant_report_files, [str(report.resolve())])
        self.assertTrue(any(task.key == "review_results" for task in plan.tasks))
        self.assertTrue(any("autopilot_report_20260618.md" in note for note in plan.notes))
        self.assertIsNone(plan.recommended_task_key)

    def test_review_task_does_not_loop_after_assistant_review_exists(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset = Path(tmpdir)
            matrix = dataset / "suppl" / "counts_matrix.tsv"
            analysis_summary = dataset / "analysis" / "cfdna" / "assistant_run" / "cfdna_analysis_summary.json"
            visual_summary = dataset / "visualisation" / "cfdna" / "assistant_run" / "cfdna_visualisation_summary.json"
            assistant_review = dataset / "assistant" / "reviews" / "assistant_review_20260618_120000.json"
            matrix.parent.mkdir(parents=True)
            analysis_summary.parent.mkdir(parents=True)
            visual_summary.parent.mkdir(parents=True)
            assistant_review.parent.mkdir(parents=True)
            matrix.write_text("feature\tS1\tS2\nA\t1\t2\n", encoding="utf-8")
            analysis_summary.write_text(json.dumps({"modules": {"signal_matrix": {"samples": 2}}}), encoding="utf-8")
            visual_summary.write_text(json.dumps({"modules": {"signal_matrix": {"plots": 1}}}), encoding="utf-8")
            assistant_review.write_text(json.dumps({"task": "review_results", "next_actions": []}), encoding="utf-8")
            profile = scan_project_profile(dataset)

            plan = plan_assistant_tasks(profile, goal="Perform an end-to-end analysis.")

        self.assertEqual(profile.assistant_review_files, [str(assistant_review.resolve())])
        self.assertIsNone(plan.recommended_task_key)
        self.assertTrue(any(task.key == "review_results" for task in plan.tasks))
        self.assertTrue(any("no runnable liquid-biopsy analysis inputs" in note.lower() or "already been consolidated" in note.lower() for note in plan.notes))

    def test_raw_input_with_old_review_still_recommends_preprocessing(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset = Path(tmpdir)
            raw_file = dataset / "raw" / "sample.bed.gz"
            assistant_review = dataset / "assistant" / "reviews" / "assistant_review_20260618_120000.json"
            raw_file.parent.mkdir(parents=True)
            assistant_review.parent.mkdir(parents=True)
            raw_file.write_bytes(b"chr1\t1\t100\n")
            assistant_review.write_text(json.dumps({"task": "review_results", "next_actions": []}), encoding="utf-8")

            profile = scan_project_profile(dataset)
            plan = plan_assistant_tasks(profile, goal="Perform an end-to-end analysis.")

        self.assertEqual(len(profile.blood_candidates), 1)
        self.assertEqual(plan.recommended_task_key, "blood_preprocessing")
        self.assertFalse(any(task.key == "review_results" for task in plan.tasks))
        self.assertTrue(any("preprocess" in note.lower() for note in plan.notes))

    def test_browser_tracks_with_old_review_still_recommend_raw_analysis(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset = Path(tmpdir)
            track = dataset / "suppl" / "sample.bb"
            assistant_review = dataset / "assistant" / "reviews" / "assistant_review_20260618_120000.json"
            track.parent.mkdir(parents=True)
            assistant_review.parent.mkdir(parents=True)
            track.write_bytes(b"placeholder")
            assistant_review.write_text(json.dumps({"task": "review_results", "next_actions": []}), encoding="utf-8")

            profile = scan_project_profile(dataset)
            plan = plan_assistant_tasks(profile, goal="continue the analysis")

        self.assertEqual(profile.browser_track_inputs, [str(track.resolve())])
        self.assertEqual(plan.recommended_task_key, "cfdna_raw_signal_analysis")
        self.assertTrue(any(task.key == "cfdna_raw_signal_analysis" and task.recommended for task in plan.tasks))

    def test_failed_task_rolls_back_partial_outputs_before_recovery_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset = Path(tmpdir)
            matrix = dataset / "suppl" / "counts_matrix.tsv"
            matrix.parent.mkdir(parents=True)
            matrix.write_text("feature\tS1\tS2\nA\t1\t2\n", encoding="utf-8")
            profile = ProjectProfile(
                input_path=str(dataset),
                dataset_root=str(dataset),
                dataset_name="demo",
                signal_matrix_tables=[str(matrix)],
            )
            plan = plan_assistant_tasks(profile, goal="Perform an end-to-end analysis.")
            task = next(item for item in plan.tasks if item.key == "cfdna_analysis")
            calls = {"count": 0}
            progress_events: list[dict[str, object]] = []

            def fake_analysis_suite(**kwargs):
                calls["count"] += 1
                output_dir = Path(kwargs["output_dir"])
                output_dir.mkdir(parents=True, exist_ok=True)
                if calls["count"] == 1:
                    (output_dir / "partial.tmp").write_text("unfinished", encoding="utf-8")
                    raise ValueError("synthetic downstream failure")
                summary = output_dir / "cfdna_analysis_summary.json"
                summary.write_text(json.dumps({"modules": {"matrix": {"samples": 2}}}), encoding="utf-8")
                return {"output_dir": str(output_dir), "summary_json": str(summary)}

            with (
                patch("liquidbiopsy_agent.analysis.run_cfdna_analysis_suite", side_effect=fake_analysis_suite),
                patch("liquidbiopsy_agent.agent.assistant.scan_project_profile", return_value=profile),
            ):
                outcome = execute_assistant_task_with_recovery(
                    task,
                    profile=profile,
                    goal="Perform an end-to-end analysis.",
                    max_auto_retries=1,
                    recovery_history=[],
                    progress_callback=progress_events.append,
                )

            rollback = outcome.recovery_attempts[0].get("rollback") if outcome.recovery_attempts else None

            self.assertTrue(outcome.success)
            self.assertEqual(calls["count"], 2)
            self.assertIsInstance(rollback, dict)
            self.assertEqual(rollback.get("moved_count"), 1)
            self.assertTrue(Path(str(rollback.get("manifest"))).is_file())
            moved = rollback.get("moved") or []
            self.assertTrue(Path(str(moved[0]["to"])).exists())
            self.assertTrue(any(event.get("stage") == "rollback" for event in progress_events))

    def test_archive_only_dataset_recommends_prepare_before_review(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset = Path(tmpdir)
            archive = dataset / "suppl" / "GSE_DEMO_RAW.tar"
            filelist = dataset / "suppl" / "filelist.txt"
            member_source = dataset / "tmp_member.bed.gz"
            report = dataset / "assistant" / "reports" / "autopilot_report_old.md"
            archive.parent.mkdir(parents=True)
            report.parent.mkdir(parents=True)
            member_source.write_bytes(b"chr1\t1\t100\tS1\n")
            with tarfile.open(archive, "w") as tar:
                tar.add(member_source, arcname="GSM0001_sample.bed.gz")
            member_source.unlink()
            filelist.write_text(
                "#Archive/File\tName\tTime\tSize\tType\n"
                "Archive\tGSE_DEMO_RAW.tar\t06/18/2026 12:00:00\t1024\tTAR\n"
                "File\tGSM0001_sample.bed.gz\t06/18/2026 12:00:01\t18\tBED\n",
                encoding="utf-8",
            )
            report.write_text("# Old report\n\nNo executable task completed.", encoding="utf-8")

            profile = scan_project_profile(dataset)
            plan = plan_assistant_tasks(profile, goal="Perform an end-to-end analysis.")
            task = next(task for task in plan.tasks if task.key == "prepare_dataset_archives")
            summary = execute_assistant_task(task, profile=profile)
            rescanned = scan_project_profile(dataset)
            extracted_exists = (dataset / "raw_extracted" / "GSE_DEMO_RAW" / "GSM0001_sample.bed.gz").is_file()

        self.assertEqual(profile.compressed_archives, [str(archive.resolve())])
        self.assertEqual(profile.archive_manifest_files, [str(filelist.resolve())])
        self.assertEqual(profile.compressed_archive_inventory["supported_file_count"], 1)
        self.assertEqual(profile.compressed_archive_inventory["format_counts"]["bed.gz"], 1)
        self.assertEqual(plan.recommended_task_key, "prepare_dataset_archives")
        self.assertFalse(any(task.key == "review_results" for task in plan.tasks))
        self.assertEqual(
            [step.task_key for step in plan.workflow_steps[:5]],
            [
                "prepare_dataset_archives",
                "blood_preprocessing",
                "cohort_pipeline",
                "cfdna_analysis",
                "cfdna_visualization",
            ],
        )
        self.assertEqual(plan.workflow_steps[0].status, "next")
        self.assertTrue(all(step.status in {"next", "planned_after_rescan"} for step in plan.workflow_steps[:5]))
        self.assertIn("supported liquid-biopsy", task.rationale)
        self.assertEqual(summary["extracted_files"], 1)
        self.assertTrue(extracted_exists)
        self.assertGreaterEqual(len(rescanned.blood_candidates), 1)

    def test_autopilot_continues_from_archive_preparation_to_real_analysis(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset = Path(tmpdir) / "archive_autopilot_demo"
            archive = dataset / "suppl" / "GSE_DEMO_RAW.tar"
            filelist = dataset / "suppl" / "filelist.txt"
            member_source = dataset / "sample_a.bed"
            dataset.mkdir(parents=True)
            archive.parent.mkdir(parents=True)
            member_source.write_text("chr1\t10\t80\nchr1\t120\t180\n", encoding="utf-8")
            with tarfile.open(archive, "w") as tar:
                tar.add(member_source, arcname="sample_a.bed")
            member_source.unlink()
            filelist.write_text(
                "#Archive/File\tName\tTime\tSize\tType\n"
                "Archive\tGSE_DEMO_RAW.tar\t06/18/2026 12:00:00\t1024\tTAR\n"
                "File\tsample_a.bed\t06/18/2026 12:00:01\t24\tBED\n",
                encoding="utf-8",
            )

            state = self._state()
            state.active_path = str(dataset)
            console = Mock()
            with (
                patch("liquidbiopsy_agent.shell._print_json_block"),
                patch("liquidbiopsy_agent.shell._show_result_interpretation"),
                patch("liquidbiopsy_agent.shell._show_autopilot_trace"),
                patch("liquidbiopsy_agent.shell._print_info"),
            ):
                payload = _run_autopilot(console, state, max_rounds=6)

            rescanned = scan_project_profile(dataset)
            extracted_exists = (dataset / "raw_extracted" / "GSE_DEMO_RAW" / "sample_a.bed").is_file()

        self.assertEqual(payload["completion_status"], "completed")
        self.assertIn("prepare_dataset_archives", payload["executed_task_keys"])
        self.assertIn("blood_preprocessing", payload["executed_task_keys"])
        self.assertIn("cohort_pipeline", payload["executed_task_keys"])
        self.assertIn("cfdna_analysis", payload["executed_task_keys"])
        self.assertTrue(extracted_exists)
        self.assertGreaterEqual(len(rescanned.cfdna_analysis_summary_files), 1)

    def test_autopilot_uses_workflow_priority_order(self) -> None:
        state = self._state()
        dataset_root = tempfile.mkdtemp(prefix="liquid_agent_priority_")
        state.active_path = dataset_root
        console = Mock()
        profile = ProjectProfile(input_path=dataset_root, dataset_root=dataset_root, dataset_name="demo")
        plan = AssistantPlan(
            goal="Perform an end-to-end analysis.",
            tasks=[
                AssistantTask("cfdna_visualization", "Create cfDNA Plots", "", "", "", True),
                AssistantTask("blood_preprocessing", "Preprocess Blood Signals", "", "", "", True),
                AssistantTask("cfdna_analysis", "Analyze cfDNA Downstream Outputs", "", "", "", True),
            ],
            recommended_task_key="cfdna_analysis",
        )
        executed_order: list[str] = []

        def fake_execute(task: AssistantTask, **_: object) -> ExecutionOutcome:
            executed_order.append(task.key)
            return ExecutionOutcome(success=True, task=task, profile=profile, summary={"task": task.key})

        with (
            patch("liquidbiopsy_agent.shell._ensure_assistant_context", return_value=(profile, plan)),
            patch("liquidbiopsy_agent.shell.execute_assistant_task_with_recovery", side_effect=fake_execute),
            patch("liquidbiopsy_agent.shell.scan_project_profile", return_value=profile),
            patch("liquidbiopsy_agent.shell.summarize_project_outputs", return_value={"review_json": "a.json", "review_txt": "a.txt", "top_findings": [], "next_actions": []}),
            patch("liquidbiopsy_agent.shell._write_autopilot_report", return_value="/tmp/report.md"),
            patch("liquidbiopsy_agent.shell._print_json_block"),
            patch("liquidbiopsy_agent.shell._show_result_interpretation"),
            patch("liquidbiopsy_agent.shell._show_autopilot_trace") as mocked_trace,
            patch("liquidbiopsy_agent.shell._print_info"),
        ):
            payload = _run_autopilot(console, state, max_rounds=5)

        self.assertEqual(executed_order, ["blood_preprocessing", "cfdna_analysis", "cfdna_visualization"])
        self.assertEqual(payload["completion_status"], "completed")
        self.assertGreaterEqual(mocked_trace.call_count, 4)

    def test_autopilot_skips_preprocessing_when_reusable_outputs_exist(self) -> None:
        dataset_root = tempfile.mkdtemp(prefix="liquid_agent_reusable_preprocessing_")
        profile = ProjectProfile(
            input_path=dataset_root,
            dataset_root=dataset_root,
            dataset_name="demo",
            preprocessing_summary_files=[
                str(Path(dataset_root) / "preprocessed" / "lpwgs" / "assistant_1" / "preprocessing_summary.json")
            ],
        )
        plan = AssistantPlan(
            goal="Perform an end-to-end analysis.",
            tasks=[
                AssistantTask("blood_preprocessing", "Preprocess Blood Signals", "", "", "", True),
                AssistantTask("cfdna_analysis", "Analyze cfDNA Downstream Outputs", "", "", "", True),
            ],
            recommended_task_key="cfdna_analysis",
        )

        candidates = _autopilot_candidate_tasks(
            plan,
            profile=profile,
            executed_keys=set(),
            failed_keys=set(),
        )

        self.assertEqual([task.key for task in candidates], ["cfdna_analysis"])

    def test_autopilot_working_notes_are_compact_and_not_private_reasoning(self) -> None:
        lines = _autopilot_working_note_lines(
            [
                "Thought: I should inspect hidden chain-of-thought before choosing a task.",
                "A" * 500,
                "private reasoning: this should be transformed into a user-facing decision summary.",
                "This fourth line should be dropped.",
            ]
        )

        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[0].startswith("Decision summary:"))
        self.assertFalse(any("chain-of-thought" in line.lower() for line in lines))
        self.assertFalse(any("private reasoning" in line.lower() for line in lines))
        self.assertLessEqual(max(len(line) for line in lines), 320)

    def test_autopilot_start_run_does_not_rerun_completed_raw_signal_tasks(self) -> None:
        dataset_root = tempfile.mkdtemp(prefix="liquid_agent_completed_raw_signal_")
        profile = ProjectProfile(
            input_path=dataset_root,
            dataset_root=dataset_root,
            dataset_name="demo",
            browser_track_inputs=[str(Path(dataset_root) / "suppl" / "sample.bb")],
            cfdna_raw_signal_analysis_summary_files=[
                str(Path(dataset_root) / "analysis" / "cfdna_raw" / "run" / "cfdna_raw_signal_analysis_summary.json")
            ],
            cfdna_raw_signal_summary_files=[
                str(Path(dataset_root) / "visualisation" / "cfdna_raw" / "run" / "cfdna_raw_signal_summary.json")
            ],
            method_advice_files=[
                str(Path(dataset_root) / "analysis" / "method_advisor" / "run" / "liquid_biopsy_method_advice.json")
            ],
        )
        plan = AssistantPlan(
            goal="continue the analysis",
            tasks=[
                AssistantTask("cfdna_raw_signal_analysis", "Analyze cfDNA Raw Signals", "", "", "", True),
                AssistantTask("cfdna_raw_signal_visualization", "Create cfDNA Raw-Signal Plots", "", "", "", True),
                AssistantTask("liquid_biopsy_method_advisor", "Advise Liquid-Biopsy Methods", "", "", "", True),
            ],
            recommended_task_key=None,
        )

        candidates = _autopilot_candidate_tasks(
            plan,
            profile=profile,
            executed_keys=set(),
            failed_keys=set(),
        )

        self.assertEqual([task.key for task in candidates], [])
        stop_summary = _autopilot_stop_summary(
            plan,
            profile=profile,
            executed_keys={task.key for task in candidates},
            failed_keys=set(),
        )
        self.assertEqual(stop_summary["reason"], "workflow_stabilized")
        self.assertIn("already executed", stop_summary["message"])

    def test_autopilot_continues_after_task_failure(self) -> None:
        state = self._state()
        dataset_root = tempfile.mkdtemp(prefix="liquid_agent_autopilot_failure_")
        state.active_path = dataset_root
        console = Mock()
        profile = ProjectProfile(input_path=dataset_root, dataset_root=dataset_root, dataset_name="demo")
        plan = AssistantPlan(
            goal="Perform an end-to-end analysis.",
            tasks=[
                AssistantTask("blood_preprocessing", "Preprocess Blood Signals", "", "", "", True),
                AssistantTask("cfdna_analysis", "Analyze cfDNA Downstream Outputs", "", "", "", True),
                AssistantTask("cfdna_visualization", "Create cfDNA Plots", "", "", "", True),
            ],
            recommended_task_key="cfdna_analysis",
        )
        executed_order: list[str] = []
        events: list[dict[str, object]] = []

        def fake_execute(task: AssistantTask, **_: object) -> ExecutionOutcome:
            if task.key == "blood_preprocessing":
                return ExecutionOutcome(
                    success=False,
                    task=task,
                    profile=profile,
                    summary=None,
                    recovery_attempts=[{"action": "rescan_and_replan"}],
                    failure={"message": "preprocess failed", "category": "value_error"},
                )
            executed_order.append(task.key)
            return ExecutionOutcome(success=True, task=task, profile=profile, summary={"task": task.key})

        with (
            patch("liquidbiopsy_agent.shell._ensure_assistant_context", return_value=(profile, plan)),
            patch("liquidbiopsy_agent.shell.execute_assistant_task_with_recovery", side_effect=fake_execute),
            patch("liquidbiopsy_agent.shell.scan_project_profile", return_value=profile),
            patch("liquidbiopsy_agent.shell.summarize_project_outputs", return_value={"review_json": "a.json", "review_txt": "a.txt", "top_findings": [], "next_actions": []}),
            patch("liquidbiopsy_agent.shell._write_autopilot_report", return_value="/tmp/report.md"),
            patch("liquidbiopsy_agent.shell._print_json_block"),
            patch("liquidbiopsy_agent.shell._show_result_interpretation"),
            patch("liquidbiopsy_agent.shell._show_recovery_failure"),
            patch("liquidbiopsy_agent.shell._show_autopilot_trace") as mocked_trace,
            patch("liquidbiopsy_agent.shell._print_info"),
        ):
            payload = _run_autopilot(console, state, max_rounds=5, event_callback=events.append)

        self.assertEqual(executed_order, ["cfdna_analysis", "cfdna_visualization"])
        self.assertEqual(payload["completion_status"], "completed_with_skips")
        self.assertEqual(payload["failed_task_keys"], ["blood_preprocessing"])
        self.assertTrue(any(event.get("kind") == "workflow_plan" for event in events))
        self.assertTrue(any(event.get("kind") == "replan_started" for event in events))
        self.assertTrue(any(event.get("kind") == "workflow_replanned" for event in events))
        self.assertTrue(any(event.get("kind") == "workflow_completed" for event in events))
        trace_lines = [args[1] for args, _ in mocked_trace.call_args_list if len(args) >= 2]
        flattened = [line for lines in trace_lines for line in lines]
        self.assertTrue(any("could not be completed automatically" in line for line in flattened))

    def test_autopilot_stops_after_user_cancelled_task(self) -> None:
        state = self._state()
        dataset_root = tempfile.mkdtemp(prefix="liquid_agent_cancelled_")
        state.active_path = dataset_root
        console = Mock()
        profile = ProjectProfile(input_path=dataset_root, dataset_root=dataset_root, dataset_name="demo")
        plan = AssistantPlan(
            goal="Perform an end-to-end analysis.",
            tasks=[
                AssistantTask("blood_preprocessing", "Preprocess Blood Signals", "", "", "", True),
                AssistantTask("cfdna_analysis", "Analyze cfDNA Downstream Outputs", "", "", "", True),
            ],
            recommended_task_key="blood_preprocessing",
        )
        events: list[dict[str, object]] = []

        def fake_execute(task: AssistantTask, **_: object) -> ExecutionOutcome:
            self.assertEqual(task.key, "blood_preprocessing")
            return ExecutionOutcome(
                success=False,
                task=task,
                profile=profile,
                summary=None,
                failure={"message": "cancelled by user", "category": "cancelled"},
            )

        with (
            patch("liquidbiopsy_agent.shell._ensure_assistant_context", return_value=(profile, plan)),
            patch("liquidbiopsy_agent.shell.execute_assistant_task_with_recovery", side_effect=fake_execute),
            patch("liquidbiopsy_agent.shell._print_json_block"),
            patch("liquidbiopsy_agent.shell._show_result_interpretation"),
            patch("liquidbiopsy_agent.shell._show_recovery_failure"),
            patch("liquidbiopsy_agent.shell._show_autopilot_trace"),
            patch("liquidbiopsy_agent.shell._print_info"),
        ):
            payload = _run_autopilot(console, state, max_rounds=5, event_callback=events.append)

        self.assertEqual(payload["completion_status"], "cancelled")
        self.assertEqual(payload["cancelled_task_key"], "blood_preprocessing")
        self.assertEqual(payload["executed_task_keys"], [])
        self.assertTrue(any(event.get("kind") == "task_cancelled" for event in events))
        self.assertFalse(any(event.get("kind") == "replan_started" for event in events))

    def test_autopilot_stops_at_safe_checkpoint_after_successful_task(self) -> None:
        state = self._state()
        dataset_root = tempfile.mkdtemp(prefix="liquid_agent_safe_checkpoint_")
        state.active_path = dataset_root
        console = Mock()
        cancel_event = threading.Event()
        profile = ProjectProfile(input_path=dataset_root, dataset_root=dataset_root, dataset_name="demo")
        plan = AssistantPlan(
            goal="Perform an end-to-end analysis.",
            tasks=[
                AssistantTask("blood_preprocessing", "Preprocess Blood Signals", "", "", "", True),
                AssistantTask("cfdna_analysis", "Analyze cfDNA Downstream Outputs", "", "", "", True),
            ],
            recommended_task_key="blood_preprocessing",
        )
        events: list[dict[str, object]] = []

        def fake_execute(task: AssistantTask, **kwargs: object) -> ExecutionOutcome:
            self.assertEqual(task.key, "blood_preprocessing")
            event = kwargs.get("cancel_event")
            if event is not None:
                event.set()
            return ExecutionOutcome(
                success=True,
                task=task,
                profile=profile,
                summary={
                    "output_dir": str(Path(dataset_root) / "preprocessed"),
                    "summary_json": str(Path(dataset_root) / "preprocessed" / "preprocessing_summary.json"),
                },
                failure=None,
            )

        with (
            patch("liquidbiopsy_agent.shell._ensure_assistant_context", return_value=(profile, plan)),
            patch("liquidbiopsy_agent.shell.execute_assistant_task_with_recovery", side_effect=fake_execute),
            patch("liquidbiopsy_agent.shell._print_json_block") as mocked_print_json,
            patch("liquidbiopsy_agent.shell._show_result_interpretation") as mocked_interpretation,
            patch("liquidbiopsy_agent.shell._show_recovery_failure"),
            patch("liquidbiopsy_agent.shell._show_autopilot_trace"),
            patch("liquidbiopsy_agent.shell._print_info"),
            patch("liquidbiopsy_agent.shell._write_autopilot_report") as mocked_report,
        ):
            payload = _run_autopilot(console, state, max_rounds=5, event_callback=events.append, cancel_event=cancel_event)

        self.assertEqual(payload["completion_status"], "cancelled")
        self.assertEqual(payload["executed_task_keys"], ["blood_preprocessing"])
        self.assertEqual(payload["cancelled_task_key"], "blood_preprocessing")
        self.assertTrue(any(event.get("kind") == "task_completed" for event in events))
        self.assertTrue(any(event.get("kind") == "task_cancelled" for event in events))
        mocked_print_json.assert_not_called()
        mocked_interpretation.assert_not_called()
        mocked_report.assert_not_called()

    def test_preprocessing_cancellation_writes_run_state_without_success_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            raw.mkdir()
            bed = raw / "sample.bed"
            bed.write_text("\n".join(f"chr1\t{i * 100}\t{i * 100 + 50}" for i in range(50)) + "\n", encoding="utf-8")
            out = root / "preprocessed"
            cancel_event = threading.Event()

            def progress(payload: dict[str, object]) -> None:
                if payload.get("stage") == "preprocess_sample_started":
                    cancel_event.set()

            with self.assertRaises(PreprocessingCancelled):
                preprocess_blood_signal_dataset(
                    signal="cfchip_seq",
                    input_dir=raw,
                    input_format="bed",
                    output_dir=out,
                    progress_callback=progress,
                    cancel_event=cancel_event,
                    verbose=False,
                )

            state_path = out / "preprocessing_run_state.json"
            self.assertTrue(state_path.is_file())
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["status"], "cancelled")
            self.assertFalse((out / "preprocessing_summary.json").exists())
            self.assertFalse(any(out.glob("intervals/*.partial")))

    def test_preprocessing_cancellation_preserves_previous_resume_samples(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            raw.mkdir()
            (raw / "already_done.bed").write_text("chr1\t1\t50\n", encoding="utf-8")
            out = root / "preprocessed"
            intervals = out / "intervals"
            intervals.mkdir(parents=True)
            (intervals / "already_done.bed.gz").write_bytes(b"placeholder")
            (out / "preprocessing_run_state.json").write_text(
                json.dumps(
                    {
                        "status": "cancelled",
                        "signal": "cfchip_seq",
                        "output_dir": str(out),
                        "samples_completed": ["already_done"],
                    }
                ),
                encoding="utf-8",
            )
            cancel_event = threading.Event()
            cancel_event.set()

            with self.assertRaises(PreprocessingCancelled):
                preprocess_blood_signal_dataset(
                    signal="cfchip_seq",
                    input_dir=raw,
                    input_format="bed",
                    output_dir=out,
                    cancel_event=cancel_event,
                    verbose=False,
                )

            state = json.loads((out / "preprocessing_run_state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["status"], "cancelled")
            self.assertIn("already_done", state["samples_completed"])
            self.assertFalse((out / "preprocessing_summary.json").exists())

    def test_preprocessing_cancellation_after_sample_does_not_start_next_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            raw.mkdir()
            (raw / "sample_a.bed").write_text("chr1\t1\t50\n", encoding="utf-8")
            (raw / "sample_b.bed").write_text("chr1\t100\t150\n", encoding="utf-8")
            out = root / "preprocessed"
            cancel_event = threading.Event()

            def progress(payload: dict[str, object]) -> None:
                if payload.get("stage") == "preprocess_sample_completed":
                    cancel_event.set()

            with self.assertRaises(PreprocessingCancelled):
                preprocess_blood_signal_dataset(
                    signal="cfchip_seq",
                    input_dir=raw,
                    input_format="bed",
                    output_dir=out,
                    progress_callback=progress,
                    cancel_event=cancel_event,
                    verbose=False,
                )

            state = json.loads((out / "preprocessing_run_state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["status"], "cancelled")
            self.assertEqual(state["samples_completed"], ["sample_a"])
            self.assertTrue((out / "intervals" / "sample_a.bed.gz").is_file())
            self.assertFalse((out / "intervals" / "sample_b.bed.gz").exists())
            self.assertFalse((out / "preprocessing_summary.json").exists())

    def test_preprocessing_plan_reuses_incomplete_run_state_for_continue(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            raw.mkdir()
            (raw / "sample.bed").write_text("chr1\t1\t50\n", encoding="utf-8")
            output_dir = root / "preprocessed" / "cfchip_seq" / "assistant_old"
            output_dir.mkdir(parents=True)
            state_path = output_dir / "preprocessing_run_state.json"
            state_path.write_text(
                json.dumps(
                    {
                        "status": "cancelled",
                        "signal": "cfchip_seq",
                        "output_dir": str(output_dir),
                        "samples_completed": ["sample"],
                    }
                ),
                encoding="utf-8",
            )
            profile = scan_project_profile(root)

            task = _recommended_preprocessing_task(profile)

            self.assertIsNotNone(task)
            self.assertEqual(Path(task.parameters["output_dir"]), output_dir)
            self.assertTrue(any("Resuming incomplete preprocessing" in note for note in task.notes))

    def test_preprocessing_restart_discards_incomplete_checkpoint_before_running(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            raw.mkdir()
            (raw / "sample.bed").write_text("chr1\t1\t50\n", encoding="utf-8")
            output_dir = root / "preprocessed" / "cfchip_seq" / "assistant_old"
            stale_interval_dir = output_dir / "intervals"
            stale_interval_dir.mkdir(parents=True)
            (stale_interval_dir / "sample.bed.gz.partial").write_text("partial", encoding="utf-8")
            (output_dir / "preprocessing_run_state.json").write_text(
                json.dumps(
                    {
                        "status": "cancelled",
                        "signal": "cfchip_seq",
                        "output_dir": str(output_dir),
                        "samples_completed": ["sample"],
                    }
                ),
                encoding="utf-8",
            )
            profile = scan_project_profile(root)

            task = _recommended_preprocessing_task(profile, goal="重新开始，清除中间结果")

            self.assertIsNotNone(task)
            assert task is not None
            self.assertIn("_discard_incomplete_preprocessing_states", task.parameters)
            result = execute_assistant_task(task, profile=profile)

            self.assertFalse(output_dir.exists())
            self.assertEqual(result["samples_processed"], 1)
            self.assertTrue(Path(result["summary_json"]).is_file())

    def test_deterministic_autopilot_choice_prefers_missing_analysis_before_visualisation(self) -> None:
        profile = ProjectProfile(
            input_path="/tmp/demo",
            dataset_root="/tmp/demo",
            dataset_name="demo",
            blood_feature_dirs=["/tmp/demo/features/blood"],
            cfdna_analysis_summary_files=[],
            visualization_summary_files=[],
        )
        candidates = [
            AssistantTask("cfdna_visualization", "Create cfDNA Plots", "", "", "", True),
            AssistantTask("cfdna_analysis", "Analyze cfDNA Downstream Outputs", "", "", "", True),
        ]
        chosen, trace = _deterministic_autopilot_choice(candidates, profile=profile, executed_keys=set())
        self.assertEqual(chosen.key, "cfdna_analysis")
        self.assertTrue(any("Reusable blood/cfDNA feature stores are already available." in line for line in trace))

    def test_deterministic_autopilot_choice_respects_signal_informed_recommendation(self) -> None:
        profile = ProjectProfile(
            input_path="/tmp/demo",
            dataset_root="/tmp/demo",
            dataset_name="demo",
            region_signal_tables=["/tmp/demo/regions.tsv"],
        )
        candidates = [
            AssistantTask("cfdna_raw_signal_analysis", "Analyze cfDNA Raw Signals", "", "", "", True),
            AssistantTask(
                "liquid_biopsy_method_advisor",
                "Advise Liquid-Biopsy Methods",
                "Content-derived result signals are present, so the assistant should compare focused follow-up methods.",
                "",
                "",
                True,
                notes=["Signal-aware query: cfDNA methylation grouped effects"],
            ),
        ]
        chosen, trace = _deterministic_autopilot_choice(
            candidates,
            profile=profile,
            executed_keys=set(),
            recommended_task_key="liquid_biopsy_method_advisor",
        )
        self.assertEqual(chosen.key, "liquid_biopsy_method_advisor")
        self.assertTrue(any("content-derived result signals" in line for line in trace))

    def test_deterministic_autopilot_choice_does_not_overprioritize_plain_recommendation(self) -> None:
        profile = ProjectProfile(
            input_path="/tmp/demo",
            dataset_root="/tmp/demo",
            dataset_name="demo",
            blood_feature_dirs=["/tmp/demo/features/blood"],
        )
        candidates = [
            AssistantTask("cfdna_visualization", "Create cfDNA Plots", "", "", "", True),
            AssistantTask("cfdna_analysis", "Analyze cfDNA Downstream Outputs", "", "", "", True),
        ]
        chosen, _trace = _deterministic_autopilot_choice(
            candidates,
            profile=profile,
            executed_keys=set(),
            recommended_task_key="cfdna_visualization",
        )
        self.assertEqual(chosen.key, "cfdna_analysis")

    def test_llm_autopilot_choice_falls_back_when_json_is_invalid(self) -> None:
        state = self._state()
        state.llm_provider = "gemini"
        plan = AssistantPlan(goal="Perform an end-to-end analysis.", tasks=[], recommended_task_key=None)
        profile = ProjectProfile(input_path="/tmp/demo", dataset_root="/tmp/demo", dataset_name="demo")
        candidates = [
            AssistantTask("cfdna_analysis", "Analyze cfDNA Downstream Outputs", "", "", "", True),
            AssistantTask("cfdna_visualization", "Create cfDNA Plots", "", "", "", True),
        ]
        deterministic_choice = candidates[0]
        deterministic_trace = ["I will run analysis next."]
        fake_client = Mock()
        fake_client.enabled = True
        fake_client.complete.return_value = "not valid json"
        with patch.object(ShellState, "llm_client", return_value=fake_client):
            chosen, trace = _llm_autopilot_choice(
                state=state,
                plan=plan,
                profile=profile,
                candidates=candidates,
                executed_runs=[],
                failed_runs=[],
                deterministic_choice=deterministic_choice,
                deterministic_trace=deterministic_trace,
            )
        self.assertEqual(chosen.key, "cfdna_analysis")
        self.assertEqual(trace, deterministic_trace)

    def test_autopilot_report_records_partial_output_rollback_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset = Path(tmpdir)
            manifest = dataset / "assistant" / "rollback" / "demo" / "rollback_manifest.json"
            review_json = dataset / "assistant" / "reviews" / "assistant_review_demo.json"
            review_txt = dataset / "assistant" / "reviews" / "assistant_review_demo.txt"
            manifest.parent.mkdir(parents=True)
            review_json.parent.mkdir(parents=True)
            manifest.write_text("{}", encoding="utf-8")
            review_json.write_text("{}", encoding="utf-8")
            review_txt.write_text("review", encoding="utf-8")
            state = self._state()
            state.active_path = str(dataset)
            state.assistant_goal = "Test rollback reporting"
            profile = ProjectProfile(input_path=str(dataset), dataset_root=str(dataset), dataset_name="demo")
            report_path = _write_autopilot_report(
                state,
                profile=profile,
                executed_runs=[],
                failed_runs=[
                    {
                        "task_key": "cfdna_analysis",
                        "title": "Analyze cfDNA Downstream Outputs",
                        "message": "synthetic failure",
                        "category": "value_error",
                        "recovery_attempts": [
                            {
                                "action": "rescan_and_replan",
                                "rollback": {"manifest": str(manifest), "moved_count": 1},
                            }
                        ],
                    }
                ],
                review_summary={"review_json": str(review_json), "review_txt": str(review_txt)},
            )
            text = Path(report_path).read_text(encoding="utf-8")

        self.assertIn("Partial output rollback", text)
        self.assertIn(str(manifest), text)
        self.assertIn("Associated Generated Files", text)
        self.assertIn("liquid-agent-associated-files-v1", text)
        self.assertIn(str(review_json), text)
        self.assertIn(str(review_txt), text)

    def test_autopilot_report_embeds_generated_result_tables_as_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset = Path(tmpdir)
            result_dir = dataset / "analysis" / "cfdna_raw" / "assistant_demo"
            review_dir = dataset / "assistant" / "reviews"
            result_dir.mkdir(parents=True)
            review_dir.mkdir(parents=True)
            summary_csv = result_dir / "sample_summary.csv"
            metrics_json = result_dir / "run_metrics.json"
            review_json = review_dir / "assistant_review_demo.json"
            review_txt = review_dir / "assistant_review_demo.txt"
            summary_csv.write_text("sample,total_fragments,mean_length\nS1,120,167.2\nS2,98,171.4\n", encoding="utf-8")
            metrics_json.write_text('{"samples": 2, "status": "complete"}', encoding="utf-8")
            review_json.write_text("{}", encoding="utf-8")
            review_txt.write_text("review", encoding="utf-8")
            state = self._state()
            state.active_path = str(dataset)
            state.assistant_goal = "Embed result tables"
            profile = ProjectProfile(input_path=str(dataset), dataset_root=str(dataset), dataset_name="demo")
            report_path = _write_autopilot_report(
                state,
                profile=profile,
                executed_runs=[
                    {
                        "task_key": "cfdna_raw_signal_analysis",
                        "title": "Analyze cfDNA Raw Signals",
                        "summary_excerpt": "Generated raw-signal summaries.",
                        "generated_files": [str(summary_csv), str(metrics_json)],
                    }
                ],
                failed_runs=[],
                review_summary={"review_json": str(review_json), "review_txt": str(review_txt)},
            )
            text = Path(report_path).read_text(encoding="utf-8")

        self.assertIn("## Key Result Tables", text)
        self.assertIn("### Sample Summary", text)
        self.assertIn("| sample | total_fragments | mean_length |", text)
        self.assertIn("| S1 | 120 | 167.2 |", text)
        self.assertIn("### Run Metrics", text)
        self.assertIn("| Field | Value |", text)
        self.assertIn("| samples | 2 |", text)

    def test_autopilot_report_discovers_tables_and_figures_from_output_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset = Path(tmpdir)
            output_dir = dataset / "analysis" / "cfdna_raw" / "assistant_demo" / "browser_tracks"
            review_dir = dataset / "assistant" / "reviews"
            output_dir.mkdir(parents=True)
            review_dir.mkdir(parents=True)
            manifest = output_dir / "cfdna_raw_browser_tracks__manifest.csv"
            density = output_dir / "cfdna_raw_browser_tracks__representative_density.png"
            review_json = review_dir / "assistant_review_demo.json"
            review_txt = review_dir / "assistant_review_demo.txt"
            manifest.write_text("sample_id,track_type,n_intervals\nBH01,bigBed,120\n", encoding="utf-8")
            density.write_bytes(b"\x89PNG\r\n\x1a\n")
            review_json.write_text("{}", encoding="utf-8")
            review_txt.write_text("review", encoding="utf-8")
            state = self._state()
            state.active_path = str(dataset)
            state.assistant_goal = "Discover output-dir artifacts"
            profile = ProjectProfile(input_path=str(dataset), dataset_root=str(dataset), dataset_name="demo")
            report_path = _write_autopilot_report(
                state,
                profile=profile,
                executed_runs=[
                    {
                        "task_key": "cfdna_raw_signal_analysis",
                        "title": "Analyze cfDNA Raw Signals",
                        "summary_excerpt": "Generated browser-track summaries.",
                        "output_dir": str(output_dir),
                    }
                ],
                failed_runs=[],
                review_summary={"review_json": str(review_json), "review_txt": str(review_txt)},
            )
            text = Path(report_path).read_text(encoding="utf-8")

        self.assertIn("## Key Result Tables", text)
        self.assertIn("### Cfdna Raw Browser Tracks  Manifest", text)
        self.assertIn("| sample_id | track_type | n_intervals |", text)
        self.assertIn("| BH01 | bigBed | 120 |", text)
        self.assertIn("## Key Result Figures", text)
        self.assertIn("![Cfdna Raw Browser Tracks  Representative Density]", text)

    def test_autopilot_report_discovers_existing_generated_result_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset = Path(tmpdir)
            table_dir = dataset / "visualisation" / "cfdna" / "run_new"
            review_dir = dataset / "assistant" / "reviews"
            table_dir.mkdir(parents=True)
            review_dir.mkdir(parents=True)
            existing_table = table_dir / "cfdna_smoke_table.csv"
            review_json = review_dir / "assistant_review_demo.json"
            review_txt = review_dir / "assistant_review_demo.txt"
            existing_table.write_text("sample_id,score,status\nS1,0.81,case\nS2,0.19,control\n", encoding="utf-8")
            review_json.write_text("{}", encoding="utf-8")
            review_txt.write_text("review", encoding="utf-8")
            state = self._state()
            state.active_path = str(dataset)
            state.assistant_goal = "Discover existing generated tables"
            profile = ProjectProfile(input_path=str(dataset), dataset_root=str(dataset), dataset_name="demo")
            report_path = _write_autopilot_report(
                state,
                profile=profile,
                executed_runs=[
                    {
                        "task_key": "cfdna_visualization",
                        "title": "Create cfDNA Plots",
                        "summary_excerpt": "Refreshed visual outputs.",
                    }
                ],
                failed_runs=[],
                review_summary={"review_json": str(review_json), "review_txt": str(review_txt)},
            )
            text = Path(report_path).read_text(encoding="utf-8")

        self.assertIn("## Key Result Tables", text)
        self.assertIn("### Cfdna Smoke Table", text)
        self.assertIn("| sample_id | score | status |", text)
        self.assertIn("| S1 | 0.81 | case |", text)

    def test_autopilot_report_embeds_method_advice_evaluation_content(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset = Path(tmpdir)
            review_dir = dataset / "assistant" / "reviews"
            review_dir.mkdir(parents=True)
            review_json = review_dir / "assistant_review_demo.json"
            review_txt = review_dir / "assistant_review_demo.txt"
            review_json.write_text("{}", encoding="utf-8")
            review_txt.write_text("review", encoding="utf-8")
            state = self._state()
            state.active_path = str(dataset)
            state.assistant_goal = "Report method advice content"
            profile = ProjectProfile(input_path=str(dataset), dataset_root=str(dataset), dataset_name="demo")
            report_path = _write_autopilot_report(
                state,
                profile=profile,
                executed_runs=[],
                failed_runs=[],
                review_summary={"review_json": str(review_json), "review_txt": str(review_txt)},
                result_evaluation={
                    "evaluation_id": "result_evaluation_001",
                    "scientific_signal": "usable_downstream_signal",
                    "qc_status": "pass",
                    "main_findings": ["Method-advice report parsed; top methods include MethylBERT."],
                    "recommended_followups": ["only pursue optional external methods after preparing resources"],
                    "pending_analysis_concepts": [
                        {
                            "modality": "methylation",
                            "question": "Which methylation feature family still needs follow-up?",
                            "recommended_task_keys": ["liquid_biopsy_method_advisor"],
                        }
                    ],
                    "actioned_analysis_concepts": [
                        {
                            "modality": "methylation",
                            "question": "Do the top methylation features separate the labelled groups?",
                            "actioned_by_task_keys": ["cfdna_visualization"],
                            "verification_status": "verified",
                        }
                    ],
                    "blocked_analysis_concepts": [
                        {
                            "modality": "methylation",
                            "question": "Can the failed grouped methylation follow-up be completed?",
                            "blocked_task_keys": ["cfdna_analysis"],
                        }
                    ],
                    "method_advice": [
                        {
                            "query": "cfDNA methylation grouped effects",
                            "top_methods": [
                                {
                                    "title": "MethylBERT",
                                    "key": "methylbert_read_level_deconvolution",
                                    "availability": "external_runtime_needs_resources",
                                }
                            ],
                            "resource_limited_methods": [
                                {
                                    "title": "MethylBERT",
                                    "key": "methylbert_read_level_deconvolution",
                                }
                            ],
                        }
                    ],
                },
                plan_ledger_summary={
                    "ledger_root": str(dataset / "assistant" / "ledger"),
                    "plan_count": 2,
                    "run_count": 3,
                    "result_evaluation_count": 2,
                    "analysis_concept_book_path": str(dataset / "assistant" / "ledger" / "analysis_concept_book.json"),
                    "concept_memory": {
                        "total_unique_concepts": 3,
                        "counts": {"pending": 1, "actioned": 1, "blocked": 1, "generated": 0},
                        "concepts": [
                            {
                                "state": "blocked",
                                "modality": "methylation",
                                "question": "Can the failed grouped methylation follow-up be completed?",
                            },
                            {
                                "state": "pending",
                                "modality": "methylation",
                                "question": "Which methylation feature family still needs follow-up?",
                            },
                        ],
                    },
                    "plan_history": [
                        {
                            "plan_id": "plan_002",
                            "recommended_task_key": "cfdna_visualization",
                            "why_this_plan_is_new": "Result-driven concept memory changed.",
                            "plan_novelty": {
                                "concept_memory_delta": {
                                    "changed": True,
                                    "count_changes": {
                                        "pending": {"previous": 0, "current": 1},
                                        "blocked": {"previous": 0, "current": 1},
                                    },
                                    "added_concepts": ["methylation_label_effect_a"],
                                    "removed_concepts": [],
                                    "state_changes": [],
                                }
                            },
                        }
                    ],
                },
            )
            text = Path(report_path).read_text(encoding="utf-8")

        self.assertIn("Method-advice content", text)
        self.assertIn("Pending analysis concepts", text)
        self.assertIn("Which methylation feature family still needs follow-up?", text)
        self.assertIn("Actioned analysis concepts", text)
        self.assertIn("via cfdna_visualization [verified]", text)
        self.assertIn("Blocked analysis concepts", text)
        self.assertIn("after cfdna_analysis", text)
        self.assertIn("Analysis concept book:", text)
        self.assertIn("Concept memory: total=3, pending=1, actioned=1, blocked=1", text)
        self.assertIn("concept-memory delta: pending 0->1; blocked 0->1; added methylation_label_effect_a", text)
        self.assertIn("[blocked] methylation: Can the failed grouped methylation follow-up be completed?", text)
        self.assertIn("cfDNA methylation grouped effects", text)
        self.assertIn("MethylBERT [external_runtime_needs_resources]", text)
        self.assertIn("resource-limited optional methods", text)

    def test_grounded_next_actions_use_concept_memory(self) -> None:
        actions = _grounded_autopilot_next_actions(
            review_summary={"next_actions": ["Review generated tables."]},
            result_evaluation={"recommended_followups": ["Run a generic methylation follow-up."]},
            stop_summary={"next_actions": ["Continue from the latest results."]},
            report_path="/tmp/autopilot_report.md",
            failed_runs=[],
            plan_ledger_summary={
                "concept_memory": {
                    "total_unique_concepts": 2,
                    "counts": {"pending": 1, "blocked": 1, "actioned": 0},
                    "concepts": [
                        {
                            "state": "blocked",
                            "question": "Can the grouped methylation follow-up be completed?",
                            "blocked_task_keys": ["cfdna_analysis"],
                        },
                        {
                            "state": "pending",
                            "question": "Should fragment-size statistics be visualized by case status?",
                            "recommended_task_keys": ["cfdna_raw_signal_analysis"],
                        },
                    ],
                }
            },
        )

        joined = "\n".join(actions)
        self.assertIn("blocked result-driven follow-up", joined)
        self.assertIn("grouped methylation", joined)
        self.assertIn("pending result-driven follow-up", joined)
        self.assertIn("fragment-size statistics", joined)

    def test_autopilot_report_embeds_nested_module_result_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset = Path(tmpdir)
            result_dir = dataset / "analysis" / "cfdna_raw" / "assistant_demo" / "browser_tracks"
            review_dir = dataset / "assistant" / "reviews"
            result_dir.mkdir(parents=True)
            review_dir.mkdir(parents=True)
            type_summary = result_dir / "cfdna_raw_browser_tracks__type_summary.csv"
            review_json = review_dir / "assistant_review_demo.json"
            review_txt = review_dir / "assistant_review_demo.txt"
            type_summary.write_text("track_type,n_files\nbigBed,5\n", encoding="utf-8")
            review_json.write_text("{}", encoding="utf-8")
            review_txt.write_text("review", encoding="utf-8")
            state = self._state()
            state.active_path = str(dataset)
            profile = ProjectProfile(input_path=str(dataset), dataset_root=str(dataset), dataset_name="demo")
            report_path = _write_autopilot_report(
                state,
                profile=profile,
                executed_runs=[
                    {
                        "task_key": "cfdna_raw_signal_analysis",
                        "title": "Analyze cfDNA Raw Signals",
                        "summary_excerpt": "Generated browser-track summaries.",
                        "generated_files": _collect_generated_file_paths(
                            {
                                "modules": {
                                    "browser_tracks": {
                                        "type_summary_csv": str(type_summary),
                                    }
                                }
                            }
                        ),
                    }
                ],
                failed_runs=[],
                review_summary={"review_json": str(review_json), "review_txt": str(review_txt)},
            )
            text = Path(report_path).read_text(encoding="utf-8")

        self.assertIn("### Cfdna Raw Browser Tracks  Type Summary", text)
        self.assertIn("| track_type | n_files |", text)
        self.assertIn("| bigBed | 5 |", text)

    def test_metadata_command_use_and_ignore_updates_session_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dataset = Path(tmpdir)
            metadata = dataset / "metadata.csv"
            metadata.write_text("sample_id,condition\nS01,case\nS02,control\n", encoding="utf-8")
            state = self._state()
            state.active_path = str(dataset)
            with patch.dict(os.environ, {"LIQUID_BIOPSY_DATA_ROOT": str(dataset)}):
                _handle_metadata_command(Mock(), state, f'/metadata use "{metadata}" sample_id condition')
                self.assertFalse(state.metadata_ignored)
                self.assertEqual(state.metadata_override["labels_table"], str(metadata.resolve()))
                self.assertEqual(state.metadata_override["labels_sample_col"], "sample_id")
                self.assertEqual(state.metadata_override["labels_label_col"], "condition")

                _handle_metadata_command(Mock(), state, "/metadata ignore")

        self.assertTrue(state.metadata_ignored)
        self.assertEqual(state.metadata_override, {})


if __name__ == "__main__":
    unittest.main()
