"""Validate ``index.json``, every entry folder and, for a pull request, its edits and its author.

    python scripts/validate_catalog.py [--repo DIR] [--main REF] [--base REF] [--author LOGIN]
                                       [--v1 REF]

The rules exist once, in the core (``vector_trading.extensions``): the catalog is read by
``catalog.parse_catalog``, the ids by ``ids``, the listing by ``entry.check_entry``. This script
adds what only this repository can show (Spec 41 sections 15 and 17):

* **catalog and git** (``vth.plugin.catalog.v2``): every version's folder is in the working tree
  with its manifest; a package version's commit exists, is reachable from ``--main`` (default
  ``origin/main``, else ``main``) and holds ``<folder>/pyproject.toml`` with the line's package
  name, version and kind; a built-in profile names the core profile its entry stands for;
* **the version 1 compatibility check**, when ``index.json`` is still ``vth.plugin.catalog.v1``
  (before the catalog workflow converts it), or for the catalog of ``--v1 REF``: the core parses
  it with each page folder read at its new place; every line has its entry folder, or names what
  replaced it (``REPLACED``); every copy version's folder exists and holds, byte for byte, what
  its version 1 folder held at ``--main`` (``REF`` with ``--v1``) while that folder exists there;
  every package version's commit holds its ``pyproject.toml`` with that name, version and kind,
  and its new version folder holds the same name and version; and the generator converts it to a
  version 2 catalog the core parses;
* **entries:** every folder under the five kinds is ``<kind>/<owner>/<name>`` with a version
  folder (or a built-in profile), no reserved owner (``equitysi`` is the maintainers'), its
  ``README.md`` listing passes the entry template, no file of an entry still holds the template's
  placeholder mark, no file is over 5 MB, and pip reads no two package names as one;
* **with ``--base REF``** (a pull request): ``index.json`` keeps its schema and every line of the
  base and changes only ``yanked`` (the generator writes everything else, on ``main``); no file of
  a version folder that exists at the base changes or is removed, except a version 1 folder moved
  unchanged to its version 2 place;
* **with ``--author LOGIN``** too: every changed path belongs to the author. A path under
  ``<kind>/<owner>`` (and a line of ``index.json`` of that owner) belongs to that owner; a path
  under ``equitysi`` (the legacy folders included) and every other path of the repository
  (``.github/``, ``scripts/``, ``Makefile`` ...) belongs to the maintainers, the logins of
  ``.github/MAINTAINERS`` **at the base** (a pull request cannot add its author). No GitHub API
  call, no token.

It runs ``git`` (read-only) and nothing else: no network, no file written. Exit 0 when valid, 1
when not (one line per problem), 2 on a usage error.
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from build_catalog import (
    REPLACED,
    discover,
    dumps,
    generate,
    is_v1,
    line_key,
    parse,
    show_key,
    stamp,
)
from entries import (
    COPY_MANIFEST,
    KINDS,
    LISTING,
    PROJECT,
    ROOT,
    V1_TOPS,
    Failed,
    Tree,
    WorkTree,
    built_in_profile,
    check_ref,
    git,
    is_version,
    ref_exists,
    v1_id,
    v1_identity,
)
from vector_trading.errors import ConfigError
from vector_trading.extensions import entry as entries
from vector_trading.extensions import ids
from vector_trading.extensions.contracts import (
    CATALOG_PATH,
    FILE_MAX_BYTES,
    V1_KIND_OF,
    plugin_kind,
)
from vector_trading.extensions.rules import PLACEHOLDER_MARK

MAINTAINERS: Final = ".github/MAINTAINERS"
#: Keys of a catalog line a pull request may change: the yank flag (``latest`` follows it).
_FREE_LINE_KEYS: Final = frozenset({"latest"})
_FREE_VERSION_KEYS: Final = frozenset({"yanked"})
#: The top folders of the version 1 copy kinds.
_V1_COPY_TOPS: Final = ("plugins", "profiles", "datasets")
_PLACEHOLDER_COMMIT: Final = "0" * 40


# ------------------------------------------------------------------------------- the catalog


def check_catalog(repo: Path, work: Tree, main_ref: str) -> tuple[list[str], dict[str, Any] | None]:
    path = repo / CATALOG_PATH
    if not path.is_file():
        return [f"{CATALOG_PATH} is missing."], None
    text = path.read_text(encoding="utf-8")
    try:
        document = json.loads(text)
    except ValueError as exc:
        return [f"{CATALOG_PATH} is not valid JSON ({exc})."], None
    if not isinstance(document, dict):
        return [f"{CATALOG_PATH} must be a JSON object."], None
    if is_v1(document):
        return check_v1(repo, document, text, Tree(repo, main_ref), work, main_ref), document
    try:
        parse(text, work)
    except ConfigError as exc:
        return [str(exc)], None
    out: list[str] = []
    for line in document["entries"]:
        out.extend(_line(repo, work, line, main_ref))
    return out, document


def _commit(
    repo: Path, where: str, commit: str, main_ref: str, path: str
) -> tuple[list[str], dict[str, Any] | None]:
    """The problems of a package commit, and the ``pyproject.toml`` at ``path`` it holds."""
    if git(repo, "cat-file", "-e", f"{commit}^{{commit}}", check=False).returncode != 0:
        return [f"{where}: the commit {commit} does not exist in this repository."], None
    out: list[str] = []
    reach = git(repo, "merge-base", "--is-ancestor", commit, main_ref, check=False)
    if reach.returncode == 1:
        out.append(f"{where}: the commit {commit} is not reachable from {main_ref}.")
    elif reach.returncode != 0:
        out.append(f"{where}: cannot compare {commit} with {main_ref}.")
    shown = git(repo, "show", f"{commit}:{path}", check=False)
    if shown.returncode != 0:
        return [*out, f"{where}: {path} does not exist at {commit}."], None
    try:
        document = tomllib.loads(shown.stdout.decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError):
        return [*out, f"{where}: {path} at {commit} is not TOML."], None
    return out, document


def _project_problems(
    where: str, document: dict[str, Any], name: str, version: str, kind: str, at: str
) -> list[str]:
    """What the ``pyproject.toml`` ``document`` says that the line does not."""
    project = document.get("project", {})
    tool = document.get("tool", {}).get("vth", {})
    out: list[str] = []
    if ids.pip_key(str(project.get("name", ""))) != ids.pip_key(name):
        out.append(f"{where}: {at} the package is named {project.get('name')!r}.")
    if project.get("version") != version:
        out.append(f"{where}: {at} pyproject.toml has version {project.get('version')!r}.")
    try:
        same = plugin_kind(str(tool.get("kind"))) == plugin_kind(kind)
    except ConfigError:
        same = False
    if not same:
        out.append(f"{where}: {at} [tool.vth] kind is {tool.get('kind')!r}.")
    return out


def _line(repo: Path, work: Tree, line: dict[str, Any], main_ref: str) -> list[str]:
    key = line_key(line)
    entry = show_key(key)
    out: list[str] = []
    for version in line["versions"]:
        number = str(version["version"])
        where = f"{entry} {number}"
        market = version.get("built_in")
        if market is not None:
            if built_in_profile(key[1], key[2]) != market:
                out.append(
                    f"{where}: built_in {market} is not the core profile {entry} stands for."
                )
            elif work.read(f"{entry}/{LISTING}") is None:
                out.append(f"{where}: {entry}/{LISTING} is missing.")
            continue
        folder = version["folder"]
        commit = version.get("commit")
        if commit is None:
            manifest = COPY_MANIFEST[key[0]]
            if work.read(f"{folder}/{manifest}") is None:
                out.append(f"{where}: the folder {folder} is missing.")
            continue
        if work.read(f"{folder}/{PROJECT}") is None:
            out.append(f"{where}: the folder {folder} has no {PROJECT}.")
        problems, document = _commit(repo, where, commit, main_ref, f"{folder}/{PROJECT}")
        out.extend(problems)
        if document is not None:
            at = f"at {commit[:12]}"
            out.extend(_project_problems(where, document, line["package"], number, key[0], at))
    return out


# ------------------------------------------------------------- the version 1 compatibility check


def v2_folder(folder: str) -> str:
    """The version 2 place of a version 1 copy version folder: ``plugins/<owner>/<name>/<v>`` is
    ``page/<owner>/<name>/<v>`` (``plugins/<name>/<v>``, a line with no owner, is
    ``equitysi``'s)."""
    parts = folder.split("/")
    kind = V1_KIND_OF[V1_TOPS[parts[0]]]  # type: ignore[index]
    if len(parts) == 3:
        parts.insert(1, ids.MAINTAINER_OWNER)
    return "/".join([kind, *parts[1:]])


def check_v1(
    repo: Path, document: dict[str, Any], text: str, v1_tree: Tree, work: Tree, main_ref: str
) -> list[str]:
    """The version 1 catalog ``document`` against the version 2 working tree; ``v1_tree`` is the
    tree it was written for (its version 1 folders)."""
    out: list[str] = []
    try:
        parse(text, work, folder_of=v2_folder)
    except ConfigError as exc:
        out.append(f"the version 1 catalog, its pages read at their new place: {exc}")
    found = {f.key: f for f in discover(work)[0]}
    for line in document.get("plugins", []):
        line_id = v1_id(line)
        key = v1_identity(line)
        replaced = REPLACED.get(line_id)
        if replaced is not None and tuple(replaced[0].split("/")) not in found:
            out.append(f"{line_id}: {replaced[0]}, which replaces it, is missing.")
        if replaced is None and key not in found:
            out.append(f"{line_id}: the version 1 line has no entry folder {show_key(key)}.")
            continue
        package = line.get("kind", "js") in ("source", "execution", "connector")
        for version in line.get("versions", []):
            number = str(version.get("version"))
            where = f"{line_id} {number}"
            if package:
                out.extend(_v1_package(repo, work, line, number, version, main_ref, replaced))
            elif version.get("folder") is not None:
                old, new = version["folder"], v2_folder(version["folder"])
                held, holds = v1_tree.under(old), work.under(new)
                if not holds:
                    out.append(f"{where}: {new} is missing.")
                elif held and held != holds:
                    out.append(f"{where}: {new} does not hold what {old} held at {v1_tree.ref}.")
            elif found[key].built_in != version.get("built_in"):
                out.append(
                    f"{where}: {show_key(key)} is not the built-in {version.get('built_in')}."
                )
    if not out:
        out.extend(_converts(document, work))
    return out


def _v1_package(
    repo: Path,
    work: Tree,
    line: dict[str, Any],
    number: str,
    version: dict[str, Any],
    main_ref: str,
    replaced: tuple[str, str] | None,
) -> list[str]:
    where = f"{v1_id(line)} {number}"
    folder = line["folder"]
    problems, document = _commit(repo, where, version["commit"], main_ref, f"{folder}/{PROJECT}")
    if document is not None:
        at = f"at {version['commit'][:12]} {folder}:"
        problems += _project_problems(where, document, line["name"], number, line["kind"], at)
    if replaced is not None:
        return problems
    kind, owner, name = v1_identity(line)
    path = f"{kind}/{owner}/{name}/{number}/{PROJECT}"
    try:
        moved = tomllib.loads(work.text(path) or "")
    except tomllib.TOMLDecodeError:
        moved = {}
    if not moved:
        return [*problems, f"{where}: {path} is missing."]
    return problems + _project_problems(where, moved, line["name"], number, line["kind"], "in")


def _converts(document: dict[str, Any], work: Tree) -> list[str]:
    """The generator converts the version 1 catalog over the working tree and the core parses
    the result (a package version's commit is a placeholder: it exists after the merge)."""
    missing: list[str] = []
    try:
        converted = generate(work, document, lambda _f, _v: _PLACEHOLDER_COMMIT, missing)
        parse(dumps(stamp(converted, document, datetime.now(UTC))), work)
    except (Failed, ConfigError) as exc:
        return [f"the version 1 catalog does not convert to version 2: {exc}"]
    return [f"the version 1 catalog does not convert to version 2: {m}" for m in missing]


# ---------------------------------------------------------------------------------- entries


def check_entries(work: Tree) -> list[str]:
    found, stray = discover(work)
    out = [f"{path}: a file outside any entry folder <kind>/<owner>/<name>/." for path in stray]
    names: list[str] = []
    for item in found:
        out.extend(item.problems)
        out.extend(_reserved(item))
        if not item.problems:
            out.extend(_entry_files(work, item))
        if item.package:
            names.append(item.package)
    for first, second in ids.find_collisions(names):
        out.append(f"{first} and {second} collide: pip reads them as one name.")
    mark = PLACEHOLDER_MARK.encode()
    for path in work.paths:
        data = work.read(path) or b""
        if len(data) > FILE_MAX_BYTES:
            out.append(f"{path}: {len(data)} bytes is over the limit of {FILE_MAX_BYTES} bytes.")
        if mark in data and path.split("/", 1)[0] in KINDS:
            out.append(
                f"{path}: still holds the template's placeholder ({PLACEHOLDER_MARK}); replace "
                "it with the real content."
            )
    return out


def _reserved(item: Any) -> list[str]:
    """An owner nobody may claim: every reserved name but ``equitysi``, which is checked by
    the author rule (only maintainers)."""
    if item.owner in ids.RESERVED_OWNERS and item.owner != ids.MAINTAINER_OWNER:
        return [f"{item.path}: owner {item.owner!r} is reserved."]
    return []


def _entry_files(work: Tree, item: Any) -> list[str]:
    if not item.versions:
        return [f"{item.path}: no version folder <major.minor.patch>/ (and no built-in profile)."]
    files = work.under(item.path)
    if LISTING not in files:
        return [f"{item.path}: {LISTING} is missing; its front matter is the listing."]
    try:
        entries.check_entry(
            item.check_kind, files, item.versions, built_in=item.built_in is not None,
            base=item.path,
        )  # fmt: skip
    except ConfigError as exc:
        return [f"{item.path}: {exc}"]
    return []


# ------------------------------------------------------------------------------ pull request


def _lines(document: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    if document is None:
        return {}
    if is_v1(document):
        return {v1_id(x): _derived(x) for x in document.get("plugins", []) if isinstance(x, dict)}
    return {show_key(line_key(x)): x for x in document.get("entries", []) if isinstance(x, dict)}


def _derived(line: dict[str, Any]) -> dict[str, Any]:
    """A version 1 line with the fields a line written before the namespace leaves out filled in
    (``id``, ``owner``, ``slug``, ``tier``), so that writing them is not an edit."""
    out = dict(line)
    key = v1_id(line)
    out["id"] = key
    out.setdefault("owner", ids.MAINTAINER_OWNER)
    if line.get("kind", "js") in ("source", "execution", "connector"):
        out.setdefault("slug", key.split(".", 1)[1])
    out.setdefault("tier", entries.tier_of(out["owner"]))
    return out


def catalog_edits(base: dict[str, Any] | None, head: dict[str, Any] | None) -> list[str]:
    """A pull request changes ``index.json`` only to flip ``yanked``: every other change is the
    generator's, on ``main``."""
    if base is None:
        return []
    out: list[str] = []
    for key in ("schema", "revision", "generated_at"):
        if key in base and base.get(key) != (head or {}).get(key):
            out.append(f"{CATALOG_PATH}: {key} was edited; only the catalog workflow writes it.")
    if base.get("schema") != (head or {}).get("schema"):
        return out
    old_lines, new_lines = _lines(base), _lines(head)
    for key, old in old_lines.items():
        new = new_lines.get(key)
        if new is None:
            out.append(f"{key} was removed from {CATALOG_PATH}; an entry is yanked, never deleted.")
            continue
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


def version_folder(path: str) -> str | None:
    """The version folder ``path`` sits in: ``<kind>/<owner>/<name>/<version>``, or a version 1
    copy kind's ``<plugins|profiles|datasets>/<owner>/<name>/<version>``."""
    parts = path.split("/")
    if (parts[0] in KINDS or parts[0] in _V1_COPY_TOPS) and len(parts) >= 5:
        if "." not in parts[1] and is_version(parts[3]):
            return "/".join(parts[:4])
    return None


def released_edits(base_tree: Tree, work: Tree, changed: list[tuple[str, str]]) -> list[str]:
    """No file of a version folder that exists at the base changes; the entry's other files
    (``README.md``, ``assets/``, ``tests/``) may. A version 1 folder may move, unchanged, to its
    version 2 place."""
    released = {folder for folder in map(version_folder, base_tree.paths) if folder}
    out: list[str] = []
    for status, path in changed:
        folder = version_folder(path)
        if folder not in released:
            continue
        if status == "D" and path.split("/", 1)[0] in _V1_COPY_TOPS:
            moved = v2_folder(folder) + path[len(folder) :]
            if base_tree.read(path) == work.read(moved):
                continue
        out.append(
            f"{path}: the version folder {folder} is released and never changes "
            f"({status}); add a new version folder instead."
        )
    return out


def owner_of(path: str) -> str:
    """The owner of a changed path: the ``<owner>`` of an entry folder, ``equitysi`` for the
    legacy folders and for every path outside the entry folders."""
    parts = path.split("/")
    if len(parts) < 3:
        return ids.MAINTAINER_OWNER
    if any(p.folder == "/".join(parts[:2]) for p in ids.LEGACY.values()):
        return ids.MAINTAINER_OWNER
    if (parts[0] in KINDS or parts[0] in _V1_COPY_TOPS) and "." not in parts[1]:
        return parts[1]
    if parts[0] in V1_TOPS:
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


def _line_owner(line: dict[str, Any]) -> str:
    return str(line.get("owner", ids.MAINTAINER_OWNER))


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
            owners.setdefault(_line_owner(line), []).append(f"{CATALOG_PATH} ({key})")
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


def _catalog_at(repo: Path, ref: str) -> tuple[dict[str, Any] | None, str]:
    shown = git(repo, "show", f"{ref}:{CATALOG_PATH}", check=False)
    if shown.returncode != 0:
        return None, ""
    try:
        text = shown.stdout.decode("utf-8")
        document = json.loads(text)
    except (ValueError, UnicodeDecodeError) as exc:
        raise Failed(f"the catalog at {ref} is not valid JSON ({exc}).") from exc
    return (document if isinstance(document, dict) else None), text


# ------------------------------------------------------------------------------------ main


def validate(
    repo: Path, main_ref: str, base: str | None, author: str | None, v1_ref: str | None = None
) -> list[str]:
    if git(repo, "rev-parse", "--git-dir", check=False).returncode != 0:
        raise Failed(f"{repo} is not a git repository.")
    if not ref_exists(repo, main_ref):
        raise Failed(f"the ref {main_ref} does not exist; fetch main first.")
    work = WorkTree(repo)
    out, head_doc = check_catalog(repo, work, main_ref)
    out.extend(check_entries(work))
    if v1_ref is not None:
        if not ref_exists(repo, v1_ref):
            raise Failed(f"the ref {v1_ref} does not exist; fetch it first.")
        document, text = _catalog_at(repo, v1_ref)
        if not is_v1(document):
            raise Failed(f"{CATALOG_PATH} at {v1_ref} is not a version 1 catalog.")
        out.extend(check_v1(repo, document or {}, text, Tree(repo, v1_ref), work, main_ref))
    if base is not None:
        if not ref_exists(repo, base):
            raise Failed(f"the ref {base} does not exist; fetch it first.")
        base_doc, _text = _catalog_at(repo, base)
        out.extend(catalog_edits(base_doc, head_doc))
        changed = changed_paths(repo, base)
        out.extend(released_edits(Tree(repo, base), work, changed))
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
    parser.add_argument(
        "--v1", metavar="REF", help="Also check the version 1 catalog of REF against this tree."
    )
    args = parser.parse_args(argv)
    if args.author is not None and args.base is None:
        parser.error("--author needs --base.")
    repo = args.repo.resolve()
    try:
        main_ref = check_ref(args.main) if args.main else _default_main(repo)
        base = check_ref(args.base) if args.base else None
        v1_ref = check_ref(args.v1) if args.v1 else None
        problems = validate(repo, main_ref, base, args.author, v1_ref)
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
