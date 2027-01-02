"""Validate ``index.json``, every entry folder and, for a pull request, its edits and its author.

    python scripts/validate_catalog.py [--repo DIR] [--main REF] [--base REF] [--author LOGIN]

The rules exist once, in the core (``vector_trading.extensions``): the catalog is read by
``catalog.parse_catalog``, the ids by ``ids``, the listing by ``entry.check_entry``; the checker of
an entry (``scripts/check_entry.py``) refuses a folder named after a version and a released version
that changed. This script adds what only this repository can show (Spec 41 sections 15 and 17):

* **catalog and git** (``vth.plugin.catalog.v4``, or v3 until the generator ran once more): the
  commit of every version exists, is reachable from ``--main`` (default ``origin/main``, else
  ``main``) and holds the manifest of that name and version; a built-in profile names the core
  profile its entry stands for. No line is of a kind that the core does not know. Every id and
  version of ``releases.json`` is in it;
* **entries:** every folder under the seven kinds is ``<kind>/<owner>/<name>`` with a manifest that
  states its version (or a built-in profile), no reserved owner (``equitysi`` is the maintainers'),
  no name that repeats its owner; a version that is not listed is higher than every listed one; its
  ``README.md`` listing passes the entry template, no file of an entry still holds the template's
  placeholder mark, and no file is over 5 MB;
* **the next catalog:** the generator runs over the working tree, with a stand-in for the commits
  that exist only after the merge, and the core parses the result. So one name for two kinds of one
  owner, a former name another entry has, or a repository of another owner is refused before the
  merge. Two owners may use one name;
* **with ``--base REF``** (a pull request): ``index.json`` keeps its schema and every line of the
  base and changes only ``yanked`` (the generator writes everything else, on ``main``). The one
  exception: the built-in version of a profile of ``entries.MOVED_PROFILES`` may give way to its
  first release. ``releases.json`` may be added when the base has none and is never edited after
  that;
* **with ``--author LOGIN``** too: every changed path belongs to the author. A path under
  ``<kind>/<owner>`` (and a line of ``index.json`` of that owner) belongs to that owner; a path
  under ``equitysi`` and every other path of the repository (``.github/``, ``scripts/``,
  ``Makefile`` ...) belongs to the maintainers, the logins of ``.github/MAINTAINERS`` **at the
  base** (a pull request cannot add its author). No GitHub API call, no token.

It runs ``git`` (read-only) and nothing else: no network, no file written. Exit 0 when valid, 1
when not (one line per problem), 2 on a usage error.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import build_releases
from build_catalog import (
    SCHEMA_NAMES,
    SCHEMAS,
    Found,
    TreeAt,
    discover,
    dumps,
    generate,
    line_key,
    parse,
    show_key,
    stamp,
    trees,
)
from entries import (
    KINDS,
    LISTING,
    MOVED_PROFILES,
    ROOT,
    Failed,
    Tree,
    WorkTree,
    built_in_profile,
    check_ref,
    git,
    ref_exists,
    repeats_owner,
)
from vector_trading.errors import ConfigError
from vector_trading.extensions import entry as entries
from vector_trading.extensions import ids
from vector_trading.extensions.catalog import version_key
from vector_trading.extensions.contracts import CATALOG_PATH, FILE_MAX_BYTES
from vector_trading.extensions.rules import PLACEHOLDER_MARK

MAINTAINERS: Final = ".github/MAINTAINERS"
#: Keys of a catalog line a pull request may change: the yank flag (``latest`` follows it).
_FREE_LINE_KEYS: Final = frozenset({"latest"})
_FREE_VERSION_KEYS: Final = frozenset({"yanked"})
#: Stands for the commit of a version that is released by the merge.
_NEXT_COMMIT: Final = "0" * 40
#: The kind and the owner of the profiles that ship with the core.
_OFFICIAL_PROFILE: Final = ("profile", ids.MAINTAINER_OWNER)


# ------------------------------------------------------------------------------- the catalog


def check_catalog(
    repo: Path, work: Tree, main_ref: str, at: TreeAt
) -> tuple[list[str], dict[str, Any] | None]:
    """The problems of ``index.json``, and the document when the core can read it."""
    path = repo / CATALOG_PATH
    if not path.is_file():
        return [f"{CATALOG_PATH} is missing."], None
    text = path.read_text(encoding="utf-8")
    try:
        document = json.loads(text)
    except ValueError as exc:
        return [f"{CATALOG_PATH} is not valid JSON ({exc})."], None
    if not isinstance(document, dict) or document.get("schema") not in SCHEMAS:
        return [f"{CATALOG_PATH} must be a {SCHEMA_NAMES} document."], None
    out = _commits(repo, document, main_ref)
    if not out:
        try:
            parse(text, at)
        except ConfigError as exc:
            return [str(exc)], None
        for line in document["entries"]:
            out.extend(_built_in(work, line))
    return out, document


def _commits(repo: Path, document: dict[str, Any], main_ref: str) -> list[str]:
    """The commit of every version exists and is on ``main_ref``. A line the core cannot read is
    left to ``parse``."""
    out: list[str] = []
    said: dict[str, str | None] = {}
    lines = document.get("entries")
    for line in lines if isinstance(lines, list) else []:
        versions = line.get("versions") if isinstance(line, dict) else None
        for version in versions if isinstance(versions, list) else []:
            commit = version.get("commit") if isinstance(version, dict) else None
            if not isinstance(commit, str) or not commit.isalnum():
                continue
            if commit not in said:
                said[commit] = _commit(repo, commit, main_ref)
            if said[commit] is not None:
                out.append(f"{show_key(line_key(line))} {version.get('version')}: {said[commit]}")
    return out


def _commit(repo: Path, commit: str, main_ref: str) -> str | None:
    if git(repo, "cat-file", "-e", f"{commit}^{{commit}}", check=False).returncode != 0:
        return f"the commit {commit} does not exist in this repository."
    reach = git(repo, "merge-base", "--is-ancestor", commit, main_ref, check=False)
    if reach.returncode == 1:
        return f"the commit {commit} is not reachable from {main_ref}."
    if reach.returncode != 0:
        return f"cannot compare {commit} with {main_ref}."
    return None


def _built_in(work: Tree, line: dict[str, Any]) -> list[str]:
    key = line_key(line)
    entry = show_key(key)
    out: list[str] = []
    for version in line["versions"]:
        market = version.get("built_in")
        if market is None:
            continue
        where = f"{entry} {version['version']}"
        if built_in_profile(key[1], key[2]) != market:
            out.append(f"{where}: built_in {market} is not the core profile {entry} stands for.")
        elif work.read(f"{entry}/{LISTING}") is None:
            out.append(f"{where}: {entry}/{LISTING} is missing.")
    return out


def check_releases(repo: Path, document: dict[str, Any] | None) -> list[str]:
    """``releases.json``, when it is there, can be read and names only what ``document`` lists.
    That it is complete, and each time, is the generator's check (it needs the history)."""
    text = build_releases.read_text(repo)
    if text is None or document is None:
        return []
    try:
        times = build_releases.parse(text)
    except Failed as exc:
        return [str(exc)]
    listed = {
        (line["id"], version["version"])
        for line in document["entries"]
        for version in line["versions"]
    }
    return [
        f"{entry} {number} is in {build_releases.RELEASES_PATH} and not in {CATALOG_PATH}."
        for entry, versions in sorted(times.items())
        for number in sorted(versions)
        if (entry, number) not in listed
    ]


