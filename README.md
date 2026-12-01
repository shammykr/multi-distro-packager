# Multi-Distro Packager (`mdp`)

One YAML manifest in, three native package formats out.

`mdp` reads a manifest describing a Linux user-space package (a tool with files,
or a meta-package that only pulls in dependencies) and generates:

- a **.deb** built with `dpkg-deb`
- an **.rpm** built with `rpmbuild` from a generated spec (one per RPM target, because
  RHEL and SUSE name their dependencies differently)
- a **Nix flake** (`flake.nix`) with the derivation

Each output is install-tested in a clean container for its distribution, linted with
the distribution's own linter, and the .deb/.rpm files can be published into apt and
yum repositories with `stable` and `beta` release channels.

| Target   | Format | Install test image          | Installer        | Linter              |
|----------|--------|-----------------------------|------------------|---------------------|
| `debian` | .deb   | `ubuntu:24.04`              | apt              | lintian             |
| `rhel`   | .rpm   | `rockylinux/rockylinux:9`   | dnf/yum          | rpmlint             |
| `suse`   | .rpm   | `opensuse/leap:15`          | zypper           | rpmlint             |
| `nix`    | flake  | `nixos/nix`                 | `nix build`      | `nix flake check`   |

## Architecture

```
                       manifest.yaml
                            |
                     mdp/manifest.py        validate, resolve per-distro
                            |               dependency names + target profiles
          +-----------------+-----------------+------------------+
          |                 |                 |                  |
     mdp/deb.py        mdp/rpm.py        mdp/rpm.py         mdp/nix.py
     (debian)          (rhel)            (suse)             (nix)
     dpkg-deb          spec + rpmbuild   spec + rpmbuild    flake.nix + src/
          |                 |                 |                  |
          v                 v                 v                  v
   dist/debian/*.deb  dist/rhel/*.rpm   dist/suse/*.rpm    dist/nix/flake.nix
          |                 |                 |                  |
          +--------+--------+--------+--------+------------------+
                   |                 |
             mdp lint           mdp test                 (mdp/lint.py, mdp/installtest.py)
       lintian / rpmlint /   docker run <image>: install,
       nix flake check       query package db, smoke test
                   |
             mdp publish --channel stable|beta            (mdp/publish.py)
                   |
      repo/<channel>/apt/        apt-ftparchive: pool/, dists/<channel>/Release, Packages
      repo/<channel>/rpm/rhel/   createrepo_c: repodata/
      repo/<channel>/rpm/suse/   createrepo_c: repodata/
```

`mdp/targets.py` is the single registry that maps a target name to its package
format, container image, install command and package query.

## Manifest format

Two examples are included:

- [`examples/diskwatch/manifest.yaml`](examples/diskwatch/manifest.yaml): a tool (shell script + systemd unit)
- [`examples/devtools-meta/manifest.yaml`](examples/devtools-meta/manifest.yaml): a meta-package (no files, only dependencies)

```yaml
name: diskwatch                 # required; lowercase package name
version: 1.0.0                  # required
release: 1                      # package revision (deb "-1", rpm Release)
summary: Report filesystems above a disk usage threshold   # required, no trailing period
description: |                  # long description, wrapped automatically
  ...
license: MIT                    # required; SPDX id (also used for nixpkgs lib.licenses)
maintainer: Name <email>        # required
homepage: https://example.org
architecture: all               # all (scripts/data, default) | native (compiled binaries)

files:                          # omit entirely for a meta-package
  - src: diskwatch              # relative to the manifest
    dest: bin/diskwatch         # relative to the target's install prefix
    mode: "0755"

systemd_unit: diskwatch.service # optional; @PREFIX@ in the unit is replaced per target

dependencies:
  - git                         # string: same package name on every target
  - name: make                  # mapping: default name ...
    nix: gnumake                # ... with per-target overrides
  - debian: libcurl4-openssl-dev
    rhel: libcurl-devel
    suse: libcurl-devel
    nix: curl.dev               # nixpkgs attribute path
  - name: coreutils
    debian: null                # null skips the dependency on that target

smoke_test: diskwatch --version # optional; run in each container after install

profiles:                       # per-target settings; all keys optional
  debian: { prefix: /usr, systemd: true }
  rhel:   { prefix: /usr, systemd: true }
  suse:   { prefix: /usr, systemd: false }
  nix:    { systemd: true }     # prefix is always $out on Nix
```

Defaults for every profile are `prefix: /usr` and `systemd: true`. With `systemd: false`
the unit is left out of that target's package. A manifest with no `files` is a
meta-package: Debian gets `Section: metapackages`, the RPMs carry only `Requires:`
lines, and Nix gets a `buildEnv` of the dependencies. For tools, Nix executables are
wrapped so their runtime dependencies are on `PATH`.

## How to run

Requirements: Python 3.11+, plus the tools for the steps you run. Build and lint need a
Linux host (or a Linux container); install tests need Docker.

