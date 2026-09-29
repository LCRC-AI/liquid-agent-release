from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SessionCreate(BaseModel):
    """Create a browser session for guided runs."""

    data_root: str | None = Field(
        default=None,
        description="If set, assigns LIQUID_BIOPSY_DATA_ROOT for this process (local single-user).",
    )
    conversation_id: str | None = Field(default=None, min_length=1, max_length=256)


class SessionResponse(BaseModel):
    session_id: str
    data_root: str
    active_path: str | None = None
    data_sources: list[dict[str, Any]] = Field(default_factory=list)
    assistant_goal: str = ""
    fasta_path: str | None = None
    mode: str = "assistant"
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_base_url: str | None = None
    current_phase: str = "idle"


class DatasetSetRequest(BaseModel):
    """Path relative to data root or absolute path inside data root."""

    path: str = Field(..., description="Dataset path under LIQUID_BIOPSY_DATA_ROOT")


class PlanRequest(BaseModel):
    goal: str = Field(default="", description="High-level assistant goal (natural language ok).")


class ChatRequest(BaseModel):
    image_paths: list[str] = Field(default_factory=list, max_length=4)
    message: str = Field(..., description="Natural-language message for chat, guidance, or task routing.")
    thread_id: str | None = Field(
        default=None,
        description="Stable conversation identifier used by the shared LangGraph checkpoint store.",
    )


class SkillIngestRequest(BaseModel):
    source: str = Field(..., description="Local file, directory, uploaded file path, or URL to distill into a professional skill.")
    title: str | None = Field(default=None, description="Optional title for the distilled skill.")
    skill_id: str | None = Field(default=None, description="Optional stable skill identifier.")
    domains: list[str] | None = Field(default=None, description="Optional biomedical domains for routing, for example cfDNA or methylation.")


class SkillRememberRequest(BaseModel):
    note: str = Field(..., description="Professional observation or workflow habit to store as reusable skill memory.")
    domains: list[str] | None = Field(default=None, description="Optional domains for the observation.")
    memory_type: str = Field(
        default="professional",
        description="Memory category: professional for expert practice notes, personal for user-specific workflow preferences.",
    )


class MethodAdviceRequest(BaseModel):
    query: str = Field(default="", description="Natural-language method/tool question or signal focus.")
    write_report: bool = Field(default=False, description="Write JSON/Markdown method-advice artifacts for the current session.")
    limit: int = Field(default=12, ge=1, le=50, description="Maximum number of matched methods to return.")


class JobSummary(BaseModel):
    job_id: str
    session_id: str
    kind: str
    status: str
    created_at: str
    finished_at: str | None = None
    error: str | None = None
    result: dict[str, Any] | None = None
