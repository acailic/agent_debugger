"""First-run database directory creation (v0.8.0 quick-start regression)."""

from __future__ import annotations

from pathlib import Path

from storage.engine import create_db_engine, ensure_sqlite_directory, prepare_database


def test_ensure_sqlite_directory_creates_nested_parents(tmp_path: Path) -> None:
    url = f"sqlite+aiosqlite:///{tmp_path}/deep/nested/agent_debugger.db"
    ensure_sqlite_directory(url)
    assert (tmp_path / "deep" / "nested").is_dir()


def test_ensure_sqlite_directory_ignores_memory_and_postgres() -> None:
    ensure_sqlite_directory("sqlite+aiosqlite:///:memory:")
    ensure_sqlite_directory("postgresql+asyncpg://user@host/db")


async def test_prepare_database_starts_on_a_fresh_directory(tmp_path: Path, monkeypatch) -> None:
    # migrations/env.py deliberately prefers AGENT_DEBUGGER_DB_URL (CLI use);
    # drop it so the explicit url parameter is the one under test.
    monkeypatch.delenv("AGENT_DEBUGGER_DB_URL", raising=False)
    fresh = tmp_path / "brand-new"
    url = f"sqlite+aiosqlite:///{fresh}/agent_debugger.db"
    engine = create_db_engine(url)
    try:
        await prepare_database(engine, url=url)
    finally:
        await engine.dispose()
    assert (fresh / "agent_debugger.db").is_file()
