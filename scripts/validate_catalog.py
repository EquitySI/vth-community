"""Validate ``index.json``, every entry folder and, for a pull request, its edits and its author.

    python scripts/validate_catalog.py [--repo DIR] [--main REF] [--base REF] [--author LOGIN]

The rules exist once, in the core (``vector_trading.extensions``): the catalog is read by
``catalog.parse_catalog``, the ids by ``ids``, the entry template by ``entry.check_entry``. This
script adds what only this repository can show (Spec 41 sections 15 and 17):

* **catalog and git:** each package version's commit exists, is reachable from ``--main``
  (default ``origin/main``, else ``main``), and holds ``<folder>/pyproject.toml`` with the line's
  name, version and ``[tool.vth] kind``; each line has its folder in the working tree;
* **entries:** every folder under ``data|execution|broker`` is ``<owner>.<slug>`` (or one of the
  seven legacy folders) and every folder under ``plugins|profiles|datasets`` is
  ``<owner>/<name>/<version>``; no reserved owner (``equitysi`` is the maintainers'); every entry
  passes the entry template (``entry.json``, ``DESCRIPTION.txt``, ``CHANGELOG.md``, a cover and
  2 to 6 screenshots of 1280x720, no SVG, alt text of 10 to 140 characters), except the entries of
  ``PENDING_ENTRIES`` that have no ``entry.json`` yet; no file of an entry folder still holds the
  template's placeholder mark; no file of the repository is over 5 MB (a wheel: 15 MB); pip
  reads no two package names as one;
* **wheels** (``wheels/<id>/<version>/<file>.whl``, PLG-36): each is a wheel of a native package
  of the tree (``[tool.vth] native = true``) for a version of its catalog line, named for that
  package and version, on the stable ABI, at most 15 MB, with only the package's import tree and
  its dist-info (the core's stage rule, scripts/wheels.py); one per platform of a version, the
  two newest versions of an entry at most; the catalog line lists exactly these
  (``build_catalog.py --check``);
* **with ``--base REF``** (a pull request): ``index.json`` keeps every line of the base and
  changes only ``yanked`` (the generator writes everything else, on ``main``); no file of a
  copy-kind version folder that exists at the base is changed or removed; nothing under
  ``wheels/`` changes (the catalog workflow writes it, on ``main``);
* **with ``--author LOGIN``** too: every changed path belongs to the author. A path under
  ``<kind>/<owner>`` (and a line of ``index.json`` of that owner) belongs to the owner, the PR
  author's lower-cased login; a path under ``equitysi`` (the seven legacy folders included) and
  every other path of the repository (``.github/``, ``scripts/``, ``Makefile`` ...) belongs to
  the maintainers, the logins listed in ``.github/MAINTAINERS`` **at the base** (a pull request
  cannot add its author). No GitHub API call, no token.

It runs ``git`` (read-only) and nothing else: no network, no file written. Exit 0 when valid, 1
when not (one line per problem), 2 on a usage error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tomllib
from pathlib import Path
from typing import Any, Final

from build_catalog import (
    COPY_TOPS,
    MANIFEST_OF,
    PACKAGE_TOPS,
    PENDING_ENTRIES,
    ROOT,
    Failed,
    Found,
    Tree,
    WorkTree,
    built_in_profile,
    check_ref,
    discover,
    git,
    line_id,
    parse,
    ref_exists,
)
from vector_trading.errors import ConfigError
from vector_trading.extensions import entry as entries
from vector_trading.extensions import ids
from vector_trading.extensions.catalog import version_key
from vector_trading.extensions.contracts import CATALOG_PATH, FILE_MAX_BYTES
from vector_trading.extensions.rules import PLACEHOLDER_MARK
from wheels import KEEP_VERSIONS, WHEELS_DIR, native, package_of, parse_name, split_path
from wheels import problems as wheel_problems

MAINTAINERS: Final = ".github/MAINTAINERS"
#: Keys of a catalog line a pull request may change: the yank flag (``latest`` follows it).
_FREE_LINE_KEYS: Final = frozenset({"latest"})
_FREE_VERSION_KEYS: Final = frozenset({"yanked"})


# ------------------------------------------------------------------------------- the catalog


def check_catalog(repo: Path, work: Tree, main_ref: str) -> tuple[list[str], dict[str, Any] | None]:
    path = repo / CATALOG_PATH
    if not path.is_file():
        return [f"{CATALOG_PATH} is missing."], None
    text = path.read_text(encoding="utf-8")
    try:
        parse(text, work)
    except ConfigError as exc:
        return [str(exc)], None
    document = json.loads(text)
    out: list[str] = []
    for line in document["plugins"]:
        if line.get("kind", "js") in MANIFEST_OF:
            out.extend(_copy_line(work, line))
        else:
            out.extend(_package_line(repo, work, line, main_ref))
    return out, document


def _copy_line(work: Tree, line: dict[str, Any]) -> list[str]:
    manifest = MANIFEST_OF[line.get("kind", "js")]
    out: list[str] = []
    for version in line["versions"]:
        folder = version.get("folder")
        if folder is not None and work.read(f"{folder}/{manifest}") is None:
            out.append(f"{line_id(line)} {version['version']}: the folder {folder} is missing.")
        market = version.get("built_in")
        if market is not None:
            owner, name = line_id(line).split("/", 1)
            entry = f"profiles/{owner}/{name}"
            if built_in_profile(owner, name) != market:
                out.append(
                    f"{line_id(line)} {version['version']}: built_in {market} is not the core "
                    f"profile {entry} stands for."
                )
            elif work.read(f"{entry}/entry.json") is None:
                out.append(f"{line_id(line)} {version['version']}: {entry}/entry.json is missing.")
    return out


def _package_line(repo: Path, work: Tree, line: dict[str, Any], main_ref: str) -> list[str]:
    key = line_id(line)
    folder = line["folder"]
    out: list[str] = []
    if work.read(f"{folder}/pyproject.toml") is None:
        out.append(f"{key}: the folder {folder} has no pyproject.toml.")
    for wheel in line.get("wheels", []):
        data = work.read(wheel["file"])
        if data is None:
            out.append(f"{key}: the wheel {wheel['file']} is missing.")
        elif len(data) != wheel["bytes"] or hashlib.sha256(data).hexdigest() != wheel["sha256"]:
            out.append(f"{key}: the wheel {wheel['file']} differs from its sha256 and bytes.")
    for version in line["versions"]:
        where = f"{key} {version['version']}"
        commit = version["commit"]
        if git(repo, "cat-file", "-e", f"{commit}^{{commit}}", check=False).returncode != 0:
            out.append(f"{where}: the commit {commit} does not exist in this repository.")
            continue
        reach = git(repo, "merge-base", "--is-ancestor", commit, main_ref, check=False)
        if reach.returncode == 1:
            out.append(f"{where}: the commit {commit} is not reachable from {main_ref}.")
        elif reach.returncode != 0:
            out.append(f"{where}: cannot compare {commit} with {main_ref}.")
        shown = git(repo, "show", f"{commit}:{folder}/pyproject.toml", check=False)
        if shown.returncode != 0:
            out.append(f"{where}: {folder}/pyproject.toml does not exist at {commit}.")
            continue
        try:
            document = tomllib.loads(shown.stdout.decode("utf-8"))
        except (tomllib.TOMLDecodeError, UnicodeDecodeError):
            out.append(f"{where}: {folder}/pyproject.toml at {commit} is not TOML.")
            continue
        project = document.get("project", {})
        tool = document.get("tool", {}).get("vth", {})
        if ids.pip_key(str(project.get("name", ""))) != ids.pip_key(line["name"]):
            out.append(f"{where}: at {commit[:12]} the package is named {project.get('name')!r}.")
        if project.get("version") != version["version"]:
            out.append(
                f"{where}: at {commit[:12]} {folder}/pyproject.toml has version "
                f"{project.get('version')!r}."
            )
        if tool.get("kind") != line["kind"]:
            out.append(f"{where}: at {commit[:12]} [tool.vth] kind is {tool.get('kind')!r}.")
    return out


# ---------------------------------------------------------------------------------- entries


def check_entries(work: Tree) -> list[str]:
    found, stray = discover(work)
    out = [f"{path}: a file outside any entry folder." for path in stray]
    names: list[str] = []
    for item in found:
        out.extend(item.problems)
        out.extend(_reserved(item))
        out.extend(_entry_files(work, item))
        if not item.copy:
            names.append(item.name)
    for first, second in ids.find_collisions(names):
        out.append(f"{first} and {second} collide: pip reads them as one name.")
    mark = PLACEHOLDER_MARK.encode()
    for path in work.paths:
        if path.startswith(f"{WHEELS_DIR}/"):
            continue  # check_wheels: a wheel has its own limit
        data = work.read(path) or b""
        if len(data) > FILE_MAX_BYTES:
            out.append(f"{path}: {len(data)} bytes is over the limit of {FILE_MAX_BYTES} bytes.")
        in_entry = path.split("/", 1)[0] in PACKAGE_TOPS or path.split("/", 1)[0] in COPY_TOPS
        if mark in data and in_entry:
            out.append(
                f"{path}: still holds the template's placeholder ({PLACEHOLDER_MARK}); replace "
                "it with the real content."
            )
    return out


def check_wheels(work: Tree, document: dict[str, Any] | None) -> list[str]:
    """Every file under ``wheels/`` is a prebuilt wheel of a native package's listed version."""
    found, _stray = discover(work)
    packages = {f.id: f for f in found if not f.copy and not f.legacy}
    listed = {line_id(line): line for line in (document or {}).get("plugins", [])}
    out: list[str] = []
    seen: dict[str, set[str]] = {}
    platforms: set[tuple[str, str, str]] = set()
    for path in work.paths:
        if not path.startswith(f"{WHEELS_DIR}/"):
            continue
        parts = split_path(path)
        if parts is None:
            out.append(f"{path}: a file of {WHEELS_DIR}/ is {WHEELS_DIR}/<id>/<version>/<file>.whl.")
            continue
        key, version, file = parts
        item = packages.get(key)
        if item is None or not native(work.text(f"{item.path}/pyproject.toml")):
            out.append(f"{path}: {key} is not a native package of this repository.")
            continue
        line = listed.get(key, {})
        versions = {str(v.get("version")) for v in line.get("versions", [])} or set(item.versions)
        if version not in versions:
            out.append(f"{path}: {key} has no version {version} in {CATALOG_PATH}.")
            continue
        seen.setdefault(key, set()).add(version)
        data = work.read(path) or b""
        for problem in wheel_problems(
            data, file, name=item.name, version=version, package=package_of(key)
        ):
            out.append(f"{path}: {problem}")
        parsed = parse_name(file)
        if parsed is not None:
            if (key, version, parsed.platform) in platforms:
                out.append(f"{path}: a second wheel of {key} {version} for {parsed.platform}.")
            platforms.add((key, version, parsed.platform))
    for key, versions in sorted(seen.items()):
        if len(versions) > KEEP_VERSIONS:
            out.append(
                f"{WHEELS_DIR}/{key}: holds the wheels of {len(versions)} versions; the "
                f"repository keeps the newest {KEEP_VERSIONS}."
            )
    return out


