"""Publish built .deb/.rpm files into apt and yum repositories per release channel.

Layout produced under repo/<channel>/:

    apt/pool/main/<pkg>.deb
    apt/dists/<channel>/Release
    apt/dists/<channel>/main/binary-<arch>/Packages{,.gz}
    rpm/<target>/<pkg>.rpm + repodata/      (one yum repo per rpm target)
    mdp-<channel>.list                      (apt source line)
    rpm/<target>/mdp-<channel>.repo         (yum/dnf/zypper repo file)
"""

from __future__ import annotations

import gzip
import shutil
from pathlib import Path

from .targets import TARGETS
from .util import run

CHANNELS = ("stable", "beta")
APT_ARCHES = ("amd64", "arm64")


def publish_apt(debs: list[Path], channel_dir: Path, channel: str, base_url: str) -> Path:
    apt = channel_dir / "apt"
    pool = apt / "pool" / "main"
    pool.mkdir(parents=True, exist_ok=True)
    for deb in debs:
        shutil.copy2(deb, pool / deb.name)

    dist = apt / "dists" / channel
    for arch in APT_ARCHES:
        # Architecture: all packages are listed in every binary-<arch> index.
        packages = run(["apt-ftparchive", "--arch", arch, "packages", "pool"], cwd=apt)
        index = dist / "main" / f"binary-{arch}"
        index.mkdir(parents=True, exist_ok=True)
        (index / "Packages").write_text(packages)
        (index / "Packages.gz").write_bytes(gzip.compress(packages.encode(), mtime=0))

    # Drop the previous Release first so it is not hashed into the new one.
    (dist / "Release").unlink(missing_ok=True)
    release = run([
        "apt-ftparchive",
        "-o", "APT::FTPArchive::Release::Origin=mdp",
        "-o", f"APT::FTPArchive::Release::Label=mdp-{channel}",
        "-o", f"APT::FTPArchive::Release::Suite={channel}",
        "-o", f"APT::FTPArchive::Release::Codename={channel}",
        "-o", f"APT::FTPArchive::Release::Architectures={' '.join(APT_ARCHES)}",
        "-o", "APT::FTPArchive::Release::Components=main",
        "release", f"dists/{channel}",
    ], cwd=apt)
    (dist / "Release").write_text(release)

    (channel_dir / f"mdp-{channel}.list").write_text(
        f"deb [trusted=yes] {base_url}/{channel}/apt {channel} main\n"
    )
    return apt


def publish_yum(rpms: list[Path], channel_dir: Path, channel: str, target: str, base_url: str) -> Path:
    repo = channel_dir / "rpm" / target
    repo.mkdir(parents=True, exist_ok=True)
    for rpm in rpms:
        shutil.copy2(rpm, repo / rpm.name)
    run(["createrepo_c", "--update", "--quiet", str(repo)])
    (repo / f"mdp-{channel}.repo").write_text(
        f"[mdp-{channel}]\n"
        f"name=mdp {channel} ({target})\n"
        f"baseurl={base_url}/{channel}/rpm/{target}\n"
        f"enabled=1\n"
        f"gpgcheck=0\n"
    )
    return repo


def publish(dist: Path, repo_root: Path, channel: str, base_url: str | None) -> list[Path]:
    if channel not in CHANNELS:
        raise ValueError(f"channel must be one of {CHANNELS}")
    channel_dir = repo_root / channel
    base_url = (base_url or repo_root.resolve().as_uri()).rstrip("/")
    published = []
    for name, target in TARGETS.items():
        artifacts = dist / name
        if target.family == "deb":
            debs = sorted(artifacts.glob("*.deb"))
            if debs:
                published.append(publish_apt(debs, channel_dir, channel, base_url))
        elif target.family == "rpm":
            rpms = sorted(artifacts.glob("*.rpm"))
            if rpms:
                published.append(publish_yum(rpms, channel_dir, channel, name, base_url))
    return published
