"""Load and validate a package manifest (YAML)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from .targets import TARGETS

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]+$")
VERSION_RE = re.compile(r"^[0-9][A-Za-z0-9.+~]*$")
DEFAULT_PROFILE = {"prefix": "/usr", "systemd": True}


class ManifestError(Exception):
    pass


@dataclass
class FileEntry:
    src: Path   # absolute path on disk
    dest: str   # path relative to the install prefix, e.g. "bin/tool"
    mode: int


@dataclass
class Profile:
    prefix: str
    systemd: bool


@dataclass
class Manifest:
    path: Path
    name: str
    version: str
    release: str
    summary: str
    description: str
    license: str
    maintainer: str
    homepage: str
    architecture: str              # "all" or "native"
    files: list[FileEntry]
    dependencies: list[dict[str, str]]  # one {target: package-name} map per dependency
    systemd_unit: Path | None
    smoke_test: str | None
    profiles: dict[str, Profile]

    @property
    def is_meta(self) -> bool:
        return not self.files

    def deps_for(self, target: str) -> list[str]:
        return [dep[target] for dep in self.dependencies if dep.get(target)]

    def unit_text(self, target: str, prefix: str | None = None) -> str | None:
        """Systemd unit contents for a target, or None if disabled/absent."""
        if self.systemd_unit is None or not self.profiles[target].systemd:
            return None
        prefix = prefix if prefix is not None else self.profiles[target].prefix
        return self.systemd_unit.read_text().replace("@PREFIX@", prefix)


def _require(data: dict, key: str, path: Path) -> str:
    value = data.get(key)
    if value is None or str(value).strip() == "":
        raise ManifestError(f"{path}: missing required field '{key}'")
    return str(value).strip()


def _parse_dependency(raw, path: Path) -> dict[str, str]:
    if isinstance(raw, str):
        return {t: raw for t in TARGETS}
    if not isinstance(raw, dict):
        raise ManifestError(f"{path}: dependency must be a string or a mapping, got {raw!r}")
    unknown = set(raw) - set(TARGETS) - {"name"}
    if unknown:
        raise ManifestError(f"{path}: unknown keys in dependency {raw!r}: {sorted(unknown)}")
    default = raw.get("name")
    out = {}
    for t in TARGETS:
        # A per-target key overrides the default; an explicit null/empty skips that target.
        value = raw[t] if t in raw else default
        if value:
            out[t] = str(value)
    if not out:
        raise ManifestError(f"{path}: dependency {raw!r} does not name a package for any target")
    return out


def load(path: str | Path) -> Manifest:
    path = Path(path).resolve()
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except yaml.YAMLError as exc:
        raise ManifestError(f"{path}: invalid YAML: {exc}") from exc
    base = path.parent

    name = _require(data, "name", path)
    if not NAME_RE.match(name):
        raise ManifestError(f"{path}: name '{name}' must match {NAME_RE.pattern}")
    version = _require(data, "version", path)
    if not VERSION_RE.match(version):
        raise ManifestError(f"{path}: version '{version}' must match {VERSION_RE.pattern}")
    summary = _require(data, "summary", path)
    if summary.endswith("."):
        raise ManifestError(f"{path}: summary should not end with a period")

    architecture = str(data.get("architecture", "all"))
    if architecture not in ("all", "native"):
        raise ManifestError(f"{path}: architecture must be 'all' or 'native'")

    files = []
    for entry in data.get("files") or []:
        src = (base / _require(entry, "src", path)).resolve()
        if not src.is_file():
            raise ManifestError(f"{path}: file not found: {src}")
        dest = _require(entry, "dest", path).strip("/")
        files.append(FileEntry(src=src, dest=dest, mode=int(str(entry.get("mode", "0644")), 8)))

    unit = data.get("systemd_unit")
    unit_path = None
    if unit:
        unit_path = (base / unit).resolve()
        if not unit_path.is_file():
            raise ManifestError(f"{path}: systemd unit not found: {unit_path}")

    raw_profiles = data.get("profiles") or {}
    unknown = set(raw_profiles) - set(TARGETS)
    if unknown:
        raise ManifestError(f"{path}: unknown profile targets: {sorted(unknown)}")
    profiles = {}
    for t in TARGETS:
        merged = {**DEFAULT_PROFILE, **(raw_profiles.get(t) or {})}
        if not str(merged["prefix"]).startswith("/"):
            raise ManifestError(f"{path}: profiles.{t}.prefix must be an absolute path")
        profiles[t] = Profile(prefix=str(merged["prefix"]).rstrip("/") or "/", systemd=bool(merged["systemd"]))

    manifest = Manifest(
        path=path,
        name=name,
        version=version,
        release=str(data.get("release", 1)),
        summary=summary,
        description=str(data.get("description") or summary).strip(),
        license=_require(data, "license", path),
        maintainer=_require(data, "maintainer", path),
        homepage=str(data.get("homepage", "")),
        architecture=architecture,
        files=files,
        dependencies=[_parse_dependency(d, path) for d in data.get("dependencies") or []],
        systemd_unit=unit_path,
        smoke_test=data.get("smoke_test"),
        profiles=profiles,
    )
    if manifest.is_meta and not manifest.dependencies:
        raise ManifestError(f"{path}: a manifest needs files, dependencies, or both")
    return manifest
