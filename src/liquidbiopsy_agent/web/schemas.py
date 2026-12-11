from __future__ import annotations

from typing import Any, Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class SessionCreate(BaseModel):
    """Create a browser session for guided runs."""

    data_root: str | None = Field(
        default=None,
        description="If set, assigns LIQUID_BIOPSY_DATA_ROOT for this process (local single-user).",
    )
    conversation_id: str | None = Field(default=None, min_length=1, max_length=256)
    initial_source_path: str | None = Field(default=None, min_length=1, pattern=r"\S")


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
    model_config = ConfigDict(extra="forbid")
    image_paths: list[str] = Field(default_factory=list, max_length=4)
    attachment_ids: list[Annotated[str, Field(pattern=r"^upload:[0-9a-f]{32}$")]] = Field(default_factory=list, max_length=16)
    message: str = Field(..., description="Natural-language message for chat, guidance, or task routing.")
    thread_id: str | None = Field(
        default=None,
        description="Stable conversation identifier used by the shared LangGraph checkpoint store.",
    )

    @field_validator("attachment_ids")
    @classmethod
    def unique_upload_ids(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("Select distinct uploaded attachments.")
        return value


class FigureExportRequest(BaseModel):
    """Presentation-only export of one registered, owned scientific PNG."""
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    thread_id: str = Field(min_length=1, max_length=256)
    path: str = Field(min_length=1, max_length=4096)
    scene_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    image_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    format: Literal["png", "svg", "pdf"] = "png"
    dpi: Literal[300,600,900] = 300

    @model_validator(mode="after")
    def one_source_identity(self) -> "FigureExportRequest":
        if (self.scene_sha256 is None) == (self.image_sha256 is None):
            raise ValueError("Select exactly one frozen-scene or historical-image identity.")
        return self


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


class DDPCRReviewEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    well_id: str = Field(min_length=1, max_length=300)
    event_id: int = Field(ge=1, le=50000)
    decision: Literal["accept", "exclude"]
    targets: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(default_factory=list, max_length=4)
    reason: str = Field(min_length=1, max_length=300)


class DDPCRReviewRequest(BaseModel):
    """Local human UI action, deliberately absent from the LLM tool schema."""
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    artifact_id: str = Field(pattern=r"^artifact:[0-9a-f]{16}$")
    classification_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    classification_file_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    previous_review_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    revision: int = Field(ge=1, le=200)
    reviewer: str = Field(min_length=1, max_length=300)
    label_evidence: str = Field(min_length=1, max_length=300)
    default_decision: Literal["exclude", "accept_core_suggestions"] = "exclude"
    overrides: list[DDPCRReviewEvent] = Field(default_factory=list, max_length=40000)
    confirmed: Literal[True]

    @field_validator("confirmed", mode="before")
    @classmethod
    def literal_human_action(cls, value: Any) -> Any:
        if value is not True:
            raise ValueError("An explicit local human confirmation is required.")
        return value
