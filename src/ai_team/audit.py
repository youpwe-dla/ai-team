"""Audit log: one record for every request the team handles (decision record 0002).

Written as JSON Lines first: append-only, one line per request, safe if the process
dies halfway. `ai-team audit` loads the lines into SQLite so they can be queried.

What a record holds: when, which agent, how it was routed, which model ran, whether
the call left my network, how long it took, how many model calls and tokens it cost.
What it never holds by default: the request text. Only a hash and the length are
kept, so the log itself can't leak client data. Set AUDIT_STORE_TEXT=true to keep the
text while debugging.
"""

import hashlib
import json
import sqlite3
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field

from ai_team.settings import Settings, get_settings

LOCAL_SYSTEMS = {"ollama"}  # model providers that run on my own hardware


class AuditRecord(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    ts: str = Field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))
    command: str  # ask | route
    via: str  # shortcut | router
    outcome: str  # ok | asked | routing_failed | error
    agent: str | None = None
    business: str | None = None
    sensitivity: str | None = None
    confidence: float | None = None
    model: str | None = None  # e.g. ollama:qwen3:8b; None when no model ran
    left_network: bool = False  # True if a cloud model was called
    duration_ms: int = 0
    model_requests: int = 0  # >1 means retries (latency runbook, hypothesis H5)
    input_tokens: int = 0
    output_tokens: int = 0
    request_sha256: str
    request_chars: int
    request_text: str | None = None
    error: str | None = None


def is_local(model_name: str | None) -> bool:
    """'ollama:qwen3:8b' -> True. No model at all (a shortcut) also stays local."""
    return model_name is None or model_name.split(":", 1)[0] in LOCAL_SYSTEMS


def new_record(request: str, settings: Settings | None = None, **fields) -> AuditRecord:
    settings = settings or get_settings()
    return AuditRecord(
        request_sha256=hashlib.sha256(request.encode()).hexdigest(),
        request_chars=len(request),
        request_text=request if settings.audit_store_text else None,
        left_network=not is_local(fields.get("model")),
        **fields,
    )


def log_path(settings: Settings | None = None) -> Path:
    settings = settings or get_settings()
    return Path(settings.audit_dir) / f"{datetime.now(UTC):%Y-%m}.jsonl"


def write(record: AuditRecord, settings: Settings | None = None) -> Path:
    """Append one line. Never raises: a broken log must not break the request."""
    path = log_path(settings)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(record.model_dump_json() + "\n")
    except OSError as e:
        print(f"!  audit log not written: {e}")
    return path


class Timer:
    def __enter__(self):
        self.start = time.perf_counter()
        return self

    def __exit__(self, *exc):
        self.ms = int((time.perf_counter() - self.start) * 1000)


# ---- SQLite: load the JSON Lines and query them ----------------------------------

COLUMNS = list(AuditRecord.model_fields)


def load_sqlite(settings: Settings | None = None) -> sqlite3.Connection:
    """Rebuild data/audit/audit.db from every .jsonl file. The .jsonl files stay the
    source of truth; the database is a disposable index, safe to delete."""
    settings = settings or get_settings()
    folder = Path(settings.audit_dir)
    folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(folder / "audit.db")
    db.execute("DROP TABLE IF EXISTS audit")
    db.execute(f"CREATE TABLE audit ({', '.join(COLUMNS)}, PRIMARY KEY (id))")
    for path in sorted(folder.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = AuditRecord.model_validate_json(line).model_dump()
            db.execute(
                f"INSERT OR IGNORE INTO audit VALUES ({', '.join('?' * len(COLUMNS))})",
                [row[c] for c in COLUMNS],
            )
    db.commit()
    return db


# The privacy rule, checked against what actually happened, not what the code intended.
PRIVACY_VIOLATIONS = (
    "SELECT ts, agent, model FROM audit "
    "WHERE left_network = 1 AND (sensitivity = 'client' OR business = 'budget')"
)


def summary(db: sqlite3.Connection) -> dict:
    def one(sql: str):
        row = db.execute(sql).fetchone()
        return row[0] if row else None

    return {
        "requests": one("SELECT COUNT(*) FROM audit"),
        "by_outcome": dict(db.execute("SELECT outcome, COUNT(*) FROM audit GROUP BY 1")),
        "by_agent": dict(
            db.execute("SELECT agent, COUNT(*) FROM audit GROUP BY 1 ORDER BY 2 DESC")
        ),
        "cloud_calls": one("SELECT COUNT(*) FROM audit WHERE left_network = 1"),
        "median_ms_routed": one(
            "SELECT duration_ms FROM audit WHERE via = 'router' ORDER BY duration_ms "
            "LIMIT 1 OFFSET (SELECT COUNT(*) FROM audit WHERE via = 'router') / 2"
        ),
        "retried": one("SELECT COUNT(*) FROM audit WHERE model_requests > 1"),
        "privacy_violations": db.execute(PRIVACY_VIOLATIONS).fetchall(),
    }


def dump(rows) -> str:
    return json.dumps(rows, indent=2, default=str)
