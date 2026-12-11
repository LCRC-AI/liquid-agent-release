"""LiquidBiopsy Agent package."""

__all__ = [
    "cli",
    "pipeline",
    "agent",
    "multimodal",
    "preprocessing",
    "methods",
    "scan_project_profile",
    "plan_assistant_tasks",
    "summarize_project_outputs",
    "run_liquidbiopsy_assistant",
    "run_liquid_agent_shell",
    "list_supported_blood_preprocessing_specs",
    "plan_blood_preprocessing",
    "preprocess_blood_signal_dataset",
    "list_liquid_biopsy_methods",
    "recommend_liquid_biopsy_methods",
    "write_method_advice_report",
    "list_feature_specs",
    "compile_user_analysis_idea",
    "build_liquid_biopsy_data_state",
]


def scan_project_profile(*args, **kwargs):
    from .agent.assistant import scan_project_profile as _scan_project_profile

    return _scan_project_profile(*args, **kwargs)


def plan_assistant_tasks(*args, **kwargs):
    from .agent.assistant import plan_assistant_tasks as _plan_assistant_tasks

    return _plan_assistant_tasks(*args, **kwargs)


def summarize_project_outputs(*args, **kwargs):
    from .agent.assistant import summarize_project_outputs as _summarize_project_outputs

    return _summarize_project_outputs(*args, **kwargs)


def run_liquidbiopsy_assistant(*args, **kwargs):
    from .agent.assistant import run_liquidbiopsy_assistant as _run_liquidbiopsy_assistant

    return _run_liquidbiopsy_assistant(*args, **kwargs)


def run_liquid_agent_shell(*args, **kwargs):
    from .shell import run_liquid_agent_shell as _run_liquid_agent_shell

    return _run_liquid_agent_shell(*args, **kwargs)


def list_supported_blood_preprocessing_specs(*args, **kwargs):
    from .preprocessing import (
        list_supported_blood_preprocessing_specs as _list_supported_blood_preprocessing_specs,
    )

    return _list_supported_blood_preprocessing_specs(*args, **kwargs)


def plan_blood_preprocessing(*args, **kwargs):
    from .preprocessing import plan_blood_preprocessing as _plan_blood_preprocessing

    return _plan_blood_preprocessing(*args, **kwargs)


def preprocess_blood_signal_dataset(*args, **kwargs):
    from .preprocessing import preprocess_blood_signal_dataset as _preprocess_blood_signal_dataset

    return _preprocess_blood_signal_dataset(*args, **kwargs)


def list_liquid_biopsy_methods(*args, **kwargs):
    from .methods import list_liquid_biopsy_methods as _list_liquid_biopsy_methods

    return _list_liquid_biopsy_methods(*args, **kwargs)


def recommend_liquid_biopsy_methods(*args, **kwargs):
    from .methods import recommend_liquid_biopsy_methods as _recommend_liquid_biopsy_methods

    return _recommend_liquid_biopsy_methods(*args, **kwargs)


def write_method_advice_report(*args, **kwargs):
    from .methods import write_method_advice_report as _write_method_advice_report

    return _write_method_advice_report(*args, **kwargs)


def list_feature_specs(*args, **kwargs):
    from .agent.feature_book import list_feature_specs as _list_feature_specs

    return _list_feature_specs(*args, **kwargs)


def compile_user_analysis_idea(*args, **kwargs):
    from .agent.feature_book import compile_user_analysis_idea as _compile_user_analysis_idea

    return _compile_user_analysis_idea(*args, **kwargs)


def build_liquid_biopsy_data_state(*args, **kwargs):
    from .agent.data_state import build_liquid_biopsy_data_state as _build_liquid_biopsy_data_state

    return _build_liquid_biopsy_data_state(*args, **kwargs)
