"""Run each format's native linter over the built artifacts."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .targets import TARGETS

RPMLINT_CONFIG = Path(__file__).with_name("rpmlint.toml")


@dataclass
class LintResult:
    target: str
    tool: str
    passed: bool
    output: str


def lint_command(target: str, artifact_dir: Path) -> list[str] | None:
    family = TARGETS[target].family
    if family == "deb":
        debs = sorted(str(p) for p in artifact_dir.glob("*.deb"))
        return ["lintian", "--fail-on", "error", *debs] if debs else None
    if family == "rpm":
        rpms = sorted(str(p) for p in artifact_dir.glob("*.rpm"))
        return ["rpmlint", "-c", str(RPMLINT_CONFIG), *rpms] if rpms else None
    if family == "nix":
        if not (artifact_dir / "flake.nix").exists():
            return None
        # `path:` stops Nix from treating the flake as part of an enclosing git checkout.
        return ["nix", "--extra-experimental-features", "nix-command flakes",
                "flake", "check", f"path:{artifact_dir.resolve()}"]
    raise ValueError(f"no linter for package family '{family}'")


def lint_one(target: str, artifact_dir: Path) -> LintResult:
    cmd = lint_command(target, artifact_dir)
    if cmd is None:
        return LintResult(target, "-", False, f"no artifacts in {artifact_dir} (run `mdp build` first)")
    tool = cmd[0]
    if shutil.which(tool) is None:
        return LintResult(target, tool, False, f"'{tool}' is not installed")
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return LintResult(target, tool, proc.returncode == 0, proc.stdout)
