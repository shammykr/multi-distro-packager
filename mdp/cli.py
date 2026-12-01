"""`mdp` command-line interface."""

from __future__ import annotations

import json
from pathlib import Path

import click

from . import __version__, deb, nix, rpm
from .manifest import ManifestError, load
from .targets import TARGETS
from .util import ToolError, fresh_dir

BUILDERS = {"deb": deb.build, "rpm": rpm.build, "nix": nix.build}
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
    for name in targets or TARGETS:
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


def _read_build_info(dist: Path) -> dict:
    info = dist / BUILD_INFO
    if not info.exists():
        raise click.ClickException(f"{info} not found; run `mdp build MANIFEST` first")
    return json.loads(info.read_text())


@cli.command("test")
@targets_option
@dist_option
def test_cmd(targets: tuple[str, ...], dist: Path) -> None:
    """Install each artifact in a container for its distribution."""
    from .installtest import run_all

    info = _read_build_info(dist)
    try:
        results = run_all(list(targets or TARGETS), dist, info["name"], info.get("smoke_test"))
    except ToolError as exc:
        raise click.ClickException(str(exc))
    for r in results:
        if not r.passed:
            tail = "\n".join(r.log.rstrip().splitlines()[-25:])
            click.echo(f"--- {r.target} ({r.image}) failed; last lines:\n{tail}\n", err=True)
    _print_table(
        ["TARGET", "IMAGE", "RESULT", "TIME"],
        [[r.target, r.image, "PASS" if r.passed else "FAIL", f"{r.seconds:.1f}s"] for r in results],
    )
    if not all(r.passed for r in results):
        raise SystemExit(1)


@cli.command()
@targets_option
@dist_option
def lint(targets: tuple[str, ...], dist: Path) -> None:
    """Run lintian, rpmlint and `nix flake check`; exit non-zero on errors."""
    from .lint import lint_one

    results = [lint_one(t, dist / t) for t in targets or TARGETS]
    for r in results:
        click.echo(f"=== {r.target}: {r.tool} ===")
        click.echo(r.output.rstrip() or "(no findings)")
    _print_table(
        ["TARGET", "LINTER", "RESULT"],
        [[r.target, r.tool, "PASS" if r.passed else "FAIL"] for r in results],
    )
    if not all(r.passed for r in results):
        raise SystemExit(1)


@cli.command("publish")
@click.option("--channel", required=True, type=click.Choice(["stable", "beta"]),
              help="Release channel to publish into.")
@dist_option
@click.option("--repo", "repo_root", default="repo", show_default=True,
              type=click.Path(file_okay=False, path_type=Path), help="Repository root directory.")
@click.option("--base-url", default=None,
              help="URL the repo root is served at, used in the generated .list/.repo files "
                   "(default: file:// URL of --repo).")
def publish_cmd(channel: str, dist: Path, repo_root: Path, base_url: str | None) -> None:
    """Publish built .deb/.rpm files into apt and yum repos under repo/<channel>/."""
    from .publish import publish

    try:
        published = publish(dist, repo_root, channel, base_url)
    except ToolError as exc:
        raise click.ClickException(str(exc))
    if not published:
        raise click.ClickException(f"no .deb or .rpm files found under {dist}/")
    for path in published:
        click.echo(f"  published {path}")