def wheel_edits(changed: list[tuple[str, str]]) -> list[str]:
    """A pull request changes nothing under ``wheels/``: the catalog workflow writes it."""
    return [
        f"{path}: {WHEELS_DIR}/ is written by the catalog workflow only, after the merge ({status})."
        for status, path in changed
        if path.startswith(f"{WHEELS_DIR}/")
    ]


def _reserved(item: Found) -> list[str]:
    """An owner nobody may claim: every reserved name but ``equitysi``, which is checked by
    the author rule (only maintainers)."""
    if item.owner in ids.RESERVED_OWNERS and item.owner != ids.MAINTAINER_OWNER:
        return [f"{item.path}: owner {item.owner!r} is reserved."]
    return []


def _entry_files(work: Tree, item: Found) -> list[str]:
    files = work.under(item.path)
    if "entry.json" not in files and item.id in PENDING_ENTRIES:
        return []
    try:
        entries.check_entry(
            item.kind, files, item.versions, built_in=item.built_in is not None, base=item.path
        )
    except ConfigError as exc:
        return [f"{item.path}: {exc}"]
    return []


# ------------------------------------------------------------------------------ pull request


def _lines(document: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    return {
        line_id(line): line
        for line in (document or {}).get("plugins", [])
        if isinstance(line, dict)
    }


def _derived(line: dict[str, Any]) -> dict[str, Any]:
    """The line with the fields a line written before the namespace leaves out filled in
    (``id``, ``owner``, ``slug``, ``tier``), so that writing them is not an edit."""
    out = dict(line)
    key = line_id(line)
    copy_kind = line.get("kind", "js") in MANIFEST_OF
    out["id"] = key
    out.setdefault("owner", ids.MAINTAINER_OWNER)
    if not copy_kind:
        out.setdefault("slug", key.split(".", 1)[1])
    out.setdefault("tier", entries.tier_of(out["owner"]))
    return out


def catalog_edits(base: dict[str, Any] | None, head: dict[str, Any] | None) -> list[str]:
    """A pull request changes ``index.json`` only to flip ``yanked``: every other change is the
    generator's, on ``main``."""
    if base is None:
        return []
    out: list[str] = []
    for key in ("revision", "generated_at"):
        if key in base and base.get(key) != (head or {}).get(key):
            out.append(f"{CATALOG_PATH}: {key} was edited; only the catalog workflow writes it.")
    old_lines, new_lines = _lines(base), _lines(head)
    for key, old in old_lines.items():
        new = new_lines.get(key)
        if new is None:
            out.append(f"{key} was removed from {CATALOG_PATH}; an entry is yanked, never deleted.")
            continue
        old, new = _derived(old), _derived(new)
        for field in sorted((set(old) | set(new)) - {"versions"} - _FREE_LINE_KEYS):
            if old.get(field) != new.get(field):
                out.append(f"{key}: {field} was edited; only the catalog workflow writes it.")
        new_versions = {str(v.get("version")): v for v in new.get("versions", [])}
        for version in old.get("versions", []):
            number = str(version.get("version"))
            current = new_versions.pop(number, None)
            if current is None:
                out.append(f"{key} {number} was removed; a version is yanked, never deleted.")
                continue
            for field in sorted((set(version) | set(current)) - _FREE_VERSION_KEYS):
                if version.get(field) != current.get(field):
                    out.append(f"{key} {number}: {field} was edited; a released line never is.")
        for number in sorted(new_versions):
            out.append(f"{key} {number}: a line was added; only the catalog workflow adds one.")
    for key in sorted(set(new_lines) - set(old_lines)):
        out.append(f"{key}: a line was added; only the catalog workflow adds one.")
    return out


def changed_paths(repo: Path, base: str) -> list[tuple[str, str]]:
    """``(status, path)`` of every path the branch changes since its merge base with ``base``
    (renames as a delete and an add)."""
    merge_base = git(repo, "merge-base", base, "HEAD").stdout.decode().strip()
    listed = git(repo, "diff", "--name-status", "--no-renames", "-z", merge_base, "HEAD").stdout
    parts = [p.decode("utf-8", "surrogateescape") for p in listed.split(b"\0") if p]
    return [(parts[n], parts[n + 1]) for n in range(0, len(parts) - 1, 2)]


def released_edits(base_tree: Tree, changed: list[tuple[str, str]]) -> list[str]:
    """No file of a copy-kind version folder (``<major.minor.patch>``) that exists at the base
    changes; the entry's other folders (``assets/``, ``tests/``) may."""

    def version_folder(path: str) -> str | None:
        parts = path.split("/")
        if parts[0] not in COPY_TOPS or len(parts) < 5:
            return None
        try:
            version_key(parts[3])
        except ConfigError:
            return None
        return "/".join(parts[:4])

    released = {folder for folder in map(version_folder, base_tree.paths) if folder}
    out: list[str] = []
    for status, path in changed:
        folder = version_folder(path)
        if folder in released:
            out.append(
                f"{path}: the version folder {folder} is released and never changes "
                f"({status}); add a new version folder instead."
            )
    return out


def owner_of(path: str) -> str:
    """The owner of a changed path: the ``<owner>`` of an entry folder, ``equitysi`` for the
    legacy folders and for every path outside the entry folders."""
    parts = path.split("/")
    if parts[0] in COPY_TOPS and len(parts) >= 3:
        return parts[1]
    if parts[0] in PACKAGE_TOPS and len(parts) >= 3:
        folder = "/".join(parts[:2])
        if any(p.folder == folder for p in ids.LEGACY.values()):
            return ids.MAINTAINER_OWNER
        owner, dot, _slug = parts[1].partition(".")
        return owner if dot else ids.MAINTAINER_OWNER
    return ids.MAINTAINER_OWNER


def maintainers(repo: Path, base: str, work: Tree) -> set[str]:
    """The logins of ``.github/MAINTAINERS`` at the base; the working tree's only when the base
    has no such file (the pull request that adds it)."""
    shown = git(repo, "show", f"{base}:{MAINTAINERS}", check=False)
    data = shown.stdout if shown.returncode == 0 else (work.read(MAINTAINERS) or b"")
    logins = set()
    for raw in data.decode("utf-8", "replace").splitlines():
        line = raw.split("#", 1)[0].strip().lower()
        if line:
            logins.add(line)
    return logins


def authorship(
    author: str,
    changed: list[tuple[str, str]],
    base_doc: dict[str, Any] | None,
    head_doc: dict[str, Any] | None,
    allowed: set[str],
) -> list[str]:
    login = author.strip().lower()
    owners: dict[str, list[str]] = {}
    for _status, path in changed:
        if path == CATALOG_PATH:
            continue
        owners.setdefault(owner_of(path), []).append(path)
    old_lines, new_lines = _lines(base_doc), _lines(head_doc)
    for key in sorted(set(old_lines) | set(new_lines)):
        if old_lines.get(key) != new_lines.get(key):
            line = new_lines.get(key) or old_lines[key]
            owners.setdefault(_derived(line)["owner"], []).append(f"{CATALOG_PATH} ({key})")
    out: list[str] = []
    for owner, paths in sorted(owners.items()):
        example = paths[0] + (f" and {len(paths) - 1} more" if len(paths) > 1 else "")
        if owner == ids.MAINTAINER_OWNER:
            if login not in allowed:
                out.append(
                    f"{example}: belongs to the maintainers ({MAINTAINERS}); {author} is not "
                    "one of them."
                )
            continue
        try:
            ids.check_owner(owner)
        except ConfigError as exc:
            out.append(f"{example}: {exc}")
            continue
        if owner != login:
            out.append(
                f"{example}: belongs to the owner {owner}; the pull request's author is "
                f"{author}. Publish under your own login."
            )
    return out


def _base_catalog(repo: Path, base: str) -> dict[str, Any] | None:
    shown = git(repo, "show", f"{base}:{CATALOG_PATH}", check=False)
    if shown.returncode != 0:
        return None
    try:
        document = json.loads(shown.stdout.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise Failed(f"the catalog at {base} is not valid JSON ({exc}).") from exc
    return document if isinstance(document, dict) else None


# ------------------------------------------------------------------------------------ main


def validate(repo: Path, main_ref: str, base: str | None, author: str | None) -> list[str]:
    if git(repo, "rev-parse", "--git-dir", check=False).returncode != 0:
        raise Failed(f"{repo} is not a git repository.")
    if not ref_exists(repo, main_ref):
        raise Failed(f"the ref {main_ref} does not exist; fetch main first.")
    work = WorkTree(repo)
    out, head_doc = check_catalog(repo, work, main_ref)
    out.extend(check_entries(work))
    out.extend(check_wheels(work, head_doc))
    if base is not None:
        if not ref_exists(repo, base):
            raise Failed(f"the ref {base} does not exist; fetch it first.")
        base_doc = _base_catalog(repo, base)
        out.extend(catalog_edits(base_doc, head_doc))
        changed = changed_paths(repo, base)
        out.extend(released_edits(Tree(repo, base), changed))
        out.extend(wheel_edits(changed))
        if author is not None:
            allowed = maintainers(repo, base, work)
            out.extend(authorship(author, changed, base_doc, head_doc, allowed))
    return out


def _default_main(repo: Path) -> str:
    for ref in ("origin/main", "main"):
        if ref_exists(repo, ref):
            return ref
    raise Failed("neither origin/main nor main exists; fetch main first.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="validate_catalog.py",
        description="Validate index.json, the entry folders and a pull request's edits.",
    )
    parser.add_argument("--repo", type=Path, default=ROOT, help="The repository (default: here).")
    parser.add_argument("--main", help="The ref every catalog commit is reachable from.")
    parser.add_argument("--base", help="The pull request's base: check its edits.")
    parser.add_argument("--author", help="The pull request's author (with --base).")
    args = parser.parse_args(argv)
    if args.author is not None and args.base is None:
        parser.error("--author needs --base.")
    repo = args.repo.resolve()
    try:
        main_ref = check_ref(args.main) if args.main else _default_main(repo)
        base = check_ref(args.base) if args.base else None
        problems = validate(repo, main_ref, base, args.author)
    except Failed as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    for problem in problems:
        sys.stdout.write(f"{problem}\n")
    if problems:
        sys.stdout.write(f"{len(problems)} problems.\n")
        return 1
    sys.stdout.write(f"{CATALOG_PATH} and every entry are valid.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
