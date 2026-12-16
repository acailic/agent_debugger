"""CLI entry point for peaky-peek-server.

This module provides the command-line interface for running the server.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import os
import socket
import sys
import webbrowser
from pathlib import Path

import uvicorn

_PASS = "pass"
_WARN = "warn"
_INFO = "info"
_FAIL = "fail"


def _version() -> str:
    try:
        return importlib.metadata.version("peaky-peek-server")
    except importlib.metadata.PackageNotFoundError:
        return "0.0.0-dev"


def _check_python() -> tuple[str, str]:
    ok = sys.version_info >= (3, 10)
    return (_PASS if ok else _FAIL), sys.version.split()[0]


def _check_dependencies() -> tuple[str, str]:
    missing = []
    for module in ("fastapi", "uvicorn", "sqlalchemy", "aiosqlite", "alembic", "cryptography"):
        try:
            importlib.import_module(module)
        except ImportError:
            missing.append(module)
    if missing:
        return _FAIL, f"missing: {', '.join(missing)}"
    return _PASS, "fastapi, uvicorn, sqlalchemy, aiosqlite, alembic, cryptography"


def _check_database() -> tuple[str, str]:
    from storage.engine import get_database_url

    url = get_database_url()
    if "sqlite" not in url:
        return _WARN, f"external database configured ({url.split(':')[0]}); connectivity not checked"
    path = Path(url.split(":///", 1)[1]).expanduser()
    parent = path.parent if path.parent != Path("") else Path(".")
    if not parent.is_dir():
        if parent.exists():
            return _FAIL, f"database path {parent} exists but is not a directory"
        return _WARN, f"database directory {parent} does not exist yet (created on first start)"
    if not os.access(parent, os.W_OK | os.X_OK):
        return _FAIL, f"database directory {parent} is not writable"
    detail = f"{path} (directory writable"
    if path.is_file():
        import sqlite3

        try:
            with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as conn:
                conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
            detail += ", readable)"
        except sqlite3.Error as exc:
            return _FAIL, f"{path} exists but is not a readable SQLite database ({exc})"
    else:
        detail += ", not created yet)"
    return _PASS, detail


def _check_port(host: str, port: int) -> tuple[str, str]:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
        except OSError as exc:
            return _WARN, f"{host}:{port} unavailable ({exc.strerror}); a server may already be running"
    return _PASS, f"{host}:{port} available"


def _check_ui() -> tuple[str, str]:
    from api.ui_routes import DIST_PATH

    index = DIST_PATH / "index.html"
    if index.is_file():
        return _PASS, str(DIST_PATH)
    return _FAIL, f"bundled UI missing at {DIST_PATH} (build frontend/ for a source checkout)"


def _check_evidence_dir() -> tuple[str, str]:
    directory = Path(os.environ.get("EVIDENCE_PACKAGE_DIR", "data/evidence"))
    if not directory.is_dir():
        return _WARN, f"{directory} not created yet (created on first package export)"
    packages = sum(1 for entry in directory.iterdir() if (entry / "manifest.json").is_file())
    return _PASS, f"{directory} ({packages} package(s))"


def _check_auth_mode() -> tuple[str, str]:
    mode = os.environ.get("AGENT_DEBUGGER_MODE", "").strip().lower() or "local"
    if mode == "cloud":
        return _INFO, "cloud mode — Bearer API keys required"
    return _INFO, "local mode — keyless loopback"


def run_doctor(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="peaky-peek doctor",
        description="Check that this machine can run the Peaky Peek server",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Host to probe (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Port to probe (default: 8000)")
    args = parser.parse_args(argv)

    checks = [
        ("python", _check_python),
        ("dependencies", _check_dependencies),
        ("database", _check_database),
        ("port", lambda: _check_port(args.host, args.port)),
        ("ui", _check_ui),
        ("evidence", _check_evidence_dir),
        ("auth mode", _check_auth_mode),
    ]

    failures = 0
    for name, check in checks:
        try:
            status, detail = check()
        except Exception as exc:  # a probe must report, not crash the doctor
            status, detail = _FAIL, f"{type(exc).__name__}: {exc}"
        if status == _FAIL:
            failures += 1
        print(f"{status.upper():<5} {name:<13} {detail}")

    print()
    if failures:
        print(f"{failures} check(s) failed")
        return 1
    print("all checks passed")
    return 0


def main() -> None:
    """Main CLI entry point."""
    argv = sys.argv[1:]
    if argv[:1] == ["doctor"]:
        raise SystemExit(run_doctor(argv[1:]))

    parser = argparse.ArgumentParser(
        prog="peaky-peek",
        description="Debug AI agents with time-travel replay and decision trees",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host to bind (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Port to bind (default: 8000)",
    )
    parser.add_argument(
        "--open",
        action="store_true",
        help="Open browser after starting",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {_version()}",
    )

    args = parser.parse_args(argv)

    if args.open:
        webbrowser.open(f"http://{args.host}:{args.port}")

    uvicorn.run("api.main:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
