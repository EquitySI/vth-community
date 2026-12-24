"""Build an entry the way `vth plugins install` will: `make build` runs this.

    python scripts/build_entry.py --type dataset --entry dataset/<owner>/<name>   # one entry
    python scripts/build_entry.py --all                                          # every entry

Every version of a package (a connector, a dataset source, an execution algorithm, the legacy
packages included) is installed from its source, `pyproject.toml` and what it names, with
`pip install --no-deps --target <stage>`, the installer's own command (setuptools alone: no kind
ships compiled code, Spec 41 section 17.7); then the core's public stage check
(`vector_trading.services.plugin_stage.check_stage`, the installer's two checks) judges the stage:
it holds the package's one dist-info and its one import package and nothing else, and a new
Python process loads every entry point of the kind from it. A copy kind (page, profile, dataset
recipe) has no artifact: every version's manifest must parse; a built-in profile's profile is the
core's, loaded by the core. Nothing is written to the repository.

Exit 0 when every build passed, 1 when one did not, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Final

from check_entry import one
from entries import (
    BUILD_FOLDERS,
    KINDS,
    ROOT,
    Entry,
    both_layouts,
    built_in,
    every_entry,
    is_package,
    package_source,
    stage,
    versions,
)
from vector_trading.errors import ConfigError
from vector_trading.extensions import check
from vector_trading.extensions.contracts import FORMER_KINDS
from vector_trading.services.plugin_stage import check_stage

_PIP_TIMEOUT: Final = 900


def build_package(folder: Path, scratch: Path) -> list[str]:
    """What stops the package in ``folder`` from installing, or nothing. pip builds a copy, so
    the build writes nothing into the repository."""
    project = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
    name = str(project.get("project", {}).get("name", ""))
    kind = str(project.get("tool", {}).get("vth", {}).get("kind"))
    source = scratch / f"source-{name}"
    shutil.copytree(folder, source, ignore=shutil.ignore_patterns(*BUILD_FOLDERS, "*.egg-info"))
    target = scratch / f"stage-{name}"
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-deps",
            "--no-input",
            "--disable-pip-version-check",
            "--target",
            str(target),
            str(source),
        ],
        capture_output=True,
        text=True,
        timeout=_PIP_TIMEOUT,
    )
    if done.returncode != 0:
        return [
            "pip could not build it:\n    " + "\n    ".join(done.stderr.strip().splitlines()[-20:])
        ]
    try:
        report = check_stage(name, target, kind=kind)
    except ConfigError as exc:
        return [f"[tool.vth].{exc}"]
    return [] if report.ok else [f"the installer's stage check refuses it: {report.error}"]


def build_copy(entry: Entry, folder: Path, root: Path = ROOT) -> list[str]:
    """What stops a copy kind's versions from parsing, or nothing. A built-in profile's one
    version is the core's own profile, read by the core's loader."""
    market = built_in(entry, root)
    if market is not None:
        from vector_trading.services.profiles import BUILTIN_DIR, parse_profile

        try:
            parse_profile((BUILTIN_DIR / f"{market}.yaml").read_text(encoding="utf-8"))
        except Exception as exc:  # the core's loader names every problem in its message
            return [f"the core's built-in profile {market} does not load: {exc}"[:500]]
        return []
    try:
        report = check.run(entry.kind, folder, static=True, only="manifest")
    except ConfigError as exc:
        return [str(exc)]
    return [found.text() for found in report.failed]


def build_one(entry: Entry, root: Path, scratch: Path) -> tuple[list[str], list[str]]:
    """``(failures, notes)`` of building one entry: every version of a package, one by one."""
    mixed = both_layouts(root / entry.path)
    if mixed is not None:
        return [mixed], []
    if not is_package(entry, root / entry.path):
        return build_copy(entry, stage(entry, root, scratch), root), []
    found = versions(root / entry.path)
    if not found:
        return ["no package: pyproject.toml beside src/ and a `changelog` note are needed."], []
    failed: list[str] = []
    for version in found:
        problems = build_package(package_source(root / entry.path, version), scratch / version)
        failed += [f"{version}: {p}" for p in problems]
    return failed, [f"installed and loaded: {', '.join(found)}"] if not failed else []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--entry", help="One entry folder (with --type).")
    which.add_argument("--all", action="store_true", help="Every entry and every template.")
    parser.add_argument("--type", choices=(*KINDS, *FORMER_KINDS), dest="type_")
    parser.add_argument("--repo", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    root: Path = args.repo.resolve()
    try:
        if args.entry is not None:
            if args.type_ is None:
                raise ConfigError("--entry needs --type.")
            targets = [one(root, args.type_, args.entry)]
        else:
            targets = every_entry(root)
    except ConfigError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    failures = 0
    with tempfile.TemporaryDirectory(prefix="vth-community-build-") as scratch:
        for entry in targets:
            failed, notes = build_one(entry, root, Path(scratch))
            sys.stdout.write(f"{'FAIL' if failed else 'ok':4} {entry.path} ({entry.kind})\n")
            for line in [*failed, *notes]:
                sys.stdout.write(f"     {line}\n")
            failures += bool(failed)
    sys.stdout.write(f"{len(targets)} built, {failures} failed.\n")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
