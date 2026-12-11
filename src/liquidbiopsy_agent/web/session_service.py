from __future__ import annotations

import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from liquidbiopsy_agent.utils.storage import get_data_root

if TYPE_CHECKING:
    from liquidbiopsy_agent.agent.sources import DatasetSource
    from liquidbiopsy_agent.shell import ShellState


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class WebSession:
    session_id: str
    conversation_id: str | None = None
    data_root: str = field(default_factory=lambda: str(get_data_root()))
    created_at: str = field(default_factory=_utc_now)
    lock: threading.Lock = field(default_factory=threading.Lock)

    # Mirrors ShellState fields we expose to the web UI
    active_path: str | None = None
    data_sources: list[dict[str, Any]] = field(default_factory=list)
    mode: str = "assistant"
    fasta_path: str | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_base_url: str | None = None
    llm_model_path: str | None = None
    llm_api_key: str | None = None
    assistant_goal: str = ""
    metadata_ignored: bool = False
    metadata_override: dict[str, Any] = field(default_factory=dict)
    current_phase: str = "idle"
    current_topic: str | None = None
    last_blocker: str | None = None
    last_result_excerpt: str | None = None
    chat_history: list[dict[str, Any]] = field(default_factory=list)

    # Cached scan/plan payloads (JSON-serializable dicts)
    profile_dict: dict[str, Any] | None = None
    plan_dict: dict[str, Any] | None = None

    def to_shell_state(self) -> Any:
        from liquidbiopsy_agent.shell import ShellState

        return ShellState(
            active_path=self.active_path,
            data_sources=list(self.data_sources),
            mode=self.mode,
            fasta_path=self.fasta_path,
            llm_provider=self.llm_provider,
            llm_model=self.llm_model,
            llm_base_url=self.llm_base_url,
            llm_model_path=self.llm_model_path,
            llm_api_key=self.llm_api_key,
            assistant_goal=self.assistant_goal,
            metadata_ignored=self.metadata_ignored,
            metadata_override=dict(self.metadata_override),
            current_phase=self.current_phase,
            current_topic=self.current_topic,
            last_blocker=self.last_blocker,
            last_result_excerpt=self.last_result_excerpt,
            chat_history=list(self.chat_history),
        )

    def apply_from_shell_state(self, state: Any) -> None:
        self.active_path = state.active_path
        self.data_sources = list(getattr(state, "data_sources", []) or [])
        self.mode = state.mode
        self.fasta_path = state.fasta_path
        # Configuration is owned by the settings API, not a stale finishing job.
        self.assistant_goal = state.assistant_goal
        self.metadata_ignored = bool(getattr(state, "metadata_ignored", False))
        self.metadata_override = dict(getattr(state, "metadata_override", {}) or {})
        self.current_phase = state.current_phase
        self.current_topic = state.current_topic
        self.last_blocker = state.last_blocker
        self.last_result_excerpt = state.last_result_excerpt
        self.chat_history = list(state.chat_history)


class SessionService:
    def __init__(self) -> None:
        self._sessions: dict[str, WebSession] = {}
        self._lock = threading.Lock()

    def create(self, *, data_root: str | None, conversation_id: str | None = None,
               initial_sources: list[DatasetSource] | None = None) -> WebSession:
        sid = str(uuid.uuid4())
        from liquidbiopsy_agent.agent.conversations import ConversationStore
        if conversation_id:
            ConversationStore().ensure(conversation_id)
        sess = WebSession(session_id=sid, conversation_id=conversation_id,
                          data_root=str(data_root or get_data_root()))
        from liquidbiopsy_agent.agent.sources import dedupe_sources, joint_workspace_root, source_from_path, source_to_dict
        sources = list(initial_sources or [])
        if conversation_id:
            from pathlib import Path
            from liquidbiopsy_agent.agent.task_memory import link_manifest
            paths = list(dict.fromkeys(d["path"] for s in link_manifest(conversation_id).get("sources",[]) for d in s["datasets"]))
            linked_sources = [source_from_path(p) for p in paths if Path(p).exists()]
            sources = dedupe_sources([*linked_sources, *sources])
        if sources:
            sess.data_sources = [source_to_dict(s) for s in sources]
            sess.active_path = str(sources[0].path if len(sources) == 1 else joint_workspace_root(sources))
            for source in sources:
                ConversationStore().source_workspace(conversation_id or sid, source.path)
        bootstrap_client = sess.to_shell_state().llm_client()
        sess.llm_provider = bootstrap_client.provider
        sess.llm_model = getattr(bootstrap_client, "model_selection", bootstrap_client.model) or "auto"
        sess.llm_base_url = None if bootstrap_client.provider == "local" else (bootstrap_client.base_url or None)
        sess.llm_model_path = bootstrap_client.model_path or None
        with self._lock:
            self._sessions[sid] = sess
        return sess

    def get(self, session_id: str) -> WebSession | None:
        with self._lock:
            sess = self._sessions.get(session_id)
        if sess:
            from liquidbiopsy_agent.agent.conversations import ConversationStore
            record = ConversationStore().read(sess.conversation_id or sess.session_id)
            if record and record["status"] != "active":
                return None
        return sess

    def for_conversation(self, thread_id: str) -> list[WebSession]:
        with self._lock:
            return [s for s in self._sessions.values() if (s.conversation_id or s.session_id) == thread_id]

    def forget_conversation(self, thread_id: str) -> None:
        with self._lock:
            self._sessions = {key: s for key, s in self._sessions.items()
                              if (s.conversation_id or s.session_id) != thread_id}

    def to_response_dict(self, sess: WebSession) -> dict[str, Any]:
        return {
            "session_id": sess.session_id,
            "conversation_id": sess.conversation_id or sess.session_id,
            "data_root": sess.data_root,
            "active_path": sess.active_path,
            "data_sources": list(sess.data_sources),
            "assistant_goal": sess.assistant_goal,
            "metadata_ignored": sess.metadata_ignored,
            "metadata_override": dict(sess.metadata_override),
            "fasta_path": sess.fasta_path,
            "mode": sess.mode,
            "llm_provider": sess.llm_provider,
            "llm_model": sess.to_shell_state().llm_client().model,
            "llm_model_selection": sess.llm_model or "auto",
            "llm_base_url": sess.llm_base_url,
            "current_phase": sess.current_phase,
            "current_topic": sess.current_topic,
            "last_blocker": sess.last_blocker,
            "last_result_excerpt": sess.last_result_excerpt,
        }

    def profile_plan_snapshot(self, sess: WebSession) -> dict[str, Any]:
        return {
            "profile": sess.profile_dict,
            "plan": sess.plan_dict,
        }


def project_profile_to_dict(obj: Any) -> dict[str, Any]:
    """Convert dataclass ProjectProfile to JSON-friendly dict."""
    return asdict(obj)


def assistant_plan_to_dict(plan: Any) -> dict[str, Any]:
    return asdict(plan)
