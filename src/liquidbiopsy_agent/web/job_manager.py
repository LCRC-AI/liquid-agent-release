from __future__ import annotations

import json
import os
import signal
import threading
import time
import traceback
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class JobRecord:
    job_id: str
    session_id: str
    kind: str
    status: str = "queued"
    created_at: str = field(default_factory=_utc_now)
    finished_at: str | None = None
    error: str | None = None
    result: dict[str, Any] | None = None
    events: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=8000))
    event_base_index: int = 0
    event_next_index: int = 0
    cancel_event: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)
    thread: threading.Thread | None = None
    worker_process: Any | None = None
    cancel_watchdog_path: str | None = None


class JobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, JobRecord] = {}
        self._lock = threading.Lock()

    def create_job(self, *, session_id: str, kind: str, exclusive: bool = False) -> JobRecord:
        jid = str(uuid.uuid4())
        job = JobRecord(job_id=jid, session_id=session_id, kind=kind, status="queued")
        with self._lock:
            if exclusive and any(j.session_id == session_id and j.status in
                                 {"queued", "running", "cancelling", "force_stopping"}
                                 for j in self._jobs.values()):
                raise ValueError("A turn is active. Stop it or send a steering message.")
            self._jobs[jid] = job
        return job

    def get(self, job_id: str) -> JobRecord | None:
        with self._lock:
            return self._jobs.get(job_id)

    def active_jobs(self, *, session_id: str | None = None) -> list[JobRecord]:
        with self._lock:
            jobs = list(self._jobs.values())
        return [
            job
            for job in jobs
            if (session_id is None or job.session_id == session_id)
            and job.status in {"queued", "running", "cancelling", "force_stopping"}
        ]

    def forget_session(self, session_id: str) -> None:
        with self._lock:
            self._jobs = {key: job for key, job in self._jobs.items() if job.session_id != session_id}

    def finished_jobs(self) -> list[JobRecord]:
        with self._lock:
            return [job for job in self._jobs.values() if job.finished_at is not None
                    and job.status not in {"queued", "running", "cancelling", "force_stopping"}][-200:]

    def pending_writers(self, session_id: str) -> list[JobRecord]:
        with self._lock:
            return [job for job in self._jobs.values() if job.session_id == session_id
                    and (job.status in {"queued", "running", "cancelling", "force_stopping"}
                         or (job.thread and job.thread.is_alive()))]

    def cancel_active(self, *, session_id: str | None = None, message: str | None = None) -> int:
        count = 0
        for job in self.active_jobs(session_id=session_id):
            self.request_cancel(job, message=message)
            count += 1
        return count

    def request_cancel(self, job: JobRecord, *, message: str | None = None) -> str:
        job.cancel_event.set()
        with job.lock:
            if job.status in {"queued", "running"}:
                job.status = "cancelling"
            status = job.status
            self._append_event_locked(
                job,
                {
                    "kind": "cancel_requested",
                    "message": message
                    or (
                        "Stop requested. Waiting for the current safe checkpoint; completed sample-level outputs "
                        "will be preserved for continue/restart."
                    ),
                    "status": status,
                },
            )
            self._append_event_locked(job, {"kind": "job_status", "status": status})
        return status

    def force_cancel(self, job: JobRecord, *, message: str | None = None) -> str:
        """Stop the isolated analysis worker without terminating the web service."""
        job.cancel_event.set()
        self.terminate_worker_process(job)
        with job.lock:
            if job.status not in {"completed", "failed", "cancelled", "completed_with_skips", "blocked"}:
                job.status = "cancelling" if job.kind == "agent_turn" and job.thread and job.thread.is_alive() else "cancelled"
            status = job.status
            self._append_event_locked(
                job,
                {
                    "kind": "cancel_requested",
                    "message": message
                    or (
                        "Cancel requested for this run. The web service remains open; "
                        "the worker will exit at the next checkpoint."
                    ),
                    "status": status,
                    "force": True,
                },
            )
            self._append_event_locked(job, {"kind": "job_status", "status": status})
            if status == "cancelled":
                self._append_event_locked(job, {"kind": "done", "job_status": status})
        return status

    def set_worker_process(self, job: JobRecord, process: Any | None) -> None:
        with job.lock:
            job.worker_process = process

    def terminate_worker_process(self, job: JobRecord, *, grace_seconds: float = 0.6) -> bool:
        """Terminate one analysis process group while keeping FastAPI alive."""

        with job.lock:
            process = job.worker_process
        if process is None or not getattr(process, "is_alive", lambda: False)():
            return False
        pid = int(getattr(process, "pid", 0) or 0)
        try:
            if os.name != "nt" and pid > 0:
                os.killpg(pid, signal.SIGTERM)
            else:
                process.terminate()
        except (ProcessLookupError, PermissionError, OSError):
            try:
                process.terminate()
            except Exception:
                pass
        deadline = time.monotonic() + max(0.0, grace_seconds)
        while process.is_alive() and time.monotonic() < deadline:
            process.join(timeout=0.05)
        if process.is_alive():
            try:
                if os.name != "nt" and pid > 0:
                    os.killpg(pid, signal.SIGKILL)
                elif hasattr(process, "kill"):
                    process.kill()
                else:
                    process.terminate()
            except (ProcessLookupError, PermissionError, OSError):
                pass
            process.join(timeout=0.5)
        with job.lock:
            if job.worker_process is process:
                job.worker_process = None
        return True

    def _append_event_locked(self, job: JobRecord, payload: dict[str, Any]) -> None:
        maxlen = job.events.maxlen
        if maxlen is not None and len(job.events) >= maxlen:
            job.event_base_index += 1
        job.events.append(payload)
        job.event_next_index += 1

    def append_event(self, job: JobRecord, payload: dict[str, Any]) -> None:
        with job.lock:
            self._append_event_locked(job, payload)

    def snapshot_events(self, job: JobRecord, start: int) -> tuple[list[dict[str, Any]], int]:
        with job.lock:
            base = job.event_base_index
            events = list(job.events)
            next_index = job.event_next_index
            safe_start = max(base, min(start, next_index))
            offset = max(0, safe_start - base)
            return events[offset:], next_index

    def run_in_thread(self, job: JobRecord, target: Callable[[JobRecord], None]) -> None:
        def wrapper() -> None:
            start_status = "cancelling" if job.cancel_event.is_set() else "running"
            with job.lock:
                job.status = start_status
                self._append_event_locked(job, {"kind": "job_status", "status": start_status})
            try:
                if job.cancel_event.is_set():
                    job.status = "cancelled"
                    return
                target(job)
                if job.cancel_event.is_set():
                    job.status = "cancelled"
                else:
                    job.status = "completed"
            except Exception as exc:  # pragma: no cover - surfaced to UI
                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}"
                self.append_event(
                    job,
                    {
                        "kind": "error",
                        "message": job.error,
                        "traceback": traceback.format_exc(),
                    },
                )
            finally:
                self.terminate_worker_process(job, grace_seconds=0.2)
                with job.lock:
                    watchdog_path = job.cancel_watchdog_path
                    job.cancel_watchdog_path = None
                if watchdog_path:
                    try:
                        os.unlink(watchdog_path)
                    except FileNotFoundError:
                        pass
                    except Exception:
                        pass
                job.finished_at = _utc_now()
                self.append_event(job, {"kind": "job_status", "status": job.status})
                self.append_event(job, {"kind": "done", "job_status": job.status})

        t = threading.Thread(target=wrapper, name=f"liquid-web-{job.job_id}", daemon=True)
        job.thread = t
        t.start()


def format_sse(data: dict[str, Any]) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"
