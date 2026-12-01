"""Registry of supported distributions.

A target ties together the key used in manifests (dependency map and
profiles), the package format built for it, and the container used to
install-test that package. Adding a distribution that uses an existing
format (deb, rpm, nix) only needs a new entry here.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Target:
    name: str      # key in the manifest's dependency map and profiles
    family: str    # package format: deb | rpm | nix
    image: str     # container image used by `mdp test`
    install: str   # shell run inside /work (a copy of dist/<target>)
    query: str     # shell that proves the package is registered; {name} is substituted


NIX = "nix --extra-experimental-features 'nix-command flakes'"

TARGETS: dict[str, Target] = {
    "debian": Target(
        name="debian",
        family="deb",
        image="ubuntu:24.04",
        install="apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ./*.deb",
        query="dpkg -s {name} >/dev/null",
    ),
    "rhel": Target(
        name="rhel",
        family="rpm",
        image="rockylinux/rockylinux:9",
        install="dnf install -y -q --allowerasing ./*.rpm",
        query="rpm -q {name}",
    ),
    "suse": Target(
        name="suse",
        family="rpm",
        image="opensuse/leap:15",
        install="zypper --non-interactive --quiet install --allow-unsigned-rpm ./*.rpm",
        query="rpm -q {name}",
    ),
    "nix": Target(
        name="nix",
        family="nix",
        image="nixos/nix:latest",
        install=f"{NIX} build path:/work#default -o /result && export PATH=/result/bin:$PATH",
        query="test -e /result",
    ),
}