| Step        | Tools                                                             |
|-------------|-------------------------------------------------------------------|
| build       | `dpkg-deb` (dpkg-dev), `rpmbuild` (rpm); nothing extra for Nix     |
| lint        | `lintian`, `rpmlint`, `nix` with flakes                           |
| test        | `docker`                                                          |
| publish     | `apt-ftparchive` (apt-utils), `createrepo_c` (createrepo-c)        |

On Ubuntu 24.04:

```sh
sudo apt-get install dpkg-dev rpm lintian rpmlint apt-utils createrepo-c
pip install .

mdp build examples/diskwatch/manifest.yaml        # -> dist/{debian,rhel,suse,nix}/
mdp lint                                          # exits 1 on any linter error
mdp test                                          # install tests in Docker
mdp publish --channel beta                        # -> repo/beta/
```

Every command accepts `--target/-t` (repeatable) to limit targets and `--dist` to
choose the output directory. `mdp build` writes `dist/build-info.json`, so `lint`,
`test` and `publish` don't need the manifest again.

Example `mdp test` output:

```
+--------+-------------------------+--------+-------+
| TARGET | IMAGE                   | RESULT | TIME  |
+--------+-------------------------+--------+-------+
| debian | ubuntu:24.04            | PASS   | 10.6s |
| rhel   | rockylinux/rockylinux:9 | PASS   | 11.0s |
| suse   | opensuse/leap:15        | PASS   | 56.8s |
| nix    | nixos/nix:latest        | PASS   | 15.1s |
+--------+-------------------------+--------+-------+
```

Each install test copies `dist/<target>/` into the container, installs it with the
distribution's package manager (resolving dependencies from the distro's own repos),
checks the package database (`dpkg -s` / `rpm -q`, or the `nix build` result), then
runs `smoke_test`.

### Lint policy

`lintian` fails on errors (`--fail-on error`); warnings are printed but don't fail.
`rpmlint` uses [`mdp/rpmlint.toml`](mdp/rpmlint.toml), which turns off the spell checker
and filters `no-signature` (signing is a repository concern) and the
`devel-dependency`/`explicit-lib-dependency` checks that meta-packages trip on purpose.
Every other rpmlint error fails the lint.

### Release channels

`mdp publish --channel stable|beta` adds the packages in `dist/` to
`repo/<channel>/` and regenerates the indexes, so a channel accumulates versions over
time. It also writes client config using `--base-url` (default: a `file://` URL for
the repo directory):

```sh
# apt
sudo cp repo/beta/mdp-beta.list /etc/apt/sources.list.d/ && sudo apt-get update
# dnf / yum
sudo cp repo/beta/rpm/rhel/mdp-beta.repo /etc/yum.repos.d/
# zypper
sudo zypper ar repo/beta/rpm/suse/mdp-beta.repo
```

The repositories are unsigned (`[trusted=yes]`, `gpgcheck=0`).

## CI

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs a matrix of the 4 targets
× the 2 example manifests. Each job runs build, lint and install test. The `publish`
job collects the tested .deb/.rpm files and runs `mdp publish`. Pushes to `main` go to
`beta`, `v*` tags go to `stable`, and the repository tree is uploaded as a workflow
artifact (`repo-<channel>`).

## Adding a new distribution

**Same package format** (for example Debian 12 or Fedora):

1. Add a `Target` to `TARGETS` in [`mdp/targets.py`](mdp/targets.py) with a new key,
   the existing `family` (`deb`/`rpm`), the container image, the install command and the
   package query:
   ```python
   "fedora": Target(
       name="fedora", family="rpm", image="fedora:41",
       install="dnf install -y -q ./*.rpm", query="rpm -q {name}",
   ),
   ```
2. Add the new key to dependency maps in manifests where its package names differ.
   String dependencies and `name:` defaults apply automatically.
3. Add the key to the `target` matrix in `.github/workflows/ci.yml`.

The build, lint, test and publish commands pick the new target up from the registry.

**New package format** (for example Arch `.pkg.tar.zst`): write a module with
`build(manifest, target, out_dir) -> Path` like `mdp/deb.py`, register it in `BUILDERS`
in `mdp/cli.py`, add a linter branch to `lint_command` in `mdp/lint.py`, and, if it should
be published, a repo writer in `mdp/publish.py`.

## Layout

```
mdp/
  cli.py          click commands: build, test, lint, publish
  manifest.py     manifest loading/validation, dependency map, profiles
  targets.py      distribution registry
  deb.py          .deb via dpkg-deb
  rpm.py          spec generation + rpmbuild
  nix.py          flake.nix generation
  installtest.py  docker install tests
  lint.py         lintian / rpmlint / nix flake check
  publish.py      apt + yum repos per channel
  rpmlint.toml    rpmlint filters
examples/
  diskwatch/      tool example
  devtools-meta/  meta-package example
```

## License

MIT
