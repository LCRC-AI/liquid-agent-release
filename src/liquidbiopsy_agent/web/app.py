from __future__ import annotations

import asyncio
import base64
import logging
import os
import platform
import re
import signal
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import warnings
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from liquidbiopsy_agent.web.job_manager import JobManager, format_sse
from liquidbiopsy_agent.web.output_browser import collect_results, read_text_file
from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
from liquidbiopsy_agent.agent.skills import (
    ingest_skill_source,
    read_skill_document,
    refresh_skill_cache,
    remember_professional_observation,
    remember_user_preference,
    summarize_skill_library,
)
from liquidbiopsy_agent.web.schemas import (
    ChatRequest,
    DDPCRReviewRequest,
    FigureExportRequest,
    DatasetSetRequest,
    JobSummary,
    MethodAdviceRequest,
    PlanRequest,
    SessionCreate,
    SkillIngestRequest,
    SkillRememberRequest,
)
from liquidbiopsy_agent.web.session_service import SessionService
from liquidbiopsy_agent.utils.storage import get_data_root, resolve_data_path
from liquidbiopsy_agent.resources import application_root, application_version, is_packaged

logger = logging.getLogger(__name__)
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
ACTIVE_JOB_STATUSES = {"queued", "running", "cancelling", "force_stopping"}


def job_heartbeat_payload(*, status: str, elapsed_seconds: float) -> dict[str, Any]:
    elapsed = max(0, int(elapsed_seconds))
    return {
        "kind": "job_heartbeat",
        "status": status,
        "elapsed_seconds": elapsed,
        "non_persistent": True,
        "message": f"Still working through the current plan ({elapsed}s elapsed).",
    }


