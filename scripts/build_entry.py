"""Build an entry the way `vth plugins install` will: `make build` runs this.

    python scripts/build_entry.py --type data --entry data/<owner>.<slug>   # one entry
    python scripts/build_entry.py --all                                       # every entry

A package (execution, data, broker) is installed with `pip install --no-deps --target <stage>`,
the installer's own command; the stage must hold its one dist-info and the one top-level package
its entry points name, and nothing else; then a new Python process loads every entry point from
the stage, with the installer's own check (vector_trading.services.plugin_check). A copy kind
(plugin, profile, dataset) has no artifact: every version's manifest must parse. Nothing is
written to the repository. A legacy package keeps its own build (`make -C <folder> check`).

Exit 0 when every build passed, 1 when one did not, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Final

from build_catalog import ROOT
from check_entry import _one
from entries import PACKAGES, TOP, Entry, every_entry, stage
from vector_trading.errors import ConfigError
from vector_trading.extensions import check
from vector_trading.services import plugin_check
from vector_trading.services.plugin_sources import _normalize

#: The entry-point group of each manifest kind (`[tool.vth].kind`).
GROUP: Final = {kind: group for group, kind in plugin_check.GROUP_KIND.items()}
KIND: Final = plugin_check.MANIFEST_KIND
_PIP_TIMEOUT: Final = 900


def build_package(folder: Path, scratch: Path) -> list[str]:
    """What stops the package in ``folder`` from installing, or nothing."""
    project = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
    name = _normalize(str(project.get("project", {}).get("name", "")))
    kind = project.get("tool", {}).get("vth", {}).get("kind")
    if kind not in KIND:
        return [f"[tool.vth].kind must be one of {', '.join(KIND)}; found {kind!r}."]
    group = GROUP[KIND[kind]]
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
            str(folder),
        ],
        capture_output=True,
        text=True,
        timeout=_PIP_TIMEOUT,
    )
    if done.returncode != 0:
        return [
            "pip could not build it:\n    " + "\n    ".join(done.stderr.strip().splitlines()[-20:])
        ]
    problem, version, _package = plugin_check._folder_stage_problem(name, group, target)
    if problem is not None:
        return [problem]
    report = plugin_check._check(name, target, group)[name]
    if report["status"] != "ok":
        return [f"the installer's check finds it {report['status']}: {report['error']}"]
    if report["version"] != version:
        return [f"the check loaded {report['version']}, not the staged {version}."]
    return []


def build_copy(entry: Entry, folder: Path) -> list[str]:
    """What stops a copy kind's versions from parsing, or nothing."""
    try:
        report = check.run(entry.type, folder, static=True, only="manifest")
    except ConfigError as exc:
        return [str(exc)]
    return [found.text() for found in report.failed]


def build_one(entry: Entry, root: Path, scratch: Path) -> tuple[list[str], list[str]]:
    """``(failures, notes)`` of building one entry."""
    if entry.legacy:
        return [], [f"a legacy package: `make -C {entry.path} check` builds and tests it."]
    folder = stage(entry, root, scratch)
    if entry.type in PACKAGES:
        return build_package(folder, scratch), []
    return build_copy(entry, folder), []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--entry", help="One entry folder (with --type).")
    which.add_argument("--all", action="store_true", help="Every entry and every template.")
    parser.add_argument("--type", choices=tuple(TOP), dest="type_")
    parser.add_argument("--repo", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    root: Path = args.repo.resolve()
    try:
        if args.entry is not None:
            if args.type_ is None:
                raise ConfigError("--entry needs --type.")
            targets = [_one(root, args.type_, args.entry)]
        else:
            targets = every_entry(root)
    except ConfigError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    failures = 0
    with tempfile.TemporaryDirectory(prefix="vth-community-build-") as scratch:
        for entry in targets:
            failed, notes = build_one(entry, root, Path(scratch))
            sys.stdout.write(f"{'FAIL' if failed else 'ok':4} {entry.path} ({entry.type})\n")
            for line in [*failed, *notes]:
                sys.stdout.write(f"     {line}\n")
            failures += bool(failed)
    sys.stdout.write(f"{len(targets)} built, {failures} failed.\n")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
