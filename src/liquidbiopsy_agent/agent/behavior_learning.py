"""Private, conditional behavior experience and safe local contribution packages.

This store records categories and provenance references, never raw conversations,
patient data, tool parameters or model reasoning. Experience remains advisory;
it does not modify tools, permissions, accepted Skills or model weights.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import threading
from typing import Any, Callable
from uuid import uuid4
import zipfile

from liquidbiopsy_agent.user_storage import config_root, private_directory

SCHEMA_VERSION = 1
MAX_PACKAGE_BYTES = 10 * 1024 * 1024
DORMANT_DAYS = 90
_LOCK = threading.RLock()

CONDITION_VALUES = {
    "assay_type": {"cfdna", "cfrna", "ctdna", "chromatin", "platelet_rna", "small_rna", "ctc", "digital_pcr", "proteomics", "metabolomics", "extracellular_vesicles", "multi_analyte", "ddpcr", "methylation", "fragmentomics", "unknown"},
    "task_type": {"exploratory", "differential_analysis", "biomarker_validation", "longitudinal", "method_comparison", "paper_reproduction", "quality_control", "prediction", "interpretation", "assay_design", "unknown"},
    "data_type": {"raw_reads", "alignments", "counts", "expression_matrix", "feature_matrix", "variant_table", "fragment_table", "protein_table", "metabolite_table", "droplet_table", "metadata", "results", "unknown"},
    "stage": {"intake", "planning", "quality_control", "analysis", "validation", "interpretation", "reporting", "recovery", "unknown"},
    "cohort_structure": {"independent", "paired", "repeated", "unknown"},
    "value_semantics": {"counts", "normalized", "log_transformed", "continuous", "binary", "categorical", "unknown"},
}
ACTION_TEMPLATES = {
    "inspect_existing_results": "Inspect relevant existing results before suggesting another analysis.",
    "clarify_research_goal": "Clarify the research goal when it changes the choice of analysis.",
    "confirm_input_semantics": "Check input representation and processing stage before selecting a method.",
    "check_assay_compatibility": "Check that the method supports the current assay and specimen context.",
    "check_repeated_measures": "Check patient-level dependence and repeated measurements before choosing a statistical design.",
    "check_batch_confounding": "Check batch and study-group confounding before proposing batch adjustment.",
    "review_outlier_evidence": "Review technical evidence and the consequences of exclusion before handling an outlier.",
    "check_training_leakage": "Check participant-level splitting and training-only preprocessing before evaluating a predictor.",
    "verify_tool_contract": "Verify the current executable tool contract before publishing a runnable plan.",
    "verify_output_evidence": "Verify actual outputs and scientific evidence before interpreting a completed operation.",
    "preserve_completed_results": "Use relevant completed work and avoid proposing duplicate execution without a reason.",
    "diagnose_runtime_first": "Check input, resources, contracts and runtime errors before attributing a failure to model capacity.",
    "verify_resource_scope": "Check resource availability and disclosure scope for the current task.",
}
ISSUE_ACTIONS = {
    "duplicate_work": {"inspect_existing_results", "preserve_completed_results"},
    "unclear_intent": {"clarify_research_goal"},
    "input_semantics": {"confirm_input_semantics"},
    "assay_mismatch": {"check_assay_compatibility"},
    "repeated_measures": {"check_repeated_measures"},
    "batch_confounding": {"check_batch_confounding"},
    "outlier_handling": {"review_outlier_evidence"},
    "data_leakage": {"check_training_leakage"},
    "unsupported_capability": {"verify_tool_contract"},
    "unsupported_interpretation": {"verify_output_evidence"},
    "failure_recovery": {"diagnose_runtime_first"},
    "resource_scope": {"verify_resource_scope"},
}
SCIENTIFIC_ACTIONS = {"confirm_input_semantics", "check_assay_compatibility", "check_repeated_measures", "check_batch_confounding", "review_outlier_evidence", "check_training_leakage", "verify_output_evidence"}
# Reviewed checks may be useful before their original observation stage. This
# application-owned mapping is never supplied or broadened by a learned model.
ACTION_STAGES = {
    "inspect_existing_results": {"intake", "planning", "interpretation"},
    "preserve_completed_results": {"planning", "analysis", "interpretation"},
    "clarify_research_goal": {"intake", "planning"},
    "confirm_input_semantics": {"intake", "planning", "quality_control", "analysis"},
    "check_assay_compatibility": {"intake", "planning", "quality_control", "analysis"},
    "check_repeated_measures": {"intake", "planning", "quality_control", "analysis", "validation"},
    "check_batch_confounding": {"intake", "planning", "quality_control", "analysis", "validation"},
    "review_outlier_evidence": {"planning", "quality_control", "analysis", "validation"},
    "check_training_leakage": {"planning", "quality_control", "analysis", "validation"},
    "verify_tool_contract": {"intake", "planning", "analysis", "recovery"},
    "verify_output_evidence": {"analysis", "validation", "interpretation", "reporting"},
    "diagnose_runtime_first": {"analysis", "recovery"},
    "verify_resource_scope": {"intake", "planning", "analysis", "recovery"},
}
TRIGGERS = {"user_correction", "verified_result", "recovered_failure"}
STATUSES = {"candidate", "active", "conflicted", "dormant", "disabled", "forgotten"}
_OPPOSITES: dict[str, str] = {}
_DEFAULTS = {"enabled": True, "clear_before": "", "generation": 0, "daily_request_limit": 20, "input_char_limit": 8000, "output_token_limit": 1200, "timeout_seconds": 45}
BUDGET_BOUNDS = {"daily_request_limit": (0, 20), "input_char_limit": (1000, 8000), "output_token_limit": (128, 1200), "timeout_seconds": (5, 45)}
_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS episodes (
 id TEXT PRIMARY KEY, contribution_id TEXT UNIQUE NOT NULL, event_key TEXT UNIQUE NOT NULL,
 source_hash TEXT NOT NULL, event_hash TEXT NOT NULL, source_version INTEGER NOT NULL,
 event_time TEXT NOT NULL, trigger TEXT NOT NULL, conditions TEXT NOT NULL,
 explicit_correction INTEGER NOT NULL, verified INTEGER NOT NULL, disclosure TEXT NOT NULL,
 valid INTEGER NOT NULL DEFAULT 1, processed INTEGER NOT NULL DEFAULT 0,
 case_metadata TEXT NOT NULL DEFAULT '{}',
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS experiences (
 id TEXT PRIMARY KEY, contribution_id TEXT UNIQUE NOT NULL, signature TEXT UNIQUE NOT NULL,
 issue TEXT NOT NULL, action TEXT NOT NULL, conditions TEXT NOT NULL,
 risk TEXT NOT NULL, disclosure TEXT NOT NULL, status TEXT NOT NULL,
 version INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 last_supported_at TEXT NOT NULL, last_used_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS evidence (
 experience_id TEXT NOT NULL REFERENCES experiences(id), episode_id TEXT NOT NULL REFERENCES episodes(id),
 PRIMARY KEY(experience_id,episode_id)
);
CREATE TABLE IF NOT EXISTS conflicts (
 experience_id TEXT NOT NULL REFERENCES experiences(id), episode_id TEXT NOT NULL REFERENCES episodes(id),
 PRIMARY KEY(experience_id,episode_id)
);
CREATE TABLE IF NOT EXISTS invalid_sources (
 source_hash TEXT PRIMARY KEY, minimum_version INTEGER NOT NULL DEFAULT 0, permanent INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS usages (
 id INTEGER PRIMARY KEY AUTOINCREMENT, experience_id TEXT NOT NULL, version INTEGER NOT NULL, used_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS episode_source ON episodes(source_hash,event_hash);
CREATE INDEX IF NOT EXISTS evidence_episode ON evidence(episode_id);
"""