def job_terminal_status_payloads(*, status: str, result: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    final_status = status or "completed"
    payloads: list[dict[str, Any]] = []
    if isinstance(result, dict) and result:
        is_joint = "source_payloads" in result or "source_count" in result
        payloads.append({**result, "kind": "joint_autopilot_finished" if is_joint else "autopilot_finished"})
    payloads.extend(
        [
            {"kind": "job_status", "status": final_status},
            {"kind": "done", "job_status": final_status},
        ]
    )
    return payloads


warnings.filterwarnings(
    "ignore",
    message=r"resource_tracker: There appear to be \d+ leaked semaphore objects to clean up at shutdown",
    category=UserWarning,
    module=r"multiprocessing\.resource_tracker",
)


def _safe_upload_name(name: str, fallback: str) -> str:
    clean = Path(name or fallback).name
    clean = "".join(ch if ch.isalnum() or ch in {".", "-", "_"} else "_" for ch in clean).strip("._")
    return clean or fallback


def _session_primary_data_path(sess: Any) -> Path | None:
    candidates: list[str] = []
    if getattr(sess, "active_path", None):
        candidates.append(str(sess.active_path))
    for source in getattr(sess, "data_sources", []) or []:
        if isinstance(source, dict) and source.get("path"):
            candidates.append(str(source["path"]))
    for candidate in candidates:
        try:
            return resolve_data_path(candidate, path_kind="method advice source", must_exist=True)
        except Exception:
            path = Path(candidate).expanduser()
            if path.exists():
                return path.resolve()
    return None


def _resolve_existing_data_path(candidate: str, *, path_kind: str) -> Path | None:
    try:
        return resolve_data_path(candidate, path_kind=path_kind, must_exist=True)
    except Exception:
        path = Path(candidate).expanduser()
        if path.exists():
            return path.resolve()
    return None


def _session_result_data_paths(sess: Any) -> list[Path]:
    candidates: list[str] = []
    if getattr(sess, "active_path", None):
        candidates.append(str(sess.active_path))
    for source in getattr(sess, "data_sources", []) or []:
        if isinstance(source, dict) and source.get("path"):
            candidates.append(str(source["path"]))

    paths: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        resolved = _resolve_existing_data_path(candidate, path_kind="results source")
        if resolved is None:
            continue
        key = str(resolved)
        if key in seen:
            continue
        seen.add(key)
        paths.append(resolved)
    return paths


def _collect_session_results(sess: Any) -> dict[str, Any] | None:
    if not _session_result_data_paths(sess):
        return None
    paths = ConversationStore().workspaces(sess.conversation_id or sess.session_id)
    if not paths:
        return {"artifacts": [], "ledger": None, "data_root": str(get_data_root())}
    payloads = [collect_results(dataset_path=str(path)) for path in paths]
    record = ConversationStore().ensure(sess.conversation_id or sess.session_id)
    for payload in payloads:
        payload["conversation_id"] = record["id"]
        payload["source_paths"] = [item["path"] for item in record["sources"]]
    if len(payloads) == 1:
        return payloads[0]

    merged = dict(payloads[0])
    merged["result_roots"] = [payload.get("dataset_resolved") for payload in payloads]
    artifacts_by_path: dict[str, dict[str, Any]] = {}
    for payload in payloads:
        for artifact in payload.get("artifacts", []) or []:
            path = str(artifact.get("path") or "")
            if path and path not in artifacts_by_path:
                artifacts_by_path[path] = artifact
    merged["artifacts"] = sorted(
        artifacts_by_path.values(),
        key=lambda item: (-float(item.get("modified_time") or 0.0), str(item.get("path") or "")),
    )
    return merged


def _resolve_artifact_path(path: str, *, path_kind: str) -> Path:
    try:
        return resolve_data_path(path, path_kind=path_kind, must_exist=True)
    except Exception:
        candidate = Path(path).expanduser()
        if candidate.is_absolute() and candidate.exists():
            return candidate.resolve()
        raise


def _session_allows_artifact_path(sess: Any, requested_path: str, resolved_path: Path) -> bool:
    """Only serve files that the Results API already classifies as agent outputs."""
    payload = _collect_session_results(sess)
    if payload is None:
        return False
    for artifact in payload.get("artifacts", []) or []:
        artifact_path = str(artifact.get("path") or "")
        if not artifact_path:
            continue
        if artifact_path == requested_path:
            return True
        try:
            artifact_resolved = _resolve_artifact_path(artifact_path, path_kind="result artifact")
        except Exception:
            continue
        if artifact_resolved == resolved_path:
            return True
    return False


def _require_session_artifact(sess: Any, path: str, *, path_kind: str) -> Path:
    resolved = _resolve_artifact_path(path, path_kind=path_kind)
    if not resolved.is_file():
        raise ValueError("artifact path is not a file")
    if not _session_allows_artifact_path(sess, path, resolved):
        raise PermissionError("artifact is not an agent-generated result for this session")
    return resolved


def _figure_export_source(sess: Any, path: str, thread_id: str) -> tuple[Path, Path]:
    """Require an exact conversation identity and its registered source workspace."""
    import json
    if thread_id != (sess.conversation_id or sess.session_id):
        raise PermissionError("This figure belongs to a different conversation.")
    record = ConversationStore().read(thread_id)
    if not record or record.get("status") != "active":
        raise PermissionError("Open an active conversation before exporting a figure.")
    source = _require_session_artifact(sess, path, path_kind="figure export")
    if source.suffix.lower() != ".png":
        raise ValueError("Select a registered PNG preview with a frozen display source.")
    owned = Path(record["output_root"])
    marker = owned / ".owner.json"
    if (owned.resolve() != owned or any(p.is_symlink() for p in (owned, *owned.parents))
            or not marker.is_file() or marker.is_symlink()
            or json.loads(marker.read_text()).get("id") != thread_id
            or not source.is_relative_to(owned)):
        raise PermissionError("The figure must belong to this conversation's owned outputs.")
    from liquidbiopsy_agent.visualization.figure_export import source_root
    cache = source_root(source)
    if cache.resolve() != cache or not cache.is_relative_to(owned):
        raise PermissionError("The frozen figure source must belong to this conversation's owned outputs.")
    for item in record.get("sources", []):
        workspace = Path(item["workspace"])
        if (workspace.resolve() == workspace and workspace.is_relative_to(owned)
                and source.is_relative_to(workspace)):
            return source, workspace
    raise PermissionError("The figure must be registered in this conversation's source workspace.")


_RESULT_DELETE_SUFFIXES = {".md", ".markdown", ".json", ".txt", ".csv", ".tsv"}
_ASSOCIATED_FILES_MARKER = "liquid-agent-associated-files-v1"
_GENERATED_OUTPUT_DIR_NAMES = {
    "assistant",
    "analysis",
    "visualisation",
    "visualization",
    "preprocessed",
    "features",
    "runs",
    "models",
    "experiments",
    "log",
}
_GENERATED_APPLEDOUBLE_DIR_NAMES = {f"._{name}" for name in _GENERATED_OUTPUT_DIR_NAMES}


def _is_safe_result_delete_file(path: Path) -> bool:
    if not path.is_file():
        return False
    return path.suffix.lower() in _RESULT_DELETE_SUFFIXES


def _result_artifact_resolved_paths(sess: Any) -> set[Path]:
    payload = _collect_session_results(sess)
    if payload is None:
        return set()
    paths: set[Path] = set()
    for artifact in payload.get("artifacts", []) or []:
        artifact_path = str(artifact.get("path") or "")
        if not artifact_path:
            continue
        try:
            paths.add(_resolve_artifact_path(artifact_path, path_kind="result artifact").resolve())
        except Exception:
            continue
    return paths


def _extract_associated_file_tokens(report_path: Path) -> list[str]:
    try:
        text = report_path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return []
    if _ASSOCIATED_FILES_MARKER in text:
        section = text.split(_ASSOCIATED_FILES_MARKER, 1)[1]
        next_heading = re.search(r"\n##\s+", section)
        if next_heading:
            section = section[: next_heading.start()]
    else:
        section = text
    tokens = re.findall(r"`([^`\n]+)`", section)
    tokens.extend(re.findall(r"\]\(([^)\n]+)\)", section))
    cleaned: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        value = str(token).strip().strip("<>")
        if not value or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", value):
            continue
        if value in seen:
            continue
        seen.add(value)
        cleaned.append(value)
    return cleaned


def _resolve_associated_artifact_token(token: str, report_path: Path) -> Path | None:
    try:
        return _resolve_artifact_path(token, path_kind="associated result file").resolve()
    except Exception:
        pass
    candidate = Path(token).expanduser()
    if candidate.is_absolute():
        return candidate.resolve() if candidate.exists() else None
    relative_to_report = (report_path.parent / candidate).resolve()
    return relative_to_report if relative_to_report.exists() else None


def _collect_deletable_result_files(sess: Any, requested_paths: list[str]) -> tuple[list[Path], list[str]]:
    allowed_paths = _result_artifact_resolved_paths(sess)
    delete_paths: list[Path] = []
    skipped: list[str] = []
    seen: set[Path] = set()

    def add_if_allowed(path: Path, *, source: str) -> None:
        resolved = path.resolve()
        if resolved not in allowed_paths:
            skipped.append(f"{source}: not a current agent result")
            return
        if not _is_safe_result_delete_file(resolved):
            skipped.append(f"{source}: not a deletable report/review file")
            return
        if resolved in seen:
            return
        seen.add(resolved)
        delete_paths.append(resolved)

    for requested in requested_paths:
        try:
            primary = _require_session_artifact(sess, requested, path_kind="result file to delete")
        except Exception as exc:
            skipped.append(f"{requested}: {exc}")
            continue
        add_if_allowed(primary, source=str(requested))
        if primary.suffix.lower() in {".md", ".markdown"}:
            for token in _extract_associated_file_tokens(primary):
                associated = _resolve_associated_artifact_token(token, primary)
                if associated is None:
                    skipped.append(f"{token}: associated file does not exist")
                    continue
                add_if_allowed(associated, source=token)

            # Backward-compatible cleanup for older method-advice reports that
            # predate the machine-readable associated-file section.
            if primary.name == "liquid_biopsy_method_advice.md":
                legacy_json = primary.with_name("liquid_biopsy_method_advice.json")
                if legacy_json.exists():
                    add_if_allowed(legacy_json, source=str(legacy_json))
    return delete_paths, skipped


def _request_paths_from_body(body: dict[str, Any]) -> list[str]:
    raw_paths: list[Any] = []
    if body.get("path"):
        raw_paths.append(body.get("path"))
    if isinstance(body.get("paths"), list):
        raw_paths.extend(body.get("paths") or [])
    return [str(path).strip() for path in raw_paths if str(path or "").strip()]


def _delete_generated_outputs_for_workspace(path_text: str) -> dict[str, list[str]]:
    resolved = _resolve_existing_data_path(path_text, path_kind="workspace generated outputs")
    if resolved is None:
        return {"deleted": [], "missing": [path_text], "errors": []}
    root = resolved if resolved.is_dir() else resolved.parent
    deleted: list[str] = []
    missing: list[str] = []
    errors: list[str] = []
    for name in sorted(_GENERATED_OUTPUT_DIR_NAMES | _GENERATED_APPLEDOUBLE_DIR_NAMES):
        candidate = root / name
        if not candidate.exists():
            missing.append(str(candidate))
            continue
        try:
            if candidate.is_dir():
                # macOS/external drives can create transient AppleDouble files
                # inside these directories.  They may disappear while rmtree is
                # walking the tree, so tolerate that race but verify afterward.
                shutil.rmtree(candidate, ignore_errors=True)
            else:
                try:
                    candidate.unlink()
                except FileNotFoundError:
                    pass
            if candidate.exists():
                shutil.rmtree(candidate) if candidate.is_dir() else candidate.unlink()
            deleted.append(str(candidate))
        except Exception as exc:
            errors.append(f"{candidate}: {exc}")
    return {"deleted": deleted, "missing": missing, "errors": errors}


def _merge_delete_summaries(summaries: list[dict[str, list[str]]]) -> dict[str, list[str]]:
    merged = {"deleted": [], "missing": [], "errors": []}
    for summary in summaries:
        for key in merged:
            merged[key].extend(summary.get(key, []))
    return merged


def _session_method_advice_output_dir(sess: Any) -> Path:
    context = _session_primary_data_path(sess)
    token = f"web_{int(time.time())}"
    if context is not None:
        base = ConversationStore().source_workspace(sess.conversation_id or sess.session_id, context)
        return base / "analysis" / "method_advisor" / token
    return ConversationStore().output_root(sess.conversation_id or sess.session_id) / "analysis" / "method_advisor" / token


def create_app() -> FastAPI:
    from liquidbiopsy_agent import local_setup
    from liquidbiopsy_agent.user_storage import initialize
    from liquidbiopsy_agent.local_model_downloads import LocalModelDownloadManager
    initialize()
    sessions = SessionService()
    jobs = JobManager()
    from liquidbiopsy_agent.web.ddpcr_review import DDPCRReviewService, ReviewConflict, ReviewSessionUnavailable
    ddpcr_reviews = DDPCRReviewService(sessions, jobs, _collect_session_results, _resolve_artifact_path)
    local_model_downloads = LocalModelDownloadManager()
    page_state: dict[str, Any] = {
        "active": {},
        "ever_opened": False,
        "empty_since": None,
        "last_explicit_close_at": None,
        "close_candidate_ids": set(),
        "exit_on_close_enabled": os.environ.get("LIQUID_AGENT_EXIT_ON_PAGE_CLOSE") == "1",
        "shutdown_timer_started": False,
    }
    page_lock = threading.Lock()
    page_stale_seconds = max(8.0, float(os.environ.get("LIQUID_AGENT_PAGE_STALE_SECONDS") or "90"))

    def _stop_job_workers() -> None:
        for job in jobs.active_jobs():
            try:
                job.cancel_event.set()
                jobs.terminate_worker_process(job)
            except Exception:
                logger.exception("Could not stop job %s during shutdown", job.job_id)

    def _close_owned_workers() -> None:
        # An unused Codex runtime has no workers. Importing it here would load
        # the scientific stack (including font discovery) just to close a tab.
        codex = sys.modules.get("liquidbiopsy_agent.agent.codex_runtime")
        for name, stop in (
            ("background jobs", _stop_job_workers),
            ("Codex runtime", getattr(codex, "shutdown_codex_runtime", None)),
            ("local model downloads", local_model_downloads.shutdown),
            ("managed Ollama", local_setup.request_managed_ollama_stop),
        ):
            if callable(stop):
                try:
                    stop()
                except Exception:
                    logger.exception("Could not stop %s during shutdown", name)

    def _client_id(body: dict[str, Any] | None, query_client_id: str | None = None) -> str:
        value = str(query_client_id or (body or {}).get("client_id") or "__default__").strip()
        return value or "__default__"

    def _mark_page_open(client_id: str) -> None:
        page_state["active"][client_id] = time.time()
        page_state["ever_opened"] = True
        page_state["empty_since"] = None

    def _drop_stale_page_connections(now: float | None = None) -> None:
        """Discard dead browser connections that can otherwise keep the service alive forever.

        This is not a user-inactivity timer: active pages refresh their timestamp
        from the SSE stream every few seconds, even when nobody touches the UI.
        """
        current = time.time() if now is None else now
        active = page_state["active"]
        stale_ids = [
            client_id
            for client_id, last_seen in list(active.items())
            if current - float(last_seen or 0.0) > page_stale_seconds
        ]
        for client_id in stale_ids:
            active.pop(client_id, None)
        if page_state["ever_opened"] and not active and page_state["empty_since"] is None:
            page_state["empty_since"] = current

    def _drop_unrefreshed_page_close_candidates(now: float | None = None) -> None:
        """Drop page-watch records captured by an explicit close event.

        Some browser surfaces deliver the page-close beacon before their SSE
        disconnect handler reaches the server. If no page is actually open, the
        active record can remain visible long enough to keep the local service
        alive. A reload or fresh open receives a new client id and survives this
        delayed close check; the old client ids observed at close time do not.
        """
        close_at = page_state.get("last_explicit_close_at")
        if not close_at:
            return
        current = time.time() if now is None else now
        if current - float(close_at) < 3.5:
            return
        active = page_state["active"]
        candidates = set(page_state.get("close_candidate_ids") or set())
        for client_id in candidates:
            active.pop(client_id, None)
        page_state["close_candidate_ids"] = set()
        if page_state["ever_opened"] and not active and page_state["empty_since"] is None:
            page_state["empty_since"] = current

    def _mark_page_close(client_id: str, *, explicit: bool = False) -> None:
        # A browser may close before the SSE page-watch connection is fully
        # established. Receiving an explicit page-close beacon still proves a
        # real UI page existed, so do not leave the local service orphaned.
        page_state["ever_opened"] = True
        if explicit:
            page_state["last_explicit_close_at"] = time.time()
            candidates = set(page_state.get("close_candidate_ids") or set())
            candidates.add(client_id)
            page_state["close_candidate_ids"] = candidates
        active = page_state["active"]
        active.pop(client_id, None)
        if page_state["ever_opened"] and not active:
            page_state["empty_since"] = time.time()

    def _schedule_page_close_shutdown(delay: float = 1.0) -> None:
        if os.environ.get("LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR") == "1":
            return
        if page_state.get("shutdown_timer_started"):
            return
        page_state["shutdown_timer_started"] = True

        def shutdown_if_still_empty() -> None:
            time.sleep(delay)
            with page_lock:
                _drop_stale_page_connections()
                _drop_unrefreshed_page_close_candidates()
                exit_enabled = bool(page_state["exit_on_close_enabled"])
                ever_opened = bool(page_state["ever_opened"])
                active_pages = dict(page_state["active"])
                if not (exit_enabled and ever_opened and not active_pages):
                    page_state["shutdown_timer_started"] = False
                    return
            try:
                _close_owned_workers()
            finally:
                os._exit(0)

        thread = threading.Thread(target=shutdown_if_still_empty, name="liquid-web-page-close-exit", daemon=True)
        thread.start()

    def _schedule_external_process_exit(delay: float, *, guard_path: str | None = None) -> None:
        """Ask the OS to kill this local backend even if Python is stuck.

        Cooperative cancellation is still preferred. The optional guard file is
        removed when a job reaches a normal terminal state; if it is gone, the
        external watchdog exits without killing the process.
        """
        if os.environ.get("LIQUID_AGENT_DISABLE_HARD_EXIT") == "1":
            return
        if platform.system() == "Windows":
            return
        try:
            sleep_seconds = max(0.05, float(delay))
        except Exception:
            sleep_seconds = 1.0
        guard_check = ""
        if guard_path:
            quoted_guard = shlex.quote(guard_path)
            guard_check = f"if [ ! -e {quoted_guard} ]; then exit 0; fi\n"
        target = f"-{os.getpgrp()}" if os.environ.get("LIQUID_AGENT_KILL_PROCESS_GROUP") == "1" else str(os.getpid())
        script = (
            f"sleep {sleep_seconds:.3f}\n"
            f"{guard_check}"
            f"kill -TERM {target} >/dev/null 2>&1 || true\n"
            "sleep 0.600\n"
            f"{guard_check}"
            f"kill -KILL {target} >/dev/null 2>&1 || true\n"
        )
        try:
            subprocess.Popen(
                ["/bin/sh", "-c", script],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception:
            pass

    def _schedule_hard_exit(delay: float = 1.0, code: int = 130, *, guard_path: str | None = None) -> None:
        if os.environ.get("LIQUID_AGENT_DISABLE_HARD_EXIT") == "1":
            return
        _schedule_external_process_exit(delay, guard_path=guard_path)

        def hard_exit() -> None:
            time.sleep(delay)
            if guard_path and not Path(guard_path).exists():
                return
            if os.environ.get("LIQUID_AGENT_KILL_PROCESS_GROUP") == "1" and hasattr(os, "killpg"):
                try:
                    os.killpg(os.getpgrp(), signal.SIGKILL)
                except Exception:
                    pass
            os._exit(code)

        thread = threading.Thread(target=hard_exit, name="liquid-web-hard-exit", daemon=True)
        thread.start()

    def _force_stop_active_jobs(reason: str) -> int:
        count = 0
        for job in jobs.active_jobs():
            jobs.request_cancel(job, message=f"Force shutdown requested: {reason}")
            with job.lock:
                job.status = "force_stopping"
            jobs.append_event(
                job,
                {
                    "kind": "force_stop_requested",
                    "message": (
                        "The local backend is exiting to prevent hidden preprocessing or modeling work "
                        "from continuing in the background."
                    ),
                },
            )
            jobs.append_event(job, {"kind": "job_status", "status": "force_stopping"})
            count += 1
        _close_owned_workers()
        return count

    def _cancel_escalation_delay_seconds() -> float:
        try:
            return max(0.05, float(os.environ.get("LIQUID_AGENT_CANCEL_ESCALATION_SECONDS") or "4.0"))
        except Exception:
            return 4.0

    def _arm_cancel_watchdog(job: Any, *, reason: str, delay: float | None = None) -> None:
        delay_seconds = _cancel_escalation_delay_seconds() if delay is None else delay
        jobs.append_event(
            job,
            {
                "kind": "cancel_watchdog_armed",
                "message": (
                    "If this run does not stop at a safe checkpoint shortly, "
                    "Liquid Agent will release the UI and keep the local web service open."
                ),
                "delay_seconds": delay_seconds,
                "reason": reason,
            },
        )

    def _schedule_stalled_cancel_escalation(job_id: str, delay: float | None = None) -> None:
        """Escalate cooperative Stop when a long kernel step never checkpoints."""
        delay_seconds = _cancel_escalation_delay_seconds() if delay is None else delay

        def escalate_if_needed() -> None:
            time.sleep(delay_seconds)
            job = jobs.get(job_id)
            if job is None:
                return
            with job.lock:
                still_waiting = job.status == "cancelling"
            if still_waiting:
                jobs.force_cancel(
                    job,
                    message=(
                        "Safe stop did not reach a checkpoint quickly. "
                        "The current run is marked cancelled and the web service remains open."
                    ),
                )

        thread = threading.Thread(target=escalate_if_needed, name=f"liquid-web-cancel-escalation-{job_id}", daemon=True)
        thread.start()

    def _maybe_schedule_page_close_shutdown() -> None:
        _drop_stale_page_connections()
        if (
            bool(page_state["exit_on_close_enabled"])
            and bool(page_state["ever_opened"])
            and not page_state["active"]
            and page_state["empty_since"]
        ):
            # A refresh briefly has no page connection. Confirm closure before
            # cancelling work, then clean both scientific and Codex processes.
            _schedule_page_close_shutdown(delay=4.2)

    def start_page_close_shutdown_monitor() -> None:
        # Shutdown is driven only by the explicit page-close beacon. A stale
        # SSE/heartbeat connection can happen while the user is idle, the
        # browser throttles background tabs, or the laptop sleeps; treating
        # that as a close event makes the local service exit while the page is
        # still open.
        return

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        start_page_close_shutdown_monitor()
        try:
            yield
        finally:
            cancelled = jobs.cancel_active(message="Local web service is shutting down. Active jobs were asked to stop.")
            _close_owned_workers()
            if cancelled:
                _schedule_hard_exit(delay=0.2, code=130)

    app = FastAPI(
        title="LiquidBiopsy Web",
        description="Local guided-run console for liquidbiopsy_agent",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        version=application_version(),
        lifespan=lifespan,
    )
    app.state.local_model_downloads = local_model_downloads

    @app.exception_handler(OSError)
    async def storage_error(request: Request, exc: OSError) -> JSONResponse:
        # Storage can disappear between the availability check and a rename.
        # Return a retryable error without leaking an ASGI traceback into the UI.
        return JSONResponse(status_code=503, content={
            "detail": f"Storage operation could not complete. {exc}",
            "code": "storage_unavailable",
        })
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173", "http://127.0.0.1:4173", "http://localhost:4173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def no_cache_local_ui(request: Any, call_next: Any) -> Any:
        from .security import browser_request_error
        error = browser_request_error(request)
        if error:
            return JSONResponse(status_code=403, content={"detail": error})
        path = request.url.path
        if path == "/api/system/health" and request.method == "OPTIONS":
            # Hosted public portal copies may preflight this localhost health
            # probe. Only the health endpoint is cross-origin probeable; the
            # analysis API remains protected by the normal local CORS policy.
            return Response(
                status_code=204,
                headers={
                    "Access-Control-Allow-Origin": "*",
                    "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
                    "Access-Control-Allow-Headers": "Content-Type",
                },
            )
        response = await call_next(request)
        if path in {"/", "/liquid-biopsy.png", "/liquid-agent-drop-logo-v3.png", "/favicon.ico"} or path.startswith("/assets/"):
            response.headers["Cache-Control"] = "no-store, max-age=0, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        if path == "/api/system/health":
            # Public portal copies may probe this localhost endpoint before
            # handing off to the local client. Keep CORS limited to health so
            # arbitrary sites cannot drive the analysis API.
            response.headers["Access-Control-Allow-Origin"] = "*"
            response.headers["Access-Control-Allow-Methods"] = "GET, HEAD, OPTIONS"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type"
            if "access-control-allow-credentials" in response.headers:
                del response.headers["access-control-allow-credentials"]
        return response

    @app.post("/api/session")
    def api_create_session(body: SessionCreate) -> dict[str, Any]:
        from liquidbiopsy_agent.agent.sources import discover_dataset_sources

        sources = None
        if body.initial_source_path is not None:
            # An invalid first source must not register a task or create output directories.
            try:
                sources = discover_dataset_sources(body.initial_source_path.strip())
            except (OSError, ValueError) as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        sess = sessions.create(data_root=body.data_root, conversation_id=body.conversation_id, initial_sources=sources)
        result = sessions.to_response_dict(sess)
        if sources is not None:
            result["initial_source_applied"] = True
        return result

    @app.post("/api/conversations/link")
    def api_link_conversations(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        from liquidbiopsy_agent.agent.task_memory import create_link
        from uuid import uuid4
        source_ids = body.get("source_ids")
        if not isinstance(source_ids, list) or not all(isinstance(s,str) and 0 < len(s) <= 256 for s in source_ids):
            raise HTTPException(400, "Supply selected task IDs.")
        if any(jobs.active_jobs(session_id=s.session_id) for sid in source_ids for s in sessions.for_conversation(sid)):
            raise HTTPException(409,"A selected task is still running. Wait for it to finish before linking.")
        titles = body.get("titles", {})
        if not isinstance(titles,dict) or any(not isinstance(v,str) for v in titles.values()):
            raise HTTPException(400, "Task titles must be text.")
        thread_id = body.get("conversation_id") or "linked-" + uuid4().hex
        if not isinstance(thread_id,str) or not 0 < len(thread_id) <= 256:
            raise HTTPException(400,"Invalid new task ID.")
        try:
            manifest = create_link(thread_id,source_ids,titles)
        except (ValueError,OSError) as exc:
            raise HTTPException(409,str(exc)) from exc
        return {"conversation_id": thread_id, "status": manifest["status"],
                "sources": [{"id": s["source_id"],"title": s["title"]} for s in manifest["sources"]]}

    @app.get("/api/conversations/{thread_id}/memory")
    def api_conversation_memory(thread_id: str) -> dict[str, Any]:
        from liquidbiopsy_agent.agent.task_memory import task_memory,link_manifest
        record = ConversationStore().read(thread_id)
        if not record or record["status"] != "active":
            raise HTTPException(404,"Task is unavailable.")
        memory = task_memory(thread_id)
        links = link_manifest(thread_id)
        return {"summary": memory.get("summary"), "updated_at": memory.get("updated_at"),
                "link_status": links.get("status"),
                "sources": [{"id": s["source_id"], "title": s["title"],
                             "captured_at": s["captured_at"], "handoff": s.get("handoff"),
                             "current_status": (ConversationStore().read(s["source_id"]) or {}).get("status","unavailable")}
                            for s in links.get("sources",[])]}

    @app.get("/api/system/directories")
    def api_directories(path: str | None = None) -> dict[str, Any]:
        """Browse user locations without reading files or setting a data root."""
        home = Path.home().resolve()
        locations = [("Home", home)]
        if platform.system() == "Darwin":
            volumes = Path("/Volumes").resolve()
            if volumes.is_dir():
                locations.append(("Volumes", volumes))
        elif platform.system() == "Windows":
            locations.extend((f"{letter}:", drive.resolve()) for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
                             if (drive := Path(f"{letter}:\\")).is_dir())
        else:
            locations.extend((name, folder.resolve()) for name, folder in
                             (("Mounts", Path("/mnt")), ("Media", Path("/media")),
                              ("User media", Path("/run/media"))) if folder.is_dir())
        configured = get_data_root().resolve()
        if configured.is_dir() and not any(configured.is_relative_to(base) for _, base in locations):
            locations.append(("Configured data root", configured))
        if path == "/" or (not path and not configured.is_dir()):
            return {"root": "/", "path": "/", "parent": None,
                    "entries": [{"name": name, "path": str(folder)} for name, folder in locations],
                    "truncated": False}
        target = Path(path).expanduser().resolve() if path else configured
        root = next((base for _, base in locations if target.is_relative_to(base)), None)
        if root is None:
            raise HTTPException(status_code=403, detail="Choose a folder in your home directory or a mounted volume.")
        if not target.is_dir():
            raise HTTPException(status_code=404, detail="The data folder is unavailable.")
        try:
            children = sorted(
                (child for child in target.iterdir() if not child.name.startswith(".")
                 and child.is_dir() and child.resolve().is_relative_to(root)),
                key=lambda child: child.name.casefold(),
            )
        except OSError as exc:
            raise HTTPException(status_code=403, detail="This folder cannot be read.") from exc
        return {"root": str(root), "path": str(target),
                "parent": str(target.parent) if target != root else "/",
                "entries": [{"name": child.name, "path": str(child)} for child in children[:500]],
                "truncated": len(children) > 500}

    @app.post("/api/system/page-open")
    def api_page_open(body: dict[str, Any] = Body(default_factory=dict), client_id: str | None = Query(default=None)) -> dict[str, str]:
        with page_lock:
            _mark_page_open(_client_id(body, client_id))
        return {"status": "ok"}

    @app.post("/api/system/heartbeat")
    def api_heartbeat(body: dict[str, Any] = Body(default_factory=dict), client_id: str | None = Query(default=None)) -> dict[str, str]:
        with page_lock:
            _mark_page_open(_client_id(body, client_id))
        return {"status": "ok"}

    @app.get("/api/system/health")
    def api_health() -> dict[str, str | bool]:
        with page_lock:
            exit_enabled = bool(page_state["exit_on_close_enabled"])
        return {
            "status": "ok",
            "app": "liquidbiopsy-agent-web",
            "version": app.version,
            "page_close_exit_enabled": exit_enabled,
        }

    @app.get("/api/system/install-identity")
    def api_install_identity() -> dict[str, str | None]:
        if is_packaged():
            from liquidbiopsy_agent.packaged import current_installation_id
            return {"installation_id": current_installation_id()}
        from liquidbiopsy_agent.install_lifecycle import current_installation_id
        return {"installation_id": current_installation_id()}

    @app.get("/api/system/update")
    def api_system_update() -> dict[str, Any]:
        if is_packaged():
            from liquidbiopsy_agent.packaged import packaged_update_status
            return packaged_update_status()
        from liquidbiopsy_agent.update import check_for_update
        return check_for_update()

    @app.post("/api/system/page-close-mode")
    def api_page_close_mode(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, str | bool]:
        enabled = bool((body or {}).get("enabled"))
        with page_lock:
            page_state["exit_on_close_enabled"] = enabled
        return {"status": "ok", "page_close_exit_enabled": enabled}

    @app.get("/api/system/page-watch")
    async def api_page_watch(request: Request, client_id: str | None = Query(default=None)) -> StreamingResponse:
        page_id = _client_id(None, client_id)

        async def stream() -> Any:
            with page_lock:
                _mark_page_open(page_id)
            try:
                yield "event: open\ndata: ok\n\n"
                while not await request.is_disconnected():
                    await asyncio.sleep(3.0)
                    with page_lock:
                        _mark_page_open(page_id)
                    yield "event: ping\ndata: ok\n\n"
            finally:
                # Treat SSE disconnect as a close *candidate*, not an idle
                # timeout. If the page is still open, EventSource reconnects
                # immediately and the delayed shutdown check sees an active
                # page. If the page was really closed and unload/sendBeacon did
                # not fire, this prevents orphaned local services.
                with page_lock:
                    _mark_page_close(page_id)
                    _maybe_schedule_page_close_shutdown()

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-store",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/system/page-close")
    def api_page_close(body: dict[str, Any] = Body(default_factory=dict), client_id: str | None = Query(default=None)) -> dict[str, str]:
        with page_lock:
            _mark_page_close(_client_id(body, client_id), explicit=True)
            _maybe_schedule_page_close_shutdown()
            _schedule_page_close_shutdown(delay=4.2)
        return {"status": "ok"}

    @app.get("/api/system/page-close")
    def api_page_close_get(client_id: str | None = Query(default=None)) -> dict[str, str]:
        with page_lock:
            _mark_page_close(_client_id(None, client_id), explicit=True)
            _maybe_schedule_page_close_shutdown()
            _schedule_page_close_shutdown(delay=4.2)
        return {"status": "ok"}

    @app.post("/api/system/force-shutdown")
    def api_force_shutdown(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, str]:
        reason = str(body.get("reason") or "forced by local user")
        stopped_jobs = _force_stop_active_jobs(reason)
        _schedule_hard_exit(delay=0.05, code=130)
        return {"status": "shutting_down", "reason": reason, "jobs": str(stopped_jobs)}

    @app.get("/api/system/force-shutdown")
    def api_force_shutdown_get() -> dict[str, str]:
        return api_force_shutdown({"reason": "forced by local user"})

    @app.get("/api/session/{session_id}")
    def api_get_session(session_id: str) -> dict[str, Any]:
        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        out = sessions.to_response_dict(sess)
        out.update(sessions.profile_plan_snapshot(sess))
        return out

    @app.patch("/api/session/{session_id}")
    def api_patch_session(session_id: str, body: dict[str, Any]) -> dict[str, Any]:
        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        allowed = {
            "assistant_goal",
            "fasta_path",
            "llm_provider",
            "llm_model",
            "llm_base_url",
            "llm_model_path",
            "llm_api_key",
            "mode",
            "chat_history",
            "metadata_ignored",
            "metadata_override",
        }
        from liquidbiopsy_agent.agent.llm import build_llm_settings_payload
        if any(key.startswith("llm_") for key in body):
            try:
                build_llm_settings_payload(
                    provider="openai" if body.get("llm_provider") == "none" else str(body.get("llm_provider") or "openai"),
                    model=str(body.get("llm_model") or ""),
                    base_url=str(body.get("llm_base_url") or ""),
                    model_path=str(body.get("llm_model_path") or ""),
                )
                if body.get("llm_api_key"):
                    raise ValueError("Manage the OpenAI API key through /api/llm/config.")
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        metadata_changed = any(key in body for key in ("metadata_ignored", "metadata_override"))
        with sess.lock:
            for key, value in body.items():
                if key in allowed:
                    setattr(sess, key, value)
            if body.get("llm_provider") == "local":
                # A local profile owns its endpoint/token; never retain the
                # previously selected cloud URL in this conversation session.
                sess.llm_base_url = sess.llm_model_path = sess.llm_api_key = None
            if metadata_changed:
                sess.profile_dict = None
                sess.plan_dict = None
        return sessions.to_response_dict(sess)

    @app.get("/api/llm/local")
    def api_local_profiles() -> dict[str, Any]:
        from liquidbiopsy_agent.agent import local_models
        try:
            return {"profiles": [local_models.public_profile(local_models.validate_profile(p)) for p in local_models.read_config()["profiles"].values()]}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/llm/local/catalog")
    def api_local_model_catalog() -> dict[str, Any]:
        try:
            return local_model_downloads.catalog()
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.post("/api/llm/local/catalog/{identifier}/install")
    def api_install_local_model(identifier: str) -> dict[str, Any]:
        try:
            return local_model_downloads.start(identifier)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/llm/local/catalog/{identifier}/connect")
    def api_connect_local_model(identifier: str, body: dict[str, Any]) -> dict[str, Any]:
        import httpx
        try:
            return local_model_downloads.connect(identifier, body)
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=503, detail="Local model server unavailable or timed out. The previous profile was preserved; no cloud fallback was used.") from exc

    @app.post("/api/llm/local/catalog/{identifier}/pause")
    def api_pause_local_model(identifier: str) -> dict[str, Any]:
        try:
            return local_model_downloads.pause(identifier)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/llm/local/catalog/{identifier}/resume")
    def api_resume_local_model(identifier: str) -> dict[str, Any]:
        try:
            return local_model_downloads.resume(identifier)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.delete("/api/llm/local/catalog/{identifier}/download")
    def api_abandon_local_model_download(identifier: str) -> dict[str, Any]:
        try:
            return local_model_downloads.abandon(identifier)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/llm/local/catalog/{identifier}/acknowledge")
    def api_acknowledge_local_model(identifier: str) -> dict[str, Any]:
        try:
            return local_model_downloads.acknowledge(identifier)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/llm/local")
    def api_save_local_profile(body: dict[str, Any]) -> dict[str, Any]:
        from liquidbiopsy_agent.agent.local_models import save_profile
        try:
            return save_profile(body)
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/llm/local/profile/{identifier}")
    def api_delete_local_profile(identifier: str) -> dict[str, Any]:
        from liquidbiopsy_agent.agent.local_models import delete_profile
        delete_profile(identifier)
        return api_local_profiles()

    @app.post("/api/llm/local/profile/{identifier}/probe")
    def api_probe_local_profile(identifier: str) -> dict[str, Any]:
        import httpx
        from liquidbiopsy_agent.agent.local_models import probe_profile
        try:
            return probe_profile(identifier)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=503, detail="Local model server unavailable or timed out. No cloud fallback was used.") from exc

    @app.get("/api/llm/config")
    def api_llm_config() -> dict[str, Any]:
        from liquidbiopsy_agent.agent.llm import (
            LLMClient,
            get_supported_llm_provider_catalog,
            get_llm_model_choices,
            load_saved_llm_settings,
            provider_api_key_metadata,
        )

        from liquidbiopsy_agent.agent.openai_models import CATALOG_REVIEWED_AT

        saved = load_saved_llm_settings()
        providers = saved.get("providers") if isinstance(saved.get("providers"), dict) else {}
        safe_providers: dict[str, Any] = {}
        for provider in get_supported_llm_provider_catalog():
            entry = providers.get(provider, {})
            if not entry and not LLMClient(provider=provider).api_key:
                continue
            safe_providers[str(provider)] = {
                "provider": str(provider),
                "model": entry.get("model") or None,
                "base_url": entry.get("base_url") or None,
                "model_path": entry.get("model_path") or None,
                "api_key_configured": bool(LLMClient(provider=provider).api_key),
                "api_keys": provider_api_key_metadata(entry),
                "default_api_key_id": entry.get("default_api_key_id"),
                "environment_key_configured": provider in {"openai", "gemini"} and
                    not entry.get("api_key") and bool(LLMClient(provider=provider).api_key),
            }
        return {
            "active_provider": saved.get("active_provider"),
            "providers": safe_providers,
            "catalog": get_supported_llm_provider_catalog(),
            "model_choices": get_llm_model_choices(),
            "catalog_reviewed_at": CATALOG_REVIEWED_AT,
            "status": LLMClient().status(),
        }

    @app.post("/api/llm/config")
    def api_save_llm_config(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
        from liquidbiopsy_agent.agent.llm import build_llm_settings_payload, save_llm_settings

        try:
            provider = str(body.get("provider") or "openai")
            model = str(body.get("model") or "")
            if provider == "local":
                reviewed_ids = {row["id"] for row in local_model_downloads.catalog()["models"]}
                if model in reviewed_ids:
                    local_model_downloads.ensure_ready(model)
            payload = build_llm_settings_payload(
                provider=provider,
                model=model,
                base_url=str(body.get("base_url") or ""),
                model_path=str(body.get("model_path") or ""),
                api_key=str(body.get("api_key") or ""),
            )
            save_llm_settings(payload)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return api_llm_config()

    @app.post("/api/llm/keys")
    def api_add_llm_key(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
        from liquidbiopsy_agent.agent.llm import add_saved_api_key
        try:
            if set(body) - {"provider", "name", "api_key"}:
                raise ValueError("Provide the provider, key name, and API key.")
            add_saved_api_key(str(body.get("provider") or ""), body.get("name"), body.get("api_key"))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return api_llm_config()

    @app.patch("/api/llm/keys/{provider}/{key_id}")
    def api_update_llm_key(provider: str, key_id: str,
                           body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
        from liquidbiopsy_agent.agent.llm import update_saved_api_key
        try:
            update_saved_api_key(provider, key_id, body)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="API key not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return api_llm_config()

    @app.delete("/api/llm/keys/{provider}/{key_id}")
    def api_delete_llm_key(provider: str, key_id: str) -> dict[str, Any]:
        from liquidbiopsy_agent.agent.llm import delete_saved_api_key
        try:
            delete_saved_api_key(provider, key_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="API key not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return api_llm_config()

    @app.delete("/api/llm/config/{provider}")
    def api_delete_llm_provider(provider: str) -> dict[str, Any]:
        from liquidbiopsy_agent.agent.llm import delete_saved_provider_settings

        try:
            delete_saved_provider_settings(provider)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return api_llm_config()

    @app.post("/api/session/{session_id}/dataset")
    def api_set_dataset(session_id: str, body: DatasetSetRequest) -> dict[str, Any]:
        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        from liquidbiopsy_agent.shell import _set_active_path

        state = sess.to_shell_state()
        try:
            _set_active_path(state, body.path.strip())
            with sess.lock:
                sess.apply_from_shell_state(state)
                sess.profile_dict = None
                sess.plan_dict = None
                sess.current_phase = "idle"
            return sessions.to_response_dict(sess)
        except Exception:
            # Preserve the previous web behavior: selecting a missing path is
            # allowed, and the scan endpoint reports the validation error.
            pass
        with sess.lock:
            sess.active_path = body.path.strip()
            sess.data_sources = []
            sess.profile_dict = None
            sess.plan_dict = None
            sess.current_phase = "idle"
        return sessions.to_response_dict(sess)

    @app.get("/api/session/{session_id}/sources")
    def api_list_sources(session_id: str) -> dict[str, Any]:
        from liquidbiopsy_agent.shell import _state_sources

        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        state = sess.to_shell_state()
        return {"sources": [source.__dict__ for source in _state_sources(state)], "session": sessions.to_response_dict(sess)}

    @app.post("/api/session/{session_id}/sources")
    def api_add_source(session_id: str, body: DatasetSetRequest) -> dict[str, Any]:
        from liquidbiopsy_agent.shell import _add_data_source, _state_sources

        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        state = sess.to_shell_state()
        try:
            added = _add_data_source(state, body.path.strip())
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        with sess.lock:
            sess.apply_from_shell_state(state)
            sess.profile_dict = None
            sess.plan_dict = None
        for source in _state_sources(state):
            ConversationStore().source_workspace(sess.conversation_id or sess.session_id, source.path)
        return {
            "added": [source.__dict__ for source in added],
            "sources": [source.__dict__ for source in _state_sources(state)],
            "session": sessions.to_response_dict(sess),
        }

    @app.delete("/api/session/{session_id}/sources/{selector}")
    def api_remove_source(session_id: str, selector: str) -> dict[str, Any]:
        from liquidbiopsy_agent.shell import _remove_data_source, _state_sources

        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        state = sess.to_shell_state()
        removed = _remove_data_source(state, selector)
        if removed is None:
            raise HTTPException(status_code=404, detail="source not found")
        for thread_id in ConversationStore().for_source(removed.path):
            trash_conversation(thread_id)
        with sess.lock:
            sess.apply_from_shell_state(state)
            sess.profile_dict = None
            sess.plan_dict = None
        return {
            "removed": removed.__dict__,
            "sources": [source.__dict__ for source in _state_sources(state)],
            "session": sessions.to_response_dict(sess),
        }

    @app.delete("/api/session/{session_id}/sources")
    def api_clear_sources(session_id: str) -> dict[str, Any]:
        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        affected = {thread_id for path in _session_result_data_paths(sess)
                    for thread_id in ConversationStore().for_source(path)}
        for thread_id in affected:
            trash_conversation(thread_id)
        with sess.lock:
            sess.active_path = None
            sess.data_sources = []
            sess.profile_dict = None
            sess.plan_dict = None
            sess.current_phase = "idle"
        return {"sources": [], "session": sessions.to_response_dict(sess)}

    @app.delete("/api/workspace-generated")
    def api_delete_workspace_generated(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
        raise HTTPException(status_code=410, detail="Dataset-wide deletion is disabled. Move a conversation to Trash, then permanently delete its owned outputs.")

    @app.delete("/api/session/{session_id}/generated")
    def api_delete_session_generated(session_id: str, body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
        raise HTTPException(status_code=410, detail="Use conversation Trash to manage generated data safely.")

    @app.post("/api/session/{session_id}/scan")
    def api_scan(session_id: str, include_plan: bool = Query(default=True)) -> dict[str, Any]:
        from liquidbiopsy_agent.web import assistant_service

        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        try:
            payload = assistant_service.scan_and_cache_profile(sess, include_plan=include_plan)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        with sess.lock:
            # Planning/scanning is a transient request state in the web UI.  If
            # we keep it on the session after the synchronous endpoint returns,
            # the sidebar looks permanently busy even though no job is active.
            sess.current_phase = "idle"
        payload["session"] = sessions.to_response_dict(sess)
        return payload

    @app.post("/api/session/{session_id}/plan")
    def api_plan(session_id: str, body: PlanRequest) -> dict[str, Any]:
        from liquidbiopsy_agent.web import assistant_service

        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        try:
            payload = assistant_service.replan(sess, body.goal)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        with sess.lock:
            # The plan endpoint is synchronous; leave long-running state to the
            # job manager so completed plan refreshes do not remain "planning".
            sess.current_phase = "idle"
        payload["session"] = sessions.to_response_dict(sess)
        return payload

    @app.post("/api/session/{session_id}/message")
    def api_message(session_id: str, body: ChatRequest) -> dict[str, Any]:
        from liquidbiopsy_agent.web import assistant_service

        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        try:
            payload = assistant_service.handle_message(
                sess,
                body.message,
                image_paths=body.image_paths,
                attachment_ids=body.attachment_ids,
                thread_id=body.thread_id or sess.conversation_id or sess.session_id,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        payload["session"] = sessions.to_response_dict(sess)
        return payload

    @app.post("/api/session/{session_id}/message/job")
    def api_message_job(session_id: str, body: ChatRequest) -> dict[str, Any]:
        from liquidbiopsy_agent.web import assistant_service

        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        try:
            job = jobs.create_job(session_id=session_id, kind="agent_turn", exclusive=True)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        def run(job: Any) -> None:
            payload = assistant_service.handle_message(
                sess, body.message, image_paths=body.image_paths, attachment_ids=body.attachment_ids, thread_id=body.thread_id or sess.conversation_id or sess.session_id,
                emit=lambda event: jobs.append_event(job, event), cancel_event=job.cancel_event,
                register_worker_process=lambda process: jobs.set_worker_process(job, process))
            payload["session"] = sessions.to_response_dict(sess)
            job.result = payload

        jobs.run_in_thread(job, run)
        return {"job_id": job.job_id, "status": job.status, "session_id": session_id}

    @app.post("/api/agent/threads/{thread_id}/steer")
    def api_steer_agent(thread_id: str, body: ChatRequest) -> dict[str, Any]:
        from liquidbiopsy_agent.agent.codex_runtime import get_codex_runtime
        if not body.message.strip():
            raise HTTPException(status_code=400, detail="message is empty")
        if not get_codex_runtime().steer(thread_id, body.message):
            raise HTTPException(status_code=409, detail="No active turn to steer. Send a new message instead.")
        return {"status": "accepted", "thread_id": thread_id}

    @app.get("/api/methods")
    def api_methods(
        query: str = Query(default="", description="Method/tool question, e.g. fragmentomics CNV methylation"),
        limit: int = Query(default=12, ge=1, le=50),
    ) -> dict[str, Any]:
        from liquidbiopsy_agent.methods import recommend_liquid_biopsy_methods

        return recommend_liquid_biopsy_methods(query=query, limit=limit)

    @app.get("/api/tools")
    def api_tools() -> dict[str, Any]:
        from dataclasses import asdict

        from liquidbiopsy_agent.methods import list_external_tool_statuses

        return {"tools": [asdict(status) for status in list_external_tool_statuses()]}

    @app.get("/api/tools/{tool_key}")
    def api_tool_status(tool_key: str) -> dict[str, Any]:
        from dataclasses import asdict

        from liquidbiopsy_agent.methods import external_tool_status

        try:
            return {"tool": asdict(external_tool_status(tool_key))}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/session/{session_id}/methods/advice")
    def api_session_method_advice(session_id: str, body: MethodAdviceRequest) -> dict[str, Any]:
        from liquidbiopsy_agent.methods import recommend_liquid_biopsy_methods, write_method_advice_report

        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        profile = None
        input_path = _session_primary_data_path(sess)
        input_path_value = str(input_path) if input_path is not None else None
        if input_path_value:
            try:
                from liquidbiopsy_agent.agent.assistant import scan_project_profile

                with conversation_scope(sess.conversation_id or sess.session_id):
                    profile = scan_project_profile(input_path_value, fasta_path=sess.fasta_path)
            except Exception:
                profile = None
        advice = recommend_liquid_biopsy_methods(
            query=body.query,
            input_path=input_path_value,
            profile=profile,
            limit=body.limit,
        )
        payload: dict[str, Any] = {"advice": advice}
        if body.write_report:
            output_dir = _session_method_advice_output_dir(sess)
            payload["report"] = write_method_advice_report(
                output_dir=output_dir,
                query=body.query,
                input_path=input_path_value,
                profile=profile,
                limit=body.limit,
            )
            with sess.lock:
                sess.profile_dict = None
                sess.plan_dict = None
        return payload

    from .interaction_routes import install as install_interaction_routes
    install_interaction_routes(app, sessions)

    @app.get("/api/skills")
    def api_list_skills() -> dict[str, Any]:
        return summarize_skill_library()

    @app.post("/api/skills/refresh")
    def api_refresh_skills() -> dict[str, str]:
        refresh_skill_cache()
        return {"status": "ok"}

    @app.get("/api/skills/{skill_id}")
    def api_get_skill(skill_id: str) -> dict[str, Any]:
        doc = read_skill_document(skill_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="skill not found")
        from liquidbiopsy_agent.agent.skill_reviews import effective_body
        return {
            "skill_id": doc.skill_id,
            "title": doc.title,
            "source": doc.source,
            "domains": list(doc.domains),
            "summary": doc.summary,
            "path": str(doc.path),
            "updated_at": doc.updated_at,
            "body": effective_body(f"{doc.source}:{doc.skill_id}", doc.body),
        }

    @app.get("/api/skills/{skill_key}/load")
    def api_load_skill(skill_key: str, reference: str | None = None) -> dict[str, Any]:
        from liquidbiopsy_agent.agent.skill_runtime import load_skill
        try:
            return load_skill(skill_key, reference=reference)
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/session/{session_id}/skills/ingest")
    def api_ingest_skill(session_id: str, body: SkillIngestRequest) -> dict[str, Any]:
        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        try:
            state = sess.to_shell_state()
            result = ingest_skill_source(
                body.source,
                llm_client=state.llm_client(),
                skill_id=body.skill_id,
                title=body.title,
                domains=body.domains,
            )
            refresh_skill_cache()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"skill": result, "library": summarize_skill_library()}

    @app.post("/api/session/{session_id}/skills/remember")
    def api_remember_skill(session_id: str, body: SkillRememberRequest) -> dict[str, Any]:
        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        try:
            state = sess.to_shell_state()
            memory_type = body.memory_type.strip().lower()
            if memory_type in {"personal", "preference", "user", "user_preference", "user-preference"}:
                result = remember_user_preference(body.note, llm_client=state.llm_client(), domains=body.domains)
            elif memory_type in {"professional", "expert", "practice", "observation"}:
                result = remember_professional_observation(body.note, llm_client=state.llm_client(), domains=body.domains)
            else:
                raise ValueError("memory_type must be 'professional' or 'personal'")
            refresh_skill_cache()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"skill": result, "library": summarize_skill_library()}

    @app.post("/api/session/{session_id}/uploads")
    def api_uploads(session_id: str, body: dict[str, Any]) -> dict[str, Any]:
        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        files = body.get("files")
        if not isinstance(files, list):
            raise HTTPException(status_code=400, detail="files must be a list")

        from .uploads import store_uploads
        try:
            return {"files": store_uploads(sess.conversation_id or session_id, files)}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/session/{session_id}/autopilot")
    def api_autopilot(
        session_id: str,
        thread_id: str | None = Query(default=None),
        max_steps: int | None = Query(default=None, ge=1, le=50),
    ) -> JobSummary:
        from liquidbiopsy_agent.web import assistant_service

        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        try:
            job = assistant_service.start_autopilot_job(
                sess,
                jobs=jobs,
                thread_id=thread_id,
                max_steps=max_steps,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return JobSummary(
            job_id=job.job_id,
            session_id=job.session_id,
            kind=job.kind,
            status=job.status,
            created_at=job.created_at,
            finished_at=job.finished_at,
            error=job.error,
            result=job.result,
        )

    @app.post("/api/session/{session_id}/tasks/{task_key}/run")
    def api_run_task(
        session_id: str,
        task_key: str,
        thread_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        from liquidbiopsy_agent.web import assistant_service

        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        try:
            return assistant_service.run_single_task(sess, task_key, thread_id=thread_id)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/session/{session_id}/tasks/{task_key}/job")
    def api_run_task_job(
        session_id: str,
        task_key: str,
        thread_id: str | None = Query(default=None),
    ) -> JobSummary:
        from liquidbiopsy_agent.web import assistant_service

        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        try:
            job = assistant_service.start_single_task_job(
                sess,
                task_key=task_key,
                jobs=jobs,
                thread_id=thread_id,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return JobSummary(
            job_id=job.job_id,
            session_id=job.session_id,
            kind=job.kind,
            status=job.status,
            created_at=job.created_at,
            finished_at=job.finished_at,
            error=job.error,
            result=job.result,
        )

    def trash_conversation(thread_id: str, snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
        from liquidbiopsy_agent.agent.codex_runtime import get_codex_runtime

        store = ConversationStore()
        # Block new requests before interrupting writers; restore is only safe
        # after all owned workers have actually exited.
        store.trash(thread_id, snapshot, move_outputs=False)
        active = [j for s in sessions.for_conversation(thread_id) for j in jobs.pending_writers(s.session_id)]
        for job in active:
            jobs.force_cancel(job, message="Conversation moved to Trash.")
        get_codex_runtime().pause_thread(thread_id)
        for job in active:
            if job.thread:
                job.thread.join(timeout=10)
                if job.thread.is_alive():
                    raise HTTPException(status_code=409, detail="The conversation is hidden while its worker stops. Retry shortly.")
        return store.finish_trash(thread_id)

    @app.post("/api/conversations/status")
    def api_conversation_status(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
        ids = body.get("ids", [])
        if not isinstance(ids, list) or len(ids) > 5000 or any(not isinstance(key, str) for key in ids):
            raise HTTPException(status_code=400, detail="Expected a list of conversation IDs.")
        store = ConversationStore()
        try:
            return {"conversations": [
                {"id": key, "status": (store.read(key) or {}).get("status", "unknown")}
                for key in dict.fromkeys(ids)
            ]}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/conversations/trash")
    def api_list_trash() -> dict[str, Any]:
        return {"conversations": ConversationStore().list(status="trashed")}

    @app.post("/api/conversations/trash")
    def api_trash_conversations(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
        snapshots = {str(s["id"]): s for s in body.get("conversations", []) if isinstance(s, dict) and s.get("id")}
        ids = set(snapshots)
        # Secondary-source associations are known by the backend, while their
        # complete UI history may only be present in the client's snapshot cache.
        cached = {str(s["id"]): s for s in body.get("snapshot_cache", []) if isinstance(s, dict) and s.get("id")}
        cached.update(snapshots)
        for path in body.get("source_paths", []):
            ids.update(ConversationStore().for_source(path))
        try:
            records = [trash_conversation(key, cached.get(key)) for key in sorted(ids)]
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"conversations": records}

    @app.delete("/api/agent/threads/{thread_id}")
    def api_delete_agent_thread(thread_id: str, body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
        try:
            return trash_conversation(thread_id, body.get("snapshot"))
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/conversations/{thread_id}/restore")
    def api_restore_conversation(thread_id: str) -> dict[str, Any]:
        try:
            if any(j.thread and j.thread.is_alive() for s in sessions.for_conversation(thread_id)
                   for j in jobs.pending_writers(s.session_id)):
                raise ValueError("A worker is still stopping. Retry shortly.")
            return ConversationStore().restore(thread_id)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.delete("/api/conversations/{thread_id}/purge")
    def api_purge_conversation(thread_id: str) -> dict[str, str]:
        from liquidbiopsy_agent.agent.langgraph_runtime import get_liquid_agent_runtime
        store = ConversationStore()
        record = store.read(thread_id)
        if not record or record["status"] != "trashed":
            raise HTTPException(status_code=409, detail="Move this conversation to Trash before permanent deletion.")
        if not record.get("purge_started"):
            trash_conversation(thread_id)
        try:
            store.begin_purge(thread_id)
            get_liquid_agent_runtime().delete_thread(thread_id)
            store.purge(thread_id)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        for sess in sessions.for_conversation(thread_id):
            jobs.forget_session(sess.session_id)
        sessions.forget_conversation(thread_id)
        return {"id": thread_id, "status": "deleted"}

    @app.get("/api/activity")
    def api_activity() -> dict[str, Any]:
        # Only task identity and its attached source scope belong in the sidebar.
        # Never serialize sessions here: they also hold credentials and history.
        active = []
        for job in jobs.active_jobs():
            sess = sessions.get(job.session_id)
            if sess is None or not sess.conversation_id:
                continue
            paths = [str(source["path"]) for source in list(sess.data_sources) if source.get("path")]
            if not paths and sess.active_path:
                paths.append(str(sess.active_path))
            active.append({"conversation_id": sess.conversation_id, "job_id": job.job_id,
                           "status": job.status, "source_paths": list(dict.fromkeys(paths))})
        completed = []
        for job in jobs.finished_jobs():
            sess = sessions.get(job.session_id)
            if sess is not None and sess.conversation_id:
                completed.append({"conversation_id": sess.conversation_id, "job_id": job.job_id,
                                  "status": job.status, "finished_at": job.finished_at})
        return {"tasks": active, "completed": completed}

    @app.get("/api/jobs/{job_id}")
    def api_job(job_id: str) -> JobSummary:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        return JobSummary(
            job_id=job.job_id,
            session_id=job.session_id,
            kind=job.kind,
            status=job.status,
            created_at=job.created_at,
            finished_at=job.finished_at,
            error=job.error,
            result=job.result,
        )

    @app.post("/api/jobs/{job_id}/cancel")
    def api_cancel_job(
        job_id: str,
        force: bool = Query(default=False),
        body: dict[str, Any] = Body(default_factory=dict),
    ) -> dict[str, str]:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        force_requested = bool(force or body.get("force"))
        status = jobs.request_cancel(
            job,
            message=(
                "Cancel requested for this run. The local web service will remain open."
                if force_requested
                else None
            ),
        )
        if force_requested:
            status = jobs.force_cancel(
                job,
                message="Cancel requested for this run. The local web service remains open.",
            )
            return {"status": status}
        _arm_cancel_watchdog(job, reason="safe stop timeout")
        _schedule_stalled_cancel_escalation(job.job_id)
        return {"status": status}

    @app.get("/api/jobs/{job_id}/events")
    async def api_job_events(job_id: str) -> StreamingResponse:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")

        async def event_gen():
            cursor = 0
            stream_started = time.monotonic()
            last_payload_at = stream_started
            heartbeat_seconds = max(1.0, float(os.environ.get("LIQUID_AGENT_JOB_HEARTBEAT_SECONDS", "5.0")))
            while True:
                chunk, cursor = jobs.snapshot_events(job, cursor)
                if chunk:
                    for item in chunk:
                        yield format_sse(item)
                        last_payload_at = time.monotonic()
                        if item.get("kind") == "done":
                            return
                else:
                    now = time.monotonic()
                    if job.status not in ACTIVE_JOB_STATUSES:
                        for item in job_terminal_status_payloads(status=job.status, result=job.result):
                            yield format_sse(item)
                        return
                    if now - last_payload_at >= heartbeat_seconds:
                        yield format_sse(job_heartbeat_payload(status=job.status, elapsed_seconds=now - stream_started))
                        last_payload_at = now
                await asyncio.sleep(0.25)

        return StreamingResponse(event_gen(), media_type="text/event-stream")

    @app.get("/api/session/{session_id}/ddpcr-review")
    def api_ddpcr_review(session_id: str, artifact_id: str = Query(..., pattern=r"^artifact:[0-9a-f]{16}$"),
                         well_index: int = Query(0, ge=0, le=31), status: str = Query("all"),
                         offset: int = Query(0, ge=0, le=50000), limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
        try:
            return ddpcr_reviews.get(session_id, artifact_id, well_index=well_index, status=status, offset=offset, limit=limit)
        except ReviewSessionUnavailable as exc:
            raise HTTPException(404, str(exc)) from exc
        except (ReviewConflict, ValueError, PermissionError, RuntimeError, TimeoutError, InterruptedError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except (KeyError, TypeError) as exc:
            raise HTTPException(409, "Registered D6 review data is incomplete or invalid; inspect the original result.") from exc

    @app.post("/api/session/{session_id}/ddpcr-review")
    def api_submit_ddpcr_review(session_id: str, body: DDPCRReviewRequest) -> dict[str, Any]:
        try:
            return ddpcr_reviews.submit(session_id, body)
        except ReviewSessionUnavailable as exc:
            raise HTTPException(404, str(exc)) from exc
        except (ReviewConflict, ValueError, PermissionError, RuntimeError, TimeoutError, InterruptedError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except (KeyError, TypeError) as exc:
            raise HTTPException(409, "Registered D6 review data is incomplete or invalid; inspect the original result.") from exc

    @app.get("/api/session/{session_id}/results")
    def api_results(session_id: str) -> dict[str, Any]:
        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        payload = _collect_session_results(sess)
        if payload is None:
            raise HTTPException(status_code=400, detail="dataset/source path not set")
        return payload

    @app.delete("/api/session/{session_id}/results")
    def api_delete_results(session_id: str, body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        raw_paths: list[Any] = []
        if body.get("path"):
            raw_paths.append(body.get("path"))
        if isinstance(body.get("paths"), list):
            raw_paths.extend(body.get("paths") or [])
        requested_paths = [str(path).strip() for path in raw_paths if str(path or "").strip()]
        if not requested_paths:
            raise HTTPException(status_code=400, detail="path is required")

        delete_paths, skipped = _collect_deletable_result_files(sess, requested_paths)
        deleted: list[str] = []
        missing: list[str] = []
        errors: list[str] = []
        for path in delete_paths:
            if not path.exists():
                missing.append(str(path))
                continue
            try:
                path.unlink()
                deleted.append(str(path))
            except Exception as exc:
                errors.append(f"{path}: {exc}")

        with sess.lock:
            sess.profile_dict = None
            sess.plan_dict = None
        refreshed = _collect_session_results(sess)
        return {
            "deleted": deleted,
            "missing": missing,
            "skipped": skipped,
            "errors": errors,
            "results": refreshed,
        }

    @app.get("/api/session/{session_id}/file")
    def api_read_file(session_id: str, path: str = Query(..., description="Path relative to data root")) -> dict[str, Any]:
        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        try:
            _require_session_artifact(sess, path, path_kind="preview file")
            return read_text_file(rel_path=path)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/session/{session_id}/artifact")
    def api_artifact(session_id: str, path: str = Query(..., description="Path relative to data root"),
                     download: bool = Query(False)) -> FileResponse:
        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail="session not found")
        try:
            resolved = _require_session_artifact(sess, path, path_kind="artifact file")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return FileResponse(resolved, filename=resolved.name if download else None,
                            headers={"X-Content-Type-Options": "nosniff"})

    @app.get("/api/session/{session_id}/figure-export")
    def api_figure_export_available(session_id: str, path: str = Query(...), thread_id: str = Query(...)) -> dict[str, Any]:
        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(404, "session not found")
        try:
            source, _ = _figure_export_source(sess, path, thread_id)
            from liquidbiopsy_agent.visualization.figure_export import source_status
            try:
                status = source_status(source)
            except ValueError as exc:
                return {"available": False, "reason": "historical_missing_source" if "historical figure" in str(exc)
                        else "frozen_source_unavailable", "detail": str(exc)}
            return status
        except (ValueError, PermissionError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/session/{session_id}/figure-export")
    def api_figure_export(session_id: str, body: FigureExportRequest) -> dict[str, Any]:
        sess = sessions.get(session_id)
        if sess is None:
            raise HTTPException(404, "session not found")
        try:
            source, workspace = _figure_export_source(sess, body.path, body.thread_id)
            from liquidbiopsy_agent.visualization.figure_export import export_variant, source_status
            from uuid import uuid4
            status = source_status(source)
            frozen = status.get("scene_sha256")
            if ((frozen and (body.image_sha256 is not None or body.scene_sha256 != frozen))
                    or (not frozen and (body.scene_sha256 is not None or body.image_sha256 != status.get("image_sha256")))):
                raise ValueError("The figure source changed. Reopen the export options and try again.")
            target = workspace / "analysis" / "figure_exports" / uuid4().hex
            if target.parent.resolve() != target.parent or any(p.is_symlink() for p in target.parents):
                raise PermissionError("Figure exports must remain inside the owned workspace.")
            result = export_variant(source, target, formats=(body.format,), dpi=body.dpi)
            results = _collect_session_results(sess)
            exported = target / ("figure." + body.format)
            artifact = next((a for a in (results or {}).get("artifacts", [])
                             if _resolve_artifact_path(a["path"], path_kind="figure export") == exported), None)
            if artifact is None:
                raise ValueError("The exported figure could not be registered in Results.")
            return {**result, "artifact": artifact, "results": results}
        except (ValueError, PermissionError, OSError) as exc:
            raise HTTPException(400, str(exc)) from exc

    # Optional static UI (production build)
    repo_root = application_root()
    dist = repo_root / "frontend" / "dist"
    docs_site = dist / "docs"
    if (docs_site / "en" / "index.html").is_file():
        app.mount("/docs", StaticFiles(directory=docs_site, html=True), name="documentation")
    if (dist / "index.html").is_file() and (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/liquid-biopsy.png")
        async def liquid_biopsy_background() -> FileResponse:
            return FileResponse(dist / "liquid-biopsy.png")

        @app.get("/liquid-agent-drop-logo-v3.png")
        async def liquid_agent_logo() -> FileResponse:
            return FileResponse(dist / "liquid-agent-drop-logo-v3.png", media_type="image/png")

        @app.get("/favicon.ico")
        async def liquid_agent_favicon() -> FileResponse:
            return FileResponse(dist / "liquid-agent-drop-logo-v3.png", media_type="image/png")

        @app.api_route("/", methods=["GET", "HEAD"])
        async def spa_index() -> FileResponse:
            return FileResponse(
                dist / "index.html",
                headers={"X-Liquid-Agent-Service": "liquidbiopsy-agent-web"},
            )

    return app


app = create_app()
