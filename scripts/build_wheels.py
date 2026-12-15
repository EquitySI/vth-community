"""The wheel steps of the catalog workflow (``.github/workflows/catalog.yml``, PLG-36).

    python scripts/build_wheels.py plan [--ref REF]            # what to build, as JSON
    python scripts/build_wheels.py place --dist DIR [--ref REF] # built wheels into wheels/
    python scripts/build_wheels.py prune                        # keep two versions per entry

On a push to ``main`` the workflow:

1. ``plan``: every native package (``[tool.vth] native = true``, not a template) whose current
   version has a catalog line (the one the generator writes at ``REF``) and no wheel under
   ``wheels/<id>/<version>/`` yet: ``[{id, name, path, version, commit, rust}]``. The wheels are
   built from ``commit``, the commit the catalog line installs, so the wheel and the source a
   person reviews are the same code.
2. builds the wheels on GitHub-hosted runners (cibuildwheel, one job per entry and platform).
3. ``place``: copies each built wheel to ``wheels/<id>/<version>/<file>.whl`` after the checks of
   scripts/wheels.py (name, version, stable ABI, at most 15 MB, the core's stage rule on the file
   list) and refuses a wheel the plan did not ask for or a second one for a platform. Nothing is
   placed when one is refused.
4. ``prune``: removes every version folder of ``wheels/<id>/`` but the newest two.
5. commits ``wheels/``, then runs scripts/build_catalog.py, which lists them in the line.

It runs ``git`` (read-only) and nothing else: no network. Exit 0 ok, 1 a wheel is refused, 2 usage.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from build_catalog import (
    ROOT,
    Failed,
    Tree,
    check_ref,
    discover,
    first_commit_of,
    generate,
    line_id,
    read_catalog,
)
from vector_trading.errors import ConfigError
from vector_trading.extensions.manifest import parse_package_manifest
from wheels import WHEELS_DIR, dist_of, native, newest, package_of, parse_name, problems


def plan(repo: Path, ref: str) -> list[dict[str, Any]]:
    """The native package versions of ``ref`` that have a catalog line and no wheel yet."""
    tree = Tree(repo, check_ref(ref))
    missing: list[str] = []
    document = generate(tree, read_catalog(repo), first_commit_of(repo, ref), missing)
    lines = {line_id(line): line for line in document["plugins"]}
    found, _stray = discover(tree)
    out: list[dict[str, Any]] = []
    for item in found:
        text = tree.text(f"{item.path}/pyproject.toml")
        if item.copy or item.legacy or not item.versions or not native(text):
            continue
        version = item.versions[-1]
        released = {str(v["version"]): v for v in lines.get(item.id, {}).get("versions", [])}
        line = released.get(version)
        if line is None or line.get("yanked") or "commit" not in line:
            continue
        if any(p.startswith(f"{WHEELS_DIR}/{item.id}/{version}/") for p in tree.paths):
            continue
        languages = parse_package_manifest(text or "").languages
        out.append(
            {
                "id": item.id,
                "name": item.name,
                "path": item.path,
                "version": version,
                "commit": line["commit"],
                "rust": "rust" in languages,
            }
        )
    return out


def place(repo: Path, ref: str, dist: Path) -> list[str]:
    """Copy the wheels under ``dist`` into ``wheels/`` (step 3); the problems, nothing placed
    when there is one."""
    wanted = {(dist_of(i["name"]), i["version"]): i for i in plan(repo, ref)}
    moves: dict[Path, Path] = {}
    out: list[str] = []
    platforms: set[tuple[str, str, str]] = set()
    for wheel in sorted(dist.rglob("*.whl")):
        parsed = parse_name(wheel.name)
        item = None if parsed is None else wanted.get((parsed.dist.lower(), parsed.version))
        if parsed is None or item is None:
            out.append(f"{wheel.name}: the plan asked for no such wheel.")
            continue
        data = wheel.read_bytes()
        found = problems(
            data, wheel.name, name=item["name"], version=item["version"],
            package=package_of(item["id"]),
        )  # fmt: skip
        out.extend(found)
        key = (item["id"], item["version"], parsed.platform)
        if key in platforms:
            out.append(f"{wheel.name}: a second wheel of {item['id']} for {parsed.platform}.")
        platforms.add(key)
        target = repo / WHEELS_DIR / item["id"] / item["version"] / wheel.name
        if target.exists():
            out.append(f"{wheel.name}: {target.relative_to(repo)} already exists.")
        moves[wheel] = target
    if out:
        return out
    for source, target in moves.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    return []


def prune(repo: Path) -> list[str]:
    """Remove every version folder of ``wheels/<id>/`` but the newest two (step 4); the folders
    removed, as repository paths."""
    removed: list[str] = []
    base = repo / WHEELS_DIR
    for folder in sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else ():
        versions = {p.name for p in folder.iterdir() if p.is_dir()}
        try:
            keep = set(newest(versions))
        except ConfigError:
            continue  # a folder that is no version: the validator names it
        for version in sorted(versions - keep):
            shutil.rmtree(folder / version)
            removed.append(f"{WHEELS_DIR}/{folder.name}/{version}")
    return removed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", type=Path, default=ROOT)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "place"):
        command = commands.add_parser(name)
        command.add_argument("--ref", default="HEAD")
        if name == "place":
            command.add_argument("--dist", type=Path, required=True)
    commands.add_parser("prune")
    args = parser.parse_args(argv)
    repo = args.repo.resolve()
    try:
        if args.command == "plan":
            sys.stdout.write(json.dumps(plan(repo, args.ref)) + "\n")
            return 0
        if args.command == "place":
            found = place(repo, args.ref, args.dist)
            for problem in found:
                sys.stdout.write(f"{problem}\n")
            return 1 if found else 0
        for path in prune(repo):
            sys.stdout.write(f"removed {path}\n")
        return 0
    except (Failed, ConfigError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2


if __name__ == "__main__":
    sys.exit(main())