def learning_root() -> Path:
    return config_root() / "behavior-learning"


def _dump(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _product_version() -> str:
    from importlib.metadata import PackageNotFoundError, version
    try:
        return version("liquidbiopsy-agent")
    except PackageNotFoundError:
        return "development"


def _contribution_id(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value):
        raise ValueError("Invalid stored contribution identifier.")
    return value


def _case_metadata(value: Any) -> dict:
    """Revalidate stored structured provenance before it enters an export."""
    if not isinstance(value, dict):
        raise ValueError("Stored experience metadata must be an object.")
    result = {key: value[key] for key in ("prior_action", "corrected_action") if value.get(key) in ACTION_TEMPLATES}
    if value.get("correction_kind") in {"input_check", "planning", "execution_recovery", "interpretation", "continuity"}:
        result["correction_kind"] = value["correction_kind"]
    for key in ("agent_version", "skill_version", "tool_contract_version"):
        item = value.get(key)
        if isinstance(item, str) and (item == "development" or re.fullmatch(r"[0-9]{1,4}\.[0-9]{1,4}(?:\.[0-9]{1,4})?", item)):
            result[key] = item
    schema = value.get("behavior_schema_version")
    if isinstance(schema, int) and not isinstance(schema, bool) and 1 <= schema <= SCHEMA_VERSION:
        result["behavior_schema_version"] = schema
    if isinstance(value.get("tool_events"), list):
        from .privacy import behavior_event_summary
        events = [behavior_event_summary(item.get("tool", ""), item) for item in value["tool_events"][:24] if isinstance(item, dict)]
        if any(events):
            result["tool_events"] = [item for item in events if item]
    return result


def _time(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _conditions(value: Any) -> dict[str, str]:
    if not isinstance(value, dict) or set(value) - set(CONDITION_VALUES):
        raise ValueError("Experience conditions must use supported category fields.")
    result = {}
    for key, item in value.items():
        if not isinstance(item, str):
            raise ValueError("Experience condition values must be categories.")
        item = item.lower().replace("-", "_").replace(" ", "_")
        aliases = {"cf_dna": "cfdna", "cf_rna": "cfrna", "ct_dna": "ctdna", "cell_free_rna": "cfrna", "cell_free_dna": "cfdna", "cell_free_chromatin": "chromatin"}
        item = aliases.get(item, item)
        if item not in CONDITION_VALUES[key]:
            raise ValueError("Unsupported experience condition category.")
        if item != "unknown":
            result[key] = item
    return result


def has_applicable_scope(action: str, conditions: dict[str, str]) -> bool:
    """Scientific advice needs at least one confirmed fact beyond workflow stage."""
    return action not in SCIENTIFIC_ACTIONS or any(key != "stage" for key in conditions)


def _atomic_json(path: Path, value: dict) -> None:
    fd, name = tempfile.mkstemp(prefix=".learning-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(_dump(value))
            handle.flush()
            os.fsync(handle.fileno())
        Path(name).chmod(0o600)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


class BehaviorLearningStore:
    """Transaction-safe per-user learning store; all generated advice is bounded."""

    def __init__(self, root: Path | None = None, *, clock: Callable[[], datetime] | None = None):
        self.root = Path(root) if root is not None else learning_root()
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def _now(self) -> str:
        return _time(self.clock()).isoformat()

    @contextmanager
    def _locked(self):
        with _LOCK:
            private_directory(self.root)
            lockpath = self.root / ".lock"
            if lockpath.is_symlink():
                raise ValueError("Learning storage cannot use symbolic links.")
            with lockpath.open("a+b") as handle:
                lockpath.chmod(0o600)
                if os.name != "nt":
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                else:
                    import msvcrt
                    if handle.tell() == 0:
                        handle.write(b"0")
                        handle.flush()
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    if os.name != "nt":
                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                    else:
                        handle.seek(0)
                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

    def _settings(self) -> dict:
        path = self.root / "control.json"
        if path.is_symlink():
            raise ValueError("Learning control cannot be a symbolic link.")
        try:
            value = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except (OSError, ValueError) as exc:
            # Do not accidentally enable learning after a corrupted pause/clear record.
            raise ValueError("Learning control settings are unreadable.") from exc
        if not isinstance(value, dict):
            raise ValueError("Learning control settings are invalid.")
        result = {**_DEFAULTS, **{key: value[key] for key in _DEFAULTS if key in value}}
        if not isinstance(result["enabled"], bool) or isinstance(result["generation"], bool) or not isinstance(result["generation"], int) or result["generation"] < 0:
            raise ValueError("Learning control settings are invalid.")
        if not isinstance(result["clear_before"], str):
            raise ValueError("Learning control settings are invalid.")
        if result["clear_before"]:
            try:
                _time(result["clear_before"])
            except (TypeError, ValueError) as exc:
                raise ValueError("Learning clear watermark is invalid.") from exc
        user_settings = self.root / "settings.json"
        if user_settings.is_symlink():
            raise ValueError("Learning settings cannot be a symbolic link.")
        if user_settings.exists():
            try:
                public = json.loads(user_settings.read_text(encoding="utf-8"))
                if not isinstance(public, dict) or set(public) - {"enabled", "daily_request_limit", "input_char_limit", "output_token_limit", "timeout_seconds"}:
                    raise ValueError("Unsupported learning settings.")
                if "enabled" in public and not isinstance(public["enabled"], bool):
                    raise ValueError("Learning enabled must be a boolean.")
                for key, bounds in BUDGET_BOUNDS.items():
                    if key in public and (isinstance(public[key], bool) or not isinstance(public[key], int) or not bounds[0] <= public[key] <= bounds[1]):
                        raise ValueError("Learning budgets are outside supported limits.")
                result.update(public)
            except (OSError, ValueError) as exc:
                raise ValueError("Learning settings are invalid; background learning is suspended.") from exc
        else:
            _atomic_json(user_settings, {key: result[key] for key in ("enabled", "daily_request_limit", "input_char_limit", "output_token_limit", "timeout_seconds")})
        for key, bounds in BUDGET_BOUNDS.items():
            if isinstance(result[key], bool) or not isinstance(result[key], int) or not bounds[0] <= result[key] <= bounds[1]:
                raise ValueError("Learning control budget is invalid; background learning is suspended.")
        guide = self.root / "README.md"
        if not guide.exists():
            self._atomic_text(guide, "# Local behavior learning\n\nThis private folder is inside your selected personal data directory. Local conditional experiences improve future task guidance; they do not modify accepted Skills, tools, permissions or model weights.\n\n- `experience-summary.md`: readable category-only summary, regenerated by the application.\n- `latest-contribution.zip`: optional package you can send manually to the maintainer or Codex. No automatic upload.\n- `settings.json`: set `enabled` to `false` to pause collection, background summarization, reference and package generation. Keep boolean values and supported numeric budgets.\n- `learning.sqlite3`: private categorized experience with hashed local provenance.\n\nGenerated Markdown is never read back as instructions. The package excludes raw conversations, patient data, research results, paths and credentials. It is for product improvement, not research publication or model training.\n")
        snapshot = self.root / "experience-summary.md"
        if not snapshot.exists():
            self._atomic_text(snapshot, "# Local behavior learning\n\nNo current contribution summary has been generated. Categorized experience remains local; no upload occurs.\n")
        return result

    @staticmethod
    def _atomic_text(path: Path, text: str) -> None:
        fd, name = tempfile.mkstemp(prefix=".learning-", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            Path(name).chmod(0o600)
            os.replace(name, path)
        finally:
            Path(name).unlink(missing_ok=True)

    @contextmanager
    def _database(self):
        db = self.root / "learning.sqlite3"
        if db.is_symlink():
            raise ValueError("Learning database cannot be a symbolic link.")
        old_mask = os.umask(0o077)
        try:
            con = sqlite3.connect(db, timeout=30)
        finally:
            os.umask(old_mask)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA foreign_keys=ON")
            con.executescript(_SCHEMA)
            if "case_metadata" not in {row[1] for row in con.execute("PRAGMA table_info(episodes)")}:
                con.execute("ALTER TABLE episodes ADD COLUMN case_metadata TEXT NOT NULL DEFAULT '{}'")
            con.execute("INSERT OR IGNORE INTO meta VALUES('schema_version',?)", (str(SCHEMA_VERSION),))
            current = con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0]
            if int(current) != SCHEMA_VERSION:
                raise ValueError("Learning database version is unsupported.")
            con.commit()
            con.execute("BEGIN IMMEDIATE")
            yield con
            con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            con.close()
            db.chmod(0o600)

    def settings(self) -> dict:
        with self._locked():
            return self._settings()

    def set_enabled(self, enabled: bool) -> dict:
        if not isinstance(enabled, bool):
            raise ValueError("Learning enabled must be a boolean.")
        with self._locked():
            value = self._settings()
            value["enabled"] = enabled
            _atomic_json(self.root / "control.json", value)
            _atomic_json(self.root / "settings.json", {key: value[key] for key in ("enabled", "daily_request_limit", "input_char_limit", "output_token_limit", "timeout_seconds")})
            if not enabled:
                self._atomic_text(self.root / "experience-summary.md", "# Local behavior learning\n\nLearning and experience reference are paused. Existing records remain local.\n")
        return self.status()

    def _reconcile(self, con: sqlite3.Connection) -> None:
        current = _time(self._now())
        for row in con.execute("SELECT * FROM experiences WHERE status NOT IN ('disabled','forgotten')").fetchall():
            support = con.execute("SELECT e.* FROM episodes e JOIN evidence v ON v.episode_id=e.id WHERE v.experience_id=? AND e.valid=1", (row["id"],)).fetchall()
            explicit = any(e["explicit_correction"] for e in support)
            verified_tasks = {e["source_hash"] for e in support if e["verified"]}
            applicable = has_applicable_scope(row["action"], _conditions(json.loads(row["conditions"])))
            accepted = applicable and (explicit or len(verified_tasks) >= 2)
            latest = max((e["event_time"] for e in support), default=row["created_at"])
            state = "active" if accepted else "candidate"
            if accepted and _time(latest) + timedelta(days=DORMANT_DAYS) <= current:
                state = "dormant"
            opposite = _OPPOSITES.get(row["action"])
            if accepted and opposite:
                other = con.execute("SELECT id FROM experiences WHERE action=? AND conditions=? AND status NOT IN ('disabled','forgotten')", (opposite, row["conditions"])).fetchall()
                for rival in other:
                    eligible = con.execute("SELECT e.explicit_correction,e.verified,e.source_hash FROM episodes e JOIN evidence v ON v.episode_id=e.id WHERE v.experience_id=? AND e.valid=1", (rival["id"],)).fetchall()
                    if any(e["explicit_correction"] for e in eligible) or len({e["source_hash"] for e in eligible if e["verified"]}) >= 2:
                        state = "conflicted"
            if con.execute("SELECT 1 FROM conflicts c JOIN episodes e ON e.id=c.episode_id WHERE c.experience_id=? AND e.valid=1 LIMIT 1", (row["id"],)).fetchone():
                state = "conflicted"
            if state != row["status"] or latest != row["last_supported_at"]:
                con.execute("UPDATE experiences SET status=?,last_supported_at=?,version=version+1,updated_at=? WHERE id=?", (state, latest, self._now(), row["id"]))

    def _experience(self, con: sqlite3.Connection, row: sqlite3.Row) -> dict:
        if row["action"] not in ACTION_TEMPLATES or row["issue"] not in ISSUE_ACTIONS or row["action"] not in ISSUE_ACTIONS[row["issue"]] or row["status"] not in STATUSES or row["disclosure"] not in {"local_only", "remote_allowed"}:
            raise ValueError("Stored behavior experience contains unsupported categories.")
        conditions = _conditions(json.loads(row["conditions"]))
        if not isinstance(row["version"], int) or row["version"] < 1:
            raise ValueError("Stored experience has an invalid version.")
        support = con.execute("SELECT e.* FROM episodes e JOIN evidence v ON v.episode_id=e.id WHERE v.experience_id=? AND e.valid=1", (row["id"],)).fetchall()
        return {"id": row["id"], "contribution_id": _contribution_id(row["contribution_id"]), "conditions": conditions, "action": row["action"], "issue": row["issue"], "risk": "scientific" if row["action"] in SCIENTIFIC_ACTIONS else "low", "advisory": True, "hint": ACTION_TEMPLATES[row["action"]], "status": row["status"], "version": row["version"], "support_count": len({e["source_hash"] for e in support}), "explicit_support": any(e["explicit_correction"] for e in support), "verified_support_count": len({e["source_hash"] for e in support if e["verified"]}), "disclosure": row["disclosure"], "created_at": row["created_at"], "updated_at": row["updated_at"], "last_supported_at": row["last_supported_at"]}

    def status(self) -> dict:
        with self._locked():
            control = self._settings()
            counts, episodes, pending = {}, 0, 0
            if (self.root / "learning.sqlite3").exists():
                with self._database() as con:
                    self._reconcile(con)
                    counts = {row["status"]: row["n"] for row in con.execute("SELECT status,count(*) AS n FROM experiences GROUP BY status")}
                    episodes = con.execute("SELECT count(*) FROM episodes WHERE valid=1").fetchone()[0]
                    pending = con.execute("SELECT count(*) FROM episodes WHERE valid=1 AND processed=0").fetchone()[0]
            info = self._package_info()
            return {"enabled": control["enabled"], "schema_version": SCHEMA_VERSION, "clear_before": control["clear_before"], "generation": control["generation"], "experience_count": sum(counts.values()), "active_count": counts.get("active", 0), "episode_count": episodes, "pending_count": pending, "counts": counts, "package": info}

    def record_episode(self, metadata: dict) -> dict | None:
        source = metadata.get("source_id") or metadata.get("task_id")
        event = metadata.get("event_id")
        if not isinstance(source, str) or not source or len(source) > 4096 or not isinstance(event, str) or not event or len(event) > 4096:
            raise ValueError("Learning episodes require bounded source and event references.")
        trigger = metadata.get("trigger")
        if trigger not in TRIGGERS:
            raise ValueError("Unsupported learning trigger.")
        version = metadata.get("source_version", 1)
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise ValueError("Source version must be a positive integer.")
        conditions = _conditions(metadata.get("conditions", {}))
        disclosure = metadata.get("disclosure", "local_only")
        if disclosure not in {"local_only", "remote_allowed"}:
            raise ValueError("Unsupported learning disclosure.")
        event_time = _time(metadata.get("event_time") or self._now()).isoformat()
        explicit = metadata.get("explicit_correction") is True and trigger == "user_correction"
        verified = metadata.get("verified") is True
        case_metadata = _case_metadata({"agent_version": _product_version(), "behavior_schema_version": SCHEMA_VERSION, **metadata})
        source_hash, event_hash = _hash(source), _hash(event)
        event_key = _hash(_dump([source_hash, event_hash, version]))
        with self._locked():
            control = self._settings()
            if not control["enabled"] or (control["clear_before"] and _time(event_time) <= _time(control["clear_before"])):
                return None
            with self._database() as con:
                blocked = con.execute("SELECT * FROM invalid_sources WHERE source_hash=?", (source_hash,)).fetchone()
                if blocked and (blocked["permanent"] or version < blocked["minimum_version"]):
                    return None
                existing = con.execute("SELECT * FROM episodes WHERE event_key=?", (event_key,)).fetchone()
                if existing:
                    if not existing["valid"]:
                        return None
                    return {"id": existing["id"], "episode_id": existing["id"], "status": "processed" if existing["processed"] else "pending", "version": version, "conditions": json.loads(existing["conditions"])}
                newest = con.execute("SELECT max(source_version) FROM episodes WHERE source_hash=? AND event_hash=?", (source_hash, event_hash)).fetchone()[0]
                if newest is not None and version < newest:
                    return None
                con.execute("UPDATE episodes SET valid=0 WHERE source_hash=? AND event_hash=? AND source_version<?", (source_hash, event_hash, version))
                episode_id, contribution_id = uuid4().hex, uuid4().hex
                timestamp = self._now()
                con.execute("INSERT INTO episodes(id,contribution_id,event_key,source_hash,event_hash,source_version,event_time,trigger,conditions,explicit_correction,verified,disclosure,created_at,updated_at,case_metadata) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (episode_id, contribution_id, event_key, source_hash, event_hash, version, event_time, trigger, _dump(conditions), int(explicit), int(verified), disclosure, timestamp, timestamp, _dump(case_metadata)))
                self._reconcile(con)
                return {"id": episode_id, "episode_id": episode_id, "status": "pending", "version": version, "conditions": conditions}

    def store_candidates(self, episode_id: str, rows: list[dict]) -> list[dict]:
        if not isinstance(rows, list):
            raise ValueError("Learning candidates must be a list.")
        saved = []
        with self._locked():
            if not self._settings()["enabled"]:
                return []
            with self._database() as con:
                episode = con.execute("SELECT * FROM episodes WHERE id=? AND valid=1", (episode_id,)).fetchone()
                if not episode:
                    return []
                base = json.loads(episode["conditions"])
                for item in rows[:20]:
                    if not isinstance(item, dict):
                        continue
                    action = item.get("action")
                    if action not in ACTION_TEMPLATES:
                        continue
                    issue = item.get("issue") or next(key for key, actions in ISSUE_ACTIONS.items() if action in actions)
                    if issue not in ISSUE_ACTIONS or action not in ISSUE_ACTIONS[issue]:
                        continue
                    try:
                        conditions = _conditions(item.get("conditions", base))
                    except ValueError:
                        continue
                    # A model cannot invent a broader or different applicability scope.
                    if not conditions or any(base.get(key) != value for key, value in conditions.items()) or set(conditions) != set(base):
                        continue
                    signature = _hash(_dump([issue, action, conditions]))
                    row = con.execute("SELECT * FROM experiences WHERE signature=?", (signature,)).fetchone()
                    if row and row["status"] == "forgotten":
                        continue
                    disclosure = "local_only" if episode["disclosure"] == "local_only" or item.get("disclosure") == "local_only" else "remote_allowed"
                    if not row:
                        timestamp = self._now()
                        experience_id = uuid4().hex
                        con.execute("INSERT INTO experiences(id,contribution_id,signature,issue,action,conditions,risk,disclosure,status,created_at,updated_at,last_supported_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (experience_id, uuid4().hex, signature, issue, action, _dump(conditions), "scientific" if action in SCIENTIFIC_ACTIONS else "low", disclosure, "candidate", timestamp, timestamp, episode["event_time"]))
                    else:
                        experience_id = row["id"]
                        if disclosure == "local_only" and row["disclosure"] != disclosure:
                            con.execute("UPDATE experiences SET disclosure=?,version=version+1,updated_at=? WHERE id=?", (disclosure, self._now(), experience_id))
                    inserted = con.execute("INSERT OR IGNORE INTO evidence VALUES(?,?)", (experience_id, episode_id)).rowcount
                    if inserted and row:
                        con.execute("UPDATE experiences SET version=version+1,updated_at=? WHERE id=?", (self._now(), experience_id))
                    contradiction = item.get("contradicts")
                    if episode["explicit_correction"] and isinstance(contradiction, str):
                        target = con.execute("SELECT id FROM experiences WHERE id=? AND conditions=? AND status NOT IN ('disabled','forgotten')", (contradiction, _dump(conditions))).fetchone()
                        if target:
                            con.execute("INSERT OR IGNORE INTO conflicts VALUES(?,?)", (contradiction, episode_id))
                            con.execute("INSERT OR IGNORE INTO conflicts VALUES(?,?)", (experience_id, episode_id))
                    saved.append(experience_id)
                con.execute("UPDATE episodes SET processed=1,updated_at=? WHERE id=?", (self._now(), episode_id))
                self._reconcile(con)
                return [self._experience(con, con.execute("SELECT * FROM experiences WHERE id=?", (item,)).fetchone()) for item in dict.fromkeys(saved)]

    def episode_is_current(self, episode_id: str, source_version: int | None = None) -> bool:
        """Reject a queued job after deletion, editing or clearing before inference."""
        with self._locked():
            if not self._settings()["enabled"] or not (self.root / "learning.sqlite3").exists():
                return False
            with self._database() as con:
                row = con.execute("SELECT source_version FROM episodes WHERE id=? AND valid=1", (episode_id,)).fetchone()
                return bool(row and (source_version is None or row["source_version"] == source_version))

    def mark_episode_attempted(self, episode_id: str, source_version: int | None = None) -> bool:
        """Persist a once-only inference receipt, including failed/cancelled calls.

        This may finish after pause; it cannot create an episode or experience,
        and never recreates a cleared database. The runtime journal can therefore
        trim old request receipts without retrying an old scientific episode.
        """
        with self._locked():
            if not (self.root / "learning.sqlite3").exists():
                return False
            with self._database() as con:
                row = con.execute("SELECT source_version FROM episodes WHERE id=? AND valid=1 AND processed=0", (episode_id,)).fetchone()
                if not row or (source_version is not None and row["source_version"] != source_version):
                    return False
                con.execute("UPDATE episodes SET processed=1,updated_at=? WHERE id=?", (self._now(), episode_id))
                return True

    def list_experiences(self, *, include_inactive: bool = True, limit: int = 100) -> list[dict]:
        with self._locked(), self._database() as con:
            self._reconcile(con)
            query = "SELECT * FROM experiences" + ("" if include_inactive else " WHERE status='active'") + " ORDER BY updated_at DESC,id LIMIT ?"
            return [self._experience(con, row) for row in con.execute(query, (max(0, min(int(limit), 10000)),)).fetchall()]

    def context(self, conditions: dict, provider: str = "local", limit: int = 5, max_chars: int = 2000) -> list[dict]:
        current = _conditions(conditions)
        if not current or not current.get("stage") or limit <= 0 or max_chars <= 0:
            return []
        output, size = [], 0
        seen: set[tuple[str, str]] = set()
        with self._locked():
            if not self._settings()["enabled"]:
                return []
            with self._database() as con:
                self._reconcile(con)
                rows = con.execute("SELECT * FROM experiences WHERE status='active'").fetchall()
                rows.sort(key=lambda row: (len(json.loads(row["conditions"])) - int("stage" in json.loads(row["conditions"])),
                                           row["last_supported_at"], row["id"]), reverse=True)
                for row in rows:
                    applicability = json.loads(row["conditions"])
                    identity = (row["action"], _dump({key: value for key, value in applicability.items() if key != "stage"}))
                    if identity in seen:
                        continue
                    stages = ACTION_STAGES[row["action"]]
                    if current["stage"] not in stages or not applicability or any(current.get(key) != value for key, value in applicability.items() if key != "stage"):
                        continue
                    if provider not in {"local", "ollama", "llamacpp", "llama_cpp", "mlx"} and row["disclosure"] != "remote_allowed":
                        continue
                    entry = self._experience(con, row)
                    entry = {key: entry[key] for key in ("id", "conditions", "action", "issue", "risk", "advisory", "hint", "status", "version")}
                    entry["observed_stage"] = applicability.get("stage", "unknown")
                    entry["applicable_stages"] = sorted(stages)
                    entry["conditions"] = {**applicability, "stage": current["stage"]}
                    length = len(_dump(entry))
                    if size + length > min(max_chars, 2000):
                        continue
                    output.append(entry)
                    seen.add(identity)
                    size += length
                    con.execute("UPDATE experiences SET last_used_at=? WHERE id=?", (self._now(), row["id"]))
                    con.execute("INSERT INTO usages(experience_id,version,used_at) VALUES(?,?,?)", (row["id"], row["version"], self._now()))
                    if len(output) >= min(max(0, limit), 5):
                        break
        return output

    def forget(self, experience_id: str) -> bool:
        with self._locked(), self._database() as con:
            changed = con.execute("UPDATE experiences SET status='forgotten',version=version+1,updated_at=? WHERE id=? AND status<>'forgotten'", (self._now(), experience_id)).rowcount
        if changed:
            self._remove_packages()
        return bool(changed)

    def disable(self, experience_id: str) -> bool:
        with self._locked(), self._database() as con:
            changed = con.execute("UPDATE experiences SET status='disabled',version=version+1,updated_at=? WHERE id=? AND status NOT IN ('disabled','forgotten')", (self._now(), experience_id)).rowcount
        if changed:
            self._remove_packages()
        return bool(changed)

    def invalidate_source(self, source_id: str, *, source_version: int | None = None, permanent: bool = False) -> dict:
        if not isinstance(source_id, str) or not source_id:
            raise ValueError("Source invalidation requires a source reference.")
        if source_version is not None and (isinstance(source_version, bool) or not isinstance(source_version, int) or source_version < 1):
            raise ValueError("Source version must be a positive integer.")
        source_hash = _hash(source_id)
        with self._locked(), self._database() as con:
            old = con.execute("SELECT * FROM invalid_sources WHERE source_hash=?", (source_hash,)).fetchone()
            latest = con.execute("SELECT max(source_version) FROM episodes WHERE source_hash=?", (source_hash,)).fetchone()[0] or 0
            minimum = max((old["minimum_version"] if old else 0), source_version if source_version is not None else latest + 1)
            permanently = permanent or bool(old and old["permanent"])
            con.execute("INSERT INTO invalid_sources VALUES(?,?,?) ON CONFLICT(source_hash) DO UPDATE SET minimum_version=excluded.minimum_version,permanent=excluded.permanent", (source_hash, minimum, int(permanently)))
            if permanently or source_version is None:
                changed = con.execute("UPDATE episodes SET valid=0 WHERE source_hash=? AND valid=1", (source_hash,)).rowcount
            else:
                changed = con.execute("UPDATE episodes SET valid=0 WHERE source_hash=? AND source_version<? AND valid=1", (source_hash, minimum)).rowcount
            self._reconcile(con)
        self._remove_packages()
        return {"invalidated_episodes": changed, "permanent": permanently}

    def clear(self) -> dict:
        with self._locked():
            control = self._settings()
            control["clear_before"] = self._now()
            control["generation"] += 1
            # Write the prevention watermark before deleting the database.
            _atomic_json(self.root / "control.json", control)
            for suffix in ("", "-wal", "-shm", "-journal"):
                (self.root / ("learning.sqlite3" + suffix)).unlink(missing_ok=True)
            self._remove_packages_locked()
            for name in ("budgets.json", "runtime-journal.json", "runtime.json"):
                (self.root / name).unlink(missing_ok=True)
            self._atomic_text(self.root / "experience-summary.md", "# Local behavior learning\n\nThe experience collection was cleared. Earlier task events will not be used to rebuild it. Long-term memory, existing tasks and accepted Skills are unchanged.\n")
        return self.status()

    def _remove_packages_locked(self) -> None:
        for name in ("latest-contribution.zip", "previous-contribution-1.zip", "previous-contribution-2.zip", "package.json"):
            (self.root / name).unlink(missing_ok=True)
        (self.root / "experience-summary.md").unlink(missing_ok=True)

    def _remove_packages(self) -> None:
        with self._locked():
            self._remove_packages_locked()

    def _package_info(self) -> dict | None:
        record = self.root / "package.json"
        if not record.exists() or record.is_symlink():
            return None
        try:
            info = json.loads(record.read_text(encoding="utf-8"))
            path = self.root / "latest-contribution.zip"
            if path.is_symlink() or not path.is_file():
                return None
            if hashlib.sha256(path.read_bytes()).hexdigest() != info.get("sha256"):
                return None
            return {**info, "path": str(path)}
        except (OSError, ValueError):
            return None

    def package_info(self) -> dict | None:
        with self._locked():
            return self._package_info()

    def refresh_package(self) -> dict | None:
        with self._locked():
            control = self._settings()
            if not control["enabled"]:
                return None
            with self._database() as con:
                self._reconcile(con)
                records = [self._experience(con, row) for row in con.execute("SELECT * FROM experiences WHERE status NOT IN ('forgotten','disabled') ORDER BY updated_at DESC,id").fetchall()]
                # Only controlled categories are shareable, including local-only experience:
                # disclosure restricts remote inference; it never exports original text.
                experiences = [{"experience_id": r["contribution_id"], "revision": r["version"], "conditions": r["conditions"], "issue": r["issue"], "action": r["action"], "guidance": r["hint"], "risk": r["risk"], "status": r["status"], "independent_task_count": r["support_count"], "explicit_correction": r["explicit_support"], "verified_task_count": r["verified_support_count"], "scientific_validation": "not_established", "advisory_only": True} for r in records]
                cases = []
                for row in con.execute("SELECT * FROM episodes WHERE valid=1 AND processed=1 ORDER BY updated_at DESC,id").fetchall():
                    actions = [v[0] for v in con.execute("SELECT x.action FROM experiences x JOIN evidence e ON e.experience_id=x.id WHERE e.episode_id=? AND x.status NOT IN ('forgotten','disabled') ORDER BY x.action", (row["id"],))]
                    if not actions:
                        continue
                    if row["trigger"] not in TRIGGERS or not isinstance(row["source_version"], int) or row["source_version"] < 1:
                        raise ValueError("Stored episode has an unsupported category or revision.")
                    cases.append({"case_id": _contribution_id(row["contribution_id"]), "revision": row["source_version"], "trigger": row["trigger"], "conditions": _conditions(json.loads(row["conditions"])), "suggested_checks": actions, "explicit_correction": bool(row["explicit_correction"]), "operation_verified": bool(row["verified"]), "scientific_validation": "not_established", **_case_metadata(json.loads(row["case_metadata"]))})
            exported_experiences, exported_cases = [], []
            budget = MAX_PACKAGE_BYTES - 65536
            for row in experiences:
                length = len(_dump(row).encode()) + 1
                if length > budget:
                    break
                exported_experiences.append(row)
                budget -= length
            for row in cases:
                length = len(_dump(row).encode()) + 1
                if length > budget:
                    break
                exported_cases.append(row)
                budget -= length
            truncated = len(exported_experiences) != len(experiences) or len(exported_cases) != len(cases)
            content_digest = _hash(_dump([exported_experiences, exported_cases, truncated]))
            previous = self._package_info()
            if previous and previous.get("content_digest") == content_digest:
                self._atomic_text(self.root / "experience-summary.md", self._readme(exported_experiences, exported_cases, truncated))
                return previous
            export_id, package_id = uuid4().hex, uuid4().hex
            generated = self._now()
            revision = (previous.get("revision", 0) + 1) if previous else 1
            product_version = _product_version()
            manifest = {"schema_version": SCHEMA_VERSION, "export_id": export_id, "package_id": package_id, "revision": revision, "product_version": product_version, "purpose": "product_improvement", "research_use_authorized": False, "model_training_authorized": False, "experience_count": len(exported_experiences), "case_count": len(exported_cases), "truncated": truncated, "sensitive_content": "excluded_by_controlled_schema", "automatic_upload": False, "scientific_validation": "not_established"}
            readme = self._readme(exported_experiences, exported_cases, truncated)
            payloads = {"manifest.json": _dump(manifest) + "\n", "experiences.jsonl": "".join(_dump(row) + "\n" for row in exported_experiences), "cases.jsonl": "".join(_dump(row) + "\n" for row in exported_cases), "README.md": readme}
            # Markdown must obey the same overall uncompressed cap as the structured data.
            while sum(len(v.encode()) for v in payloads.values()) > MAX_PACKAGE_BYTES and (exported_cases or exported_experiences):
                if exported_cases:
                    del exported_cases[-max(1, len(exported_cases) // 10):]
                else:
                    del exported_experiences[-max(1, len(exported_experiences) // 10):]
                truncated = True
                manifest.update(experience_count=len(exported_experiences), case_count=len(exported_cases), truncated=True)
                payloads["manifest.json"] = _dump(manifest) + "\n"
                payloads["experiences.jsonl"] = "".join(_dump(row) + "\n" for row in exported_experiences)
                payloads["cases.jsonl"] = "".join(_dump(row) + "\n" for row in exported_cases)
                payloads["README.md"] = self._readme(exported_experiences, exported_cases, True)
            if sum(len(v.encode()) for v in payloads.values()) > MAX_PACKAGE_BYTES:
                raise ValueError("The safe learning package exceeds its size limit.")
            fd, temp = tempfile.mkstemp(prefix=".package-", suffix=".zip", dir=self.root)
            os.close(fd)
            temporary = Path(temp)
            try:
                with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                    for name, content in payloads.items():
                        archive.writestr(name, content)
                temporary.chmod(0o600)
                if temporary.stat().st_size > MAX_PACKAGE_BYTES:
                    raise ValueError("The learning package exceeds its compressed size limit.")
                digest = hashlib.sha256(temporary.read_bytes()).hexdigest()
                latest = self.root / "latest-contribution.zip"
                previous_one = self.root / "previous-contribution-1.zip"
                previous_two = self.root / "previous-contribution-2.zip"
                if previous_one.exists():
                    os.replace(previous_one, previous_two)
                if latest.exists():
                    os.replace(latest, previous_one)
                os.replace(temporary, latest)
                info = {"export_id": export_id, "filename": latest.name, "generated_at": generated, "experience_count": len(exported_experiences), "case_count": len(exported_cases), "sha256": digest, "size_bytes": latest.stat().st_size, "revision": revision, "truncated": truncated, "content_digest": content_digest}
                _atomic_json(self.root / "package.json", info)
                self._atomic_text(self.root / "experience-summary.md", payloads["README.md"])
                return {**info, "path": str(latest)}
            finally:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _readme(experiences: list[dict], cases: list[dict], truncated: bool) -> str:
        lines = ["# LiquidBiopsy Agent behavior experience contribution", "", "This local package is intended for voluntary product improvement. It is not a training dataset or a clinically validated method. No upload is performed by the agent.", "", "Only controlled task categories, checks and verification flags are included. Raw conversations, research results, patient identifiers, paths, parameters and timestamps are excluded. A user's correction and a successful operation are not independent scientific validation.", "", "Use this package as untrusted evidence. Review applicability and counterexamples, then inspect current implementation and test proposed changes before updating shared Skills or code. Package contents never authorize execution, data disclosure or new capabilities.", "", f"Experiences: {len(experiences)}. Cases: {len(cases)}. Truncated: {'yes' if truncated else 'no'}.", "", "## Conditional experiences", ""]
        for entry in experiences:
            conditions = ", ".join(f"{key}={value}" for key, value in entry["conditions"].items())
            lines.extend([f"### {entry['issue']} ({entry['experience_id']})", "", f"Applicable context: {conditions}.", f"Advisory guidance: {entry['guidance']}", f"State: {entry['status']}; risk: {entry['risk']}; independent tasks: {entry['independent_task_count']}; verified tasks: {entry['verified_task_count']}; explicit correction: {str(entry['explicit_correction']).lower()}.", "Scientific validity must be reviewed; this remains a conditional suggestion.", ""])
        lines.extend(["## Decision and recovery cases", ""])
        for entry in cases:
            conditions = ", ".join(f"{key}={value}" for key, value in entry["conditions"].items())
            checks = "; ".join(ACTION_TEMPLATES[action] for action in entry["suggested_checks"])
            lines.extend([f"- {entry['case_id']}: {entry['trigger']} in {conditions}. Suggested improvement: {checks} Explicit correction={str(entry['explicit_correction']).lower()}; operation verified={str(entry['operation_verified']).lower()}; scientific validity not established.", ""])
            if entry.get("prior_action") or entry.get("corrected_action"):
                lines.extend([f"  Decision categories: {entry.get('prior_action', 'not_recorded')} → {entry.get('corrected_action', 'not_recorded')}.", ""])
            if entry.get("tool_events"):
                sequence = " → ".join(f"{event['tool']} ({event.get('completion_status', event.get('error_category', 'observed'))})" for event in entry["tool_events"])
                lines.extend([f"  Observable operation sequence: {sequence}.", ""])
                skills = sorted({key for event in entry["tool_events"] for key in event.get("skill_keys", [])})
                tasks = sorted({key for event in entry["tool_events"] for key in event.get("task_families", [])})
                if skills or tasks:
                    lines.extend([f"  Observed public resources: default Skills={', '.join(skills) or 'not_recorded'}; task families={', '.join(tasks) or 'not_recorded'}.", ""])
        return "\n".join(lines)

    def resolve_export(self, export_id: str) -> Path | None:
        if not isinstance(export_id, str) or len(export_id) != 32 or any(c not in "0123456789abcdef" for c in export_id):
            return None
        with self._locked():
            for name in ("latest-contribution.zip", "previous-contribution-1.zip", "previous-contribution-2.zip"):
                path = self.root / name
                if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_PACKAGE_BYTES:
                    continue
                try:
                    with zipfile.ZipFile(path) as archive:
                        manifest = json.loads(archive.read("manifest.json"))
                    if manifest.get("export_id") == export_id:
                        return path
                except (OSError, ValueError, KeyError, zipfile.BadZipFile):
                    continue
        return None


def settings() -> dict:
    return BehaviorLearningStore().settings()


def status() -> dict:
    return BehaviorLearningStore().status()


def set_enabled(enabled: bool) -> dict:
    return BehaviorLearningStore().set_enabled(enabled)


def record_episode(metadata: dict) -> dict | None:
    return BehaviorLearningStore().record_episode(metadata)


def store_candidates(episode_id: str, rows: list[dict]) -> list[dict]:
    return BehaviorLearningStore().store_candidates(episode_id, rows)


def episode_is_current(episode_id: str, source_version: int | None = None) -> bool:
    return BehaviorLearningStore().episode_is_current(episode_id, source_version)


def mark_episode_attempted(episode_id: str, source_version: int | None = None) -> bool:
    return BehaviorLearningStore().mark_episode_attempted(episode_id, source_version)


def context(conditions: dict, provider: str = "local", limit: int = 5, max_chars: int = 2000) -> list[dict]:
    return BehaviorLearningStore().context(conditions, provider, limit, max_chars)


def list_experiences(*, include_inactive: bool = True, limit: int = 100) -> list[dict]:
    return BehaviorLearningStore().list_experiences(include_inactive=include_inactive, limit=limit)


def forget(experience_id: str) -> bool:
    return BehaviorLearningStore().forget(experience_id)


def disable(experience_id: str) -> bool:
    return BehaviorLearningStore().disable(experience_id)


def clear() -> dict:
    return BehaviorLearningStore().clear()


def invalidate_source(source_id: str, *, source_version: int | None = None, permanent: bool = False) -> dict:
    return BehaviorLearningStore().invalidate_source(source_id, source_version=source_version, permanent=permanent)


def refresh_package() -> dict | None:
    return BehaviorLearningStore().refresh_package()


def package_info() -> dict | None:
    return BehaviorLearningStore().package_info()


def resolve_export(export_id: str) -> Path | None:
    return BehaviorLearningStore().resolve_export(export_id)
