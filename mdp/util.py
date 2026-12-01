"""Small helpers shared by the builders and commands."""

from __future__ import annotations

import os
import shutil
import subprocess
import textwrap
import time
from pathlib import Path


class ToolError(Exception):
    pass


def require_tool(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise ToolError(f"'{name}' is not installed or not on PATH")
    return path


def run(cmd: list[str], cwd: Path | None = None) -> str:
    """Run a command, returning stdout; raise ToolError with its output on failure."""
    require_tool(cmd[0])
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise ToolError(f"{' '.join(cmd)} failed ({proc.returncode}):\n{proc.stdout}{proc.stderr}")
    return proc.stdout


def wrap(text: str, width: int = 79) -> list[str]:
    """Wrap free text into lines, keeping blank lines as paragraph breaks."""
    lines: list[str] = []
    for para in text.split("\n\n"):
        if lines:
            lines.append("")
        lines.extend(textwrap.wrap(" ".join(para.split()), width) or [""])
    return lines


def build_time() -> float:
    """Honour SOURCE_DATE_EPOCH so rebuilds are reproducible."""
    return float(os.environ.get("SOURCE_DATE_EPOCH", time.time()))


def fresh_dir(path: Path) -> Path:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    return path
