"""Install each built artifact in a clean container for its distribution."""

from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from .targets import TARGETS
from .util import require_tool


@dataclass
class Result:
    target: str
    image: str
    passed: bool
    seconds: float
    log: str


def container_script(target: str, name: str, smoke_test: str | None) -> str:
    t = TARGETS[target]
    steps = ["set -e", "cp -r /pkg /work", "cd /work", t.install, t.query.format(name=name)]
    if smoke_test:
        steps.append(smoke_test)
    return "\n".join(steps)


def run_one(target: str, artifact_dir: Path, name: str, smoke_test: str | None) -> Result:
    t = TARGETS[target]
    start = time.monotonic()
    if not artifact_dir.is_dir() or not any(artifact_dir.iterdir()):
        return Result(target, t.image, False, 0.0, f"no artifacts in {artifact_dir} (run `mdp build` first)")
    cmd = [
        "docker", "run", "--rm",
        "-v", f"{artifact_dir.resolve()}:/pkg:ro",
        t.image, "sh", "-c", container_script(target, name, smoke_test),
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return Result(target, t.image, proc.returncode == 0, time.monotonic() - start, proc.stdout)


def run_all(targets: list[str], dist: Path, name: str, smoke_test: str | None) -> list[Result]:
    require_tool("docker")
    return [run_one(t, dist / t, name, smoke_test) for t in targets]