# ---------------------------------------------------------------------------------- entries


def check_entries(work: Tree, document: dict[str, Any] | None) -> list[str]:
    """Every rule of the entry folders; ``document`` is the catalog, when it could be read."""
    found, stray = discover(work)
    out = [f"{path}: a file outside any entry folder <kind>/<owner>/<name>/." for path in stray]
    lines = _lines(document)
    kinds: dict[tuple[str, str], str] = {}
    for item in found:
        first = kinds.setdefault((item.owner, item.name), item.kind)
        if first != item.kind:
            out.append(
                f"{item.path}: {item.owner}/{item.name} is a {first} already; one owner uses a "
                "name once."
            )
        problems = [*item.problems, *_name(item)] or [
            *_version(item, lines.get(item.path, {})),
            *_entry_files(work, item),
        ]
        out.extend(problems)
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


def _name(item: Found) -> list[str]:
    """An owner nobody may claim (every reserved name but ``equitysi``, which the author rule
    checks: only maintainers), or a name that repeats its owner."""
    if item.owner in ids.RESERVED_OWNERS and item.owner != ids.MAINTAINER_OWNER:
        return [f"{item.path}: owner {item.owner!r} is reserved."]
    short = repeats_owner(item.owner, item.name)
    if short is not None:
        return [
            f"{item.path}: the name repeats the owner. Use {short}: vth shows {item.owner}/{short}."
        ]
    return []


