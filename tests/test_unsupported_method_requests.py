"""Unsupported upgrade branches must fail before staging or changing a plan."""
from pathlib import Path
from threading import Event

import pytest
from pydantic import ValidationError

from liquidbiopsy_agent.agent.assistant import AssistantPlan
from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
from liquidbiopsy_agent.shell import ShellState


def _configuration(root: Path, route: str):
    if route == "peaks":
        from test_cfrna_peak_calling import fixture_manifest
        path, body = fixture_manifest(root)
        return path.parent, "configure_cfrna_peaks", body
    if route == "dreams":
        from test_dreams_task_integration import fixture
        source, spec = fixture(root)
        return source, "configure_read_error_model", spec.model_dump(mode="json")
    if route == "cna":
        from test_cna_monitoring_task_integration import configuration
        source, spec = configuration(root)
        return source, "configure_cna_monitoring", spec.model_dump(mode="json")
    from test_multiomics_task_integration import source
    method = ("multiomics_factor_model" if route == "mofa"
              else "multiomics_supervised_integration")
    spec, path = source(root / "source", method)
    return path.parent, "configure_multiomics", {**spec.model_dump(mode="json"), "view_order": list(spec.views)}


@pytest.mark.parametrize("route,unsupported", [
    ("peaks", {"method_id": "cfrna_peak_cnn"}),
    ("peaks", {"cnn_filter": True}),
    ("dreams", {"kind": "indel"}),
    ("mofa", {"likelihood": "poisson"}),
    ("mofa", {"groups": ["group_a", "group_b"]}),
    ("mofa", {"infer_held_out_factors": True}),
    ("diablo", {"allow_missing_blocks": True}),
    ("diablo", {"prediction_distance": "mahalanobis"}),
    ("diablo", {"weighted_votes": True}),
    ("diablo", {"initialization_profile": "source_with_restart"}),
    ("cna", {"original_svm": True}),
])
def test_unsupported_request_keeps_inputs_results_and_previous_plan(tmp_path, route, unsupported):
    source, name, contract = _configuration(tmp_path, route)
    # Include a readable existing result: rejecting a new request must not reset it.
    result = source / "earlier_report.md"
    result.write_text("# Earlier research result\nExisting evidence remains available.\n")
    before = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    old_plan = AssistantPlan(goal="Review the previous completed research.", tasks=[], recommended_task_key=None)
    state = ShellState(active_path=str(source), assistant_plan=old_plan)
    events = []
    tool = ScientificTools(state=state, graph=None, thread_id="unsupported-request",
                           emit=events.append, cancel_event=Event(), artifacts=[str(result)])
    with pytest.raises(ValidationError):
        tool.call(name, {"contract": {**contract, **unsupported}})
    assert state.assistant_plan is old_plan
    assert not tool.runs and not tool.plan_changed and not tool.workspace_changed
    assert tool.artifacts == {str(result)}
    assert not events  # Rejected before staging/progress or a worker can start.
    assert before == {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
