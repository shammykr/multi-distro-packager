"""`mdp` command-line interface."""

from __future__ import annotations

import click

from . import __version__


@click.group()
@click.version_option(__version__, prog_name="mdp")
def cli() -> None:
    """Multi-Distro Packager: one manifest to .deb, .rpm and a Nix flake."""