def _version(item: Found, line: dict[str, Any]) -> list[str]:
    """The entry states a version, and one that is not listed is higher than every listed one."""
    stated = item.version
    if stated is None:
        either = " (or pyproject.toml)" if item.manifest.endswith("dataset.json") else ""
        return [f"{item.path}: {item.manifest}{either} is missing or states no version."]
    listed = [str(v["version"]) for v in line.get("versions", [])]
    newest = max(listed, key=version_key, default=None)
    if newest is None or stated in listed or version_key(stated) > version_key(newest):
        return []
    return [
        f"{item.path}: version {stated} is lower than the released {newest}. Raise it in "
        f"{item.manifest}."
    ]


def _entry_files(work: Tree, item: Found) -> list[str]:
    stated = item.version
    files = work.under(item.path)
    if stated is None:
        return []
    if LISTING not in files:
        return [f"{item.path}: {LISTING} is missing; its front matter is the listing."]
    try:
        entries.check_entry(
            item.check_kind, files, (stated,), built_in=item.built_in is not None, base=item.path
        )
    except ConfigError as exc:
        return [f"{item.path}: {exc}"]
    return []


def check_next(work: Tree, document: dict[str, Any], at: TreeAt) -> list[str]:
    """The catalog the generator writes after the merge, as far as the working tree shows it: a new
    version gets ``_NEXT_COMMIT``, whose files are the working tree's. The core parses it."""

    def after(commit: str) -> Tree:
        return work if commit == _NEXT_COMMIT else at(commit)

    try:
        made = generate(work, document, lambda _found: _NEXT_COMMIT, after, [])
        parse(dumps(stamp(made, document, datetime.now(UTC))), after)
    except (Failed, ConfigError) as exc:
        text = str(exc).replace(f"at {_NEXT_COMMIT}", "in this tree")
        return [f"the catalog after the merge: {text}"]
    return []


# ------------------------------------------------------------------------------ pull request


