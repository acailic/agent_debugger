"""Drift guard: the Docker image must ship every package the server wheel ships.

The v0.7.0 release added ``evidence/`` to ``pyproject-server.toml`` but not to
the Dockerfile, so the container image crashed at import (``api.main`` ->
``api.evidence_routes`` -> ``evidence.adapter``). The docker slice of
``scripts/install_smoke.sh`` catches this, but it is not wired into CI yet;
this static check keeps the two package lists aligned in the normal suite.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
_COPY_DIR_RE = re.compile(r"^COPY\s+(\S+?)/\s", re.MULTILINE)


def _server_wheel_packages() -> list[str]:
    text = (REPO_ROOT / "pyproject-server.toml").read_text(encoding="utf-8")
    match = re.search(r"^packages\s*=\s*\[([^\]]*)\]", text, re.MULTILINE)
    assert match, "packages list not found in pyproject-server.toml"
    return re.findall(r'"([^"]+)"', match.group(1))


def _dockerfile_copied_dirs() -> set[str]:
    text = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    return {Path(src).name for src in _COPY_DIR_RE.findall(text)}


def test_dockerfile_copies_every_server_package() -> None:
    copied = _dockerfile_copied_dirs()
    missing = [pkg for pkg in _server_wheel_packages() if pkg not in copied]
    assert not missing, (
        f"Dockerfile does not COPY server package(s) {missing}; "
        "the image will crash at import even though the wheel ships them"
    )


def test_dockerfile_copies_no_unshipped_python_package() -> None:
    shipped = set(_server_wheel_packages())
    stale = [
        name
        for name in _dockerfile_copied_dirs()
        if name not in shipped and (REPO_ROOT / name / "__init__.py").is_file()
    ]
    assert not stale, (
        f"Dockerfile copies package(s) {stale} that pyproject-server.toml does "
        "not ship; remove the COPY or add the package to the wheel"
    )
