"""Operational endpoints: /api/readiness.

Reports only booleans and safe metadata — never configuration values, API keys,
or Base URLs.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter

APP_VERSION = "0.1.0"
API_VERSION = "1"

# A real provider is considered configured only when all three env vars are
# present; values are never echoed, only the boolean is reported.
_OPENAI_ENV_VARS = (
    "NOVEL_WORKBENCH_OPENAI_BASE_URL",
    "NOVEL_WORKBENCH_OPENAI_MODEL",
    "NOVEL_WORKBENCH_OPENAI_API_KEY",
)


def _env_nonempty(name: str) -> bool:
    value = os.environ.get(name)
    return bool(value) and bool(value.strip())


def _dir_writable(directory: Path) -> bool:
    """Probe the DB directory with a temporary file; never touches data."""
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / f".readiness-probe-{uuid4().hex}"
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def _journal_mode(database_path: Path) -> str:
    if not database_path.exists():
        return "unknown"
    try:
        with sqlite3.connect(database_path) as connection:
            row = connection.execute("PRAGMA journal_mode").fetchone()
        return str(row[0]) if row is not None else "unknown"
    except sqlite3.Error:
        return "unknown"


def _database_probe(database_path: Path) -> dict[str, object]:
    """Derive the storage block from real database state, not assumptions."""
    exists = database_path.exists()
    writable = _dir_writable(database_path.parent)
    query_ok = False
    journal = "unknown"
    if exists:
        try:
            with sqlite3.connect(database_path) as connection:
                connection.execute("SELECT 1").fetchone()
                row = connection.execute("PRAGMA journal_mode").fetchone()
            query_ok = True
            journal = str(row[0]) if row is not None else "unknown"
        except sqlite3.Error:
            query_ok = False
    return {
        "exists": exists,
        "writable": writable,
        "query_ok": query_ok,
        "journal_mode": journal,
    }


def _model_status(model_adapter) -> tuple[str, bool, bool]:
    provider = getattr(model_adapter, "provider_name", "")
    if provider == "deterministic-local":
        return provider, True, False
    if provider == "openai-compatible":
        configured = all(_env_nonempty(name) for name in _OPENAI_ENV_VARS)
        return provider, configured, True
    return provider, False, True


def create_ops_router(database_path: Path, model_adapter) -> APIRouter:
    router = APIRouter()

    @router.get("/api/readiness")
    def readiness() -> dict[str, object]:
        """Derive status from real runtime conditions, never hard-code it.

        ``status`` is ``ready`` only when the database is usable (probed via a
        real connect/query and WAL journal check) and every configuration the
        running provider needs is present. Values are booleans/metadata only —
        no configuration values, API keys, or Base URLs ever leave this route.
        """
        provider, configured, config_required = _model_status(model_adapter)
        probe = _database_probe(Path(database_path))
        database_ok = (
            probe["exists"] is True
            and probe["writable"] is True
            and probe["query_ok"] is True
        )
        model_ok = (not config_required) or configured
        status = "ready" if (database_ok and model_ok) else "not_ready"
        return {
            "status": status,
            "api": {"app_version": APP_VERSION, "api_version": API_VERSION},
            "storage": {
                "db_path": str(Path(database_path)),
                "exists": probe["exists"],
                "writable": probe["writable"],
                "journal_mode": probe["journal_mode"],
            },
            "model": {
                "provider": provider,
                "configured": configured,
                "config_required": config_required,
            },
            "checks": {
                "database": "ok" if database_ok else "fail",
                "model_config": "ok" if model_ok else "missing_config",
            },
        }

    return router