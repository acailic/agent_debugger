"""Tests for the ``peaky-peek doctor`` preflight command."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

import api.ui_routes
from api.cli import run_doctor

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def ui_ready(tmp_path, monkeypatch):
    """Point the UI check at a built dist so tests don't depend on frontend/dist.

    CI's test job does not build the frontend; the checkout may or may not
    have a local dist. Every non-UI test opts into this fixture.
    """
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html></html>", encoding="utf-8")
    monkeypatch.setattr(api.ui_routes, "DIST_PATH", dist)
    return dist


def test_doctor_passes_in_checkout(monkeypatch, capsys, ui_ready) -> None:
    monkeypatch.chdir(REPO_ROOT)
    monkeypatch.delenv("AGENT_DEBUGGER_DB_URL", raising=False)
    monkeypatch.delenv("EVIDENCE_PACKAGE_DIR", raising=False)
    monkeypatch.delenv("AGENT_DEBUGGER_MODE", raising=False)

    assert run_doctor(["--port", "0"]) == 0
    out = capsys.readouterr().out
    assert "PASS  python" in out
    assert "PASS  database" in out
    assert "PASS  ui" in out
    assert "all checks passed" in out


def test_doctor_warns_when_database_directory_missing(monkeypatch, capsys, ui_ready, tmp_path) -> None:
    monkeypatch.delenv("AGENT_DEBUGGER_MODE", raising=False)
    monkeypatch.setenv(
        "AGENT_DEBUGGER_DB_URL",
        f"sqlite+aiosqlite:///{tmp_path}/not-created-yet/agent_debugger.db",
    )

    assert run_doctor(["--port", "0"]) == 0
    out = capsys.readouterr().out
    assert "WARN  database" in out


def test_doctor_fails_when_database_parent_is_a_file(monkeypatch, capsys, ui_ready, tmp_path) -> None:
    monkeypatch.delenv("AGENT_DEBUGGER_MODE", raising=False)
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    monkeypatch.setenv(
        "AGENT_DEBUGGER_DB_URL",
        f"sqlite+aiosqlite:///{blocker}/agent_debugger.db",
    )

    assert run_doctor(["--port", "0"]) == 1
    out = capsys.readouterr().out
    assert "FAIL  database" in out
    assert "1 check(s) failed" in out


def test_doctor_fails_when_ui_assets_missing(monkeypatch, capsys, tmp_path) -> None:
    monkeypatch.chdir(REPO_ROOT)
    monkeypatch.delenv("AGENT_DEBUGGER_DB_URL", raising=False)
    monkeypatch.delenv("AGENT_DEBUGGER_MODE", raising=False)
    monkeypatch.setattr(api.ui_routes, "DIST_PATH", tmp_path)

    assert run_doctor(["--port", "0"]) == 1
    out = capsys.readouterr().out
    assert "FAIL  ui" in out


def test_doctor_warns_but_passes_on_busy_port(monkeypatch, capsys, ui_ready) -> None:
    monkeypatch.chdir(REPO_ROOT)
    monkeypatch.delenv("AGENT_DEBUGGER_DB_URL", raising=False)
    monkeypatch.delenv("AGENT_DEBUGGER_MODE", raising=False)

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupier:
        occupier.bind(("127.0.0.1", 0))
        occupier.listen(1)
        busy_port = occupier.getsockname()[1]

        assert run_doctor(["--port", str(busy_port)]) == 0
        out = capsys.readouterr().out
    assert "WARN  port" in out
    assert "all checks passed" in out
