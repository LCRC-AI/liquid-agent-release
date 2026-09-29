"""Stable Python entry points for web UI and external automation.

Prefer importing from here (or directly from the listed modules) instead of
shell REPL helpers or undocumented ``scripts/run_*`` command strings.
"""

from liquidbiopsy_agent.agent.assistant import (
    AssistantPlan,
    AssistantTask,
    ExecutionOutcome,
    ProjectProfile,
    execute_assistant_task_with_recovery,
    plan_assistant_tasks,
    scan_project_profile,
    summarize_project_outputs,
)
from liquidbiopsy_agent.pipeline.pipeline import build_pipeline, resume_pipeline
from liquidbiopsy_agent.utils.storage import (
    get_analysis_root,
    get_data_root,
    get_experiments_root,
    get_models_root,
    get_preprocessing_root,
    get_visualisation_root,
    resolve_data_path,
)

__all__ = [
    "AssistantPlan",
    "AssistantTask",
    "ExecutionOutcome",
    "ProjectProfile",
    "build_pipeline",
    "execute_assistant_task_with_recovery",
    "get_analysis_root",
    "get_data_root",
    "get_experiments_root",
    "get_models_root",
    "get_preprocessing_root",
    "get_visualisation_root",
    "plan_assistant_tasks",
    "resume_pipeline",
    "resolve_data_path",
    "scan_project_profile",
    "summarize_project_outputs",
]