def _lines(document: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """The lines of a catalog, by the entry's folder."""
    found = (document or {}).get("entries", [])
    return {show_key(line_key(x)): x for x in found if isinstance(x, dict)}


def _left_the_core(entry: str, old: dict[str, Any], new: dict[str, Any]) -> bool:
    """Whether the versions change as the generator changes them for a profile of
    ``MOVED_PROFILES``: from its one built-in version to one release, with a commit."""
    if entry.rpartition("/")[2] not in MOVED_PROFILES or line_key(old)[:2] != _OFFICIAL_PROFILE:
        return False
    before, after = old.get("versions", []), new.get("versions", [])
    return (
        [sorted(version) for version in before] == [["built_in", "version", "yanked"]]
        and [sorted(version) for version in after] == [["commit", "version", "yanked"]]
        and version_key(str(after[0]["version"])) > version_key(str(before[0]["version"]))
    )


def catalog_edits(base: dict[str, Any] | None, head: dict[str, Any]) -> list[str]:
    """A pull request changes ``index.json`` only to flip ``yanked``: every other change is the
    generator's, on ``main``."""
    if base is None:
        return []
    out: list[str] = []
    for key in ("schema", "revision", "generated_at"):
        if key in base and base.get(key) != head.get(key):
            out.append(f"{CATALOG_PATH}: {key} was edited; only the catalog workflow writes it.")
    if base.get("schema") != head.get("schema"):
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
        if _left_the_core(key, old, new):
            continue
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


def release_edits(repo: Path, base: str) -> list[str]:
    """A pull request may add ``releases.json`` (the backfill) and never changes it: every later
    time is the generator's, on ``main``."""
    path = build_releases.RELEASES_PATH
    shown = git(repo, "show", f"{base}:{path}", check=False)
    if shown.returncode != 0:
        return []
    target = repo / path
    if not target.is_file():
        return [f"{path} was removed; only the catalog workflow writes it."]
    if target.read_bytes() != shown.stdout:
        return [f"{path} was edited; only the catalog workflow writes it."]
    return []


def changed_paths(repo: Path, base: str) -> list[tuple[str, str]]:
    """``(status, path)`` of every path the branch changes since its merge base with ``base``
    (renames as a delete and an add)."""
    merge_base = git(repo, "merge-base", base, "HEAD").stdout.decode().strip()
    listed = git(repo, "diff", "--name-status", "--no-renames", "-z", merge_base, "HEAD").stdout
    parts = [p.decode("utf-8", "surrogateescape") for p in listed.split(b"\0") if p]
    return [(parts[n], parts[n + 1]) for n in range(0, len(parts) - 1, 2)]


def owner_of(path: str) -> str:
    """The owner of a changed path: the ``<owner>`` of an entry folder, ``equitysi`` for every
    other path."""
    parts = path.split("/")
    return parts[1] if len(parts) >= 3 and parts[0] in KINDS else ids.MAINTAINER_OWNER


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


def _catalog_at(repo: Path, ref: str) -> dict[str, Any] | None:
    shown = git(repo, "show", f"{ref}:{CATALOG_PATH}", check=False)
    if shown.returncode != 0:
        return None
    try:
        document = json.loads(shown.stdout.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise Failed(f"the catalog at {ref} is not valid JSON ({exc}).") from exc
    return document if isinstance(document, dict) else None


# ------------------------------------------------------------------------------------ main


def validate(repo: Path, main_ref: str, base: str | None, author: str | None) -> list[str]:
    if git(repo, "rev-parse", "--git-dir", check=False).returncode != 0:
        raise Failed(f"{repo} is not a git repository.")
    if not ref_exists(repo, main_ref):
        raise Failed(f"the ref {main_ref} does not exist; fetch main first.")
    work, at = WorkTree(repo), trees(repo)
    out, head_doc = check_catalog(repo, work, main_ref, at)
    readable = not out
    broken = check_entries(work, head_doc if readable else None)
    if readable and not broken and head_doc is not None:
        broken = check_next(work, head_doc, at)
    out.extend(broken)
    out.extend(check_releases(repo, head_doc if readable else None))
    if base is not None:
        if not ref_exists(repo, base):
            raise Failed(f"the ref {base} does not exist; fetch it first.")
        base_doc = _catalog_at(repo, base)
        if head_doc is not None:  # else it is refused above, and there is nothing to compare
            out.extend(catalog_edits(base_doc, head_doc))
        out.extend(release_edits(repo, base))
        if author is not None:
            changed = changed_paths(repo, base)
            allowed = maintainers(repo, base, work)
            out.extend(authorship(author, changed, base_doc, head_doc or base_doc, allowed))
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
