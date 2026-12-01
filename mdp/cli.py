"""`mdp` command-line interface."""

from __future__ import annotations

import json
from pathlib import Path

import click

from . import __version__, deb, rpm
from .manifest import ManifestError, load
from .targets import TARGETS
from .util import ToolError, fresh_dir

BUILDERS = {"deb": deb.build, "rpm": rpm.build}
BUILD_INFO = "build-info.json"

targets_option = click.option(
    "--target", "-t", "targets", multiple=True, type=click.Choice(list(TARGETS)),
    help="Limit to these targets (repeatable). Default: all.",
)
dist_option = click.option(
    "--dist", default="dist", show_default=True, type=click.Path(file_okay=False, path_type=Path),
    help="Directory holding build outputs, one subdirectory per target.",
)


def _print_table(headers: list[str], rows: list[list[str]]) -> None:
    widths = [max(len(str(r[i])) for r in [headers, *rows]) for i in range(len(headers))]
    line = "+".join("-" * (w + 2) for w in widths)
    fmt = lambda row: "|".join(f" {str(c):<{w}} " for c, w in zip(row, widths))
    click.echo(f"+{line}+\n|{fmt(headers)}|\n+{line}+")
    for row in rows:
        click.echo(f"|{fmt(row)}|")
    click.echo(f"+{line}+")


@click.group()
@click.version_option(__version__, prog_name="mdp")
def cli() -> None:
    """Multi-Distro Packager: one manifest to .deb, .rpm and a Nix flake."""


@cli.command()
@click.argument("manifest", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@targets_option
@dist_option
def build(manifest: Path, targets: tuple[str, ...], dist: Path) -> None:
    """Build packages for each target from MANIFEST."""
    try:
        m = load(manifest)
    except ManifestError as exc:
        raise click.ClickException(str(exc))
    kind = "meta-package" if m.is_meta else "package"
    click.echo(f"Building {kind} {m.name} {m.version}-{m.release}")
    for name in targets or [t for t in TARGETS if TARGETS[t].family in BUILDERS]:
        out_dir = fresh_dir(dist / name)
        try:
            artifact = BUILDERS[TARGETS[name].family](m, name, out_dir)
        except ToolError as exc:
            raise click.ClickException(f"[{name}] {exc}")
        click.echo(f"  {name:<8} {artifact}")
    # Remember what was built so test/lint/publish need no manifest argument.
    (dist / BUILD_INFO).write_text(json.dumps(
        {"name": m.name, "version": m.version, "release": m.release, "smoke_test": m.smoke_test},
        indent=2,
    ))

