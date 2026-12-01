"""Generate a flake.nix derivation (plus its sources) from a manifest."""

from __future__ import annotations

import shutil
from pathlib import Path

from .manifest import Manifest

NIXPKGS = "github:NixOS/nixpkgs/nixos-25.05"


def nix_str(value: str) -> str:
    escaped = (value.replace("\\", "\\\\").replace('"', '\\"')
               .replace("${", "\\${").replace("\n", "\\n"))
    return f'"{escaped}"'


def _attr(name: str) -> str:
    """Reference a nixpkgs attribute path such as 'curl.dev' under `pkgs`."""
    return "pkgs." + name


def _has_unit(m: Manifest) -> bool:
    return m.systemd_unit is not None and m.profiles["nix"].systemd


def _derivation(m: Manifest) -> str:
    deps = " ".join(_attr(d) for d in m.deps_for("nix"))
    meta = (
        f"meta = {{\n"
        f"            description = {nix_str(m.summary)};\n"
        f"            homepage = {nix_str(m.homepage)};\n"
        f"            license = pkgs.lib.getLicenseFromSpdxId {nix_str(m.license)};\n"
        f"            platforms = pkgs.lib.platforms.linux;\n"
        f"          }};"
    )
    if m.is_meta:
        # A meta-package is just an environment that pulls in its dependencies.
        return (
            f"pkgs.buildEnv {{\n"
            f"          name = {nix_str(f'{m.name}-{m.version}')};\n"
            f"          paths = [ {deps} ];\n"
            f"          ignoreCollisions = true;\n"
            f"          {meta}\n"
            f"        }}"
        )

    install = [f"install -Dm{f.mode:04o} {nix_str(f.dest)} \"$out/{f.dest}\"" for f in m.files]
    if _has_unit(m):
        unit_dest = f"$out/lib/systemd/system/{m.systemd_unit.name}"
        install += [
            f"install -Dm0644 {nix_str('systemd/' + m.systemd_unit.name)} \"{unit_dest}\"",
            f"substituteInPlace \"{unit_dest}\" --replace-fail @PREFIX@ \"$out\"",
        ]
    # Wrap executables so runtime dependencies are on PATH without polluting the profile.
    fixup = ""
    if deps:
        fixup = (
            "          postFixup = ''\n"
            "            if [ -d \"$out/bin\" ]; then\n"
            "              for f in \"$out\"/bin/*; do\n"
            "                wrapProgram \"$f\" --prefix PATH : ${pkgs.lib.makeBinPath runtimeDeps}\n"
            "              done\n"
            "            fi\n"
            "          '';\n"
        )
    body = "\n".join(f"            {line}" for line in install)
    return (
        f"pkgs.stdenvNoCC.mkDerivation {{\n"
        f"          pname = {nix_str(m.name)};\n"
        f"          version = {nix_str(m.version)};\n"
        f"          src = ./src;\n"
        f"          nativeBuildInputs = [ pkgs.makeWrapper ];\n"
        f"          propagatedBuildInputs = runtimeDeps;\n"
        f"          dontBuild = true;\n"
        f"          installPhase = ''\n"
        f"            runHook preInstall\n"
        f"{body}\n"
        f"            runHook postInstall\n"
        f"          '';\n"
        f"{fixup}"
        f"          {meta}\n"
        f"        }}"
    )


def render_flake(m: Manifest) -> str:
    deps = " ".join(_attr(d) for d in m.deps_for("nix"))
    return f"""{{
  description = {nix_str(m.summary)};

  inputs.nixpkgs.url = "{NIXPKGS}";

  outputs = {{ self, nixpkgs }}:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${{system}});
    in
    {{
      packages = forAllSystems (pkgs:
        let
          runtimeDeps = [ {deps} ];
          package = {_derivation(m).replace(chr(10), chr(10) + "  ")};
        in
        {{
          {nix_ident(m.name)} = package;
          default = package;
        }});
    }};
}}
"""


def nix_ident(name: str) -> str:
    """Package names may contain '.', which is not valid in a Nix attribute name unquoted."""
    return name if all(c.isalnum() or c in "-_" for c in name) else nix_str(name)


def build(m: Manifest, target: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    if not m.is_meta:
        src = out_dir / "src"
        for f in m.files:
            dest = src / f.dest
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f.src, dest)
        if _has_unit(m):
            (src / "systemd").mkdir(parents=True, exist_ok=True)
            shutil.copyfile(m.systemd_unit, src / "systemd" / m.systemd_unit.name)
    flake = out_dir / "flake.nix"
    flake.write_text(render_flake(m))
    return flake
