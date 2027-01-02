"""Write ``index.json`` (``vth.plugin.catalog.v4``) from the entry folders (Spec 41 section 15.7).

    python scripts/build_catalog.py [--ref REF] [--check] [--repo DIR]
    python scripts/build_catalog.py --tags [--repo DIR]

One generator for every kind. It reads the entries at the git ref ``REF`` (default ``HEAD``), laid
out as ``scripts/entries.py`` says, ``<kind>/<owner>/<name>/``. An entry has one version there, the
one its manifest states (``pyproject.toml``, ``src/vth-plugin.json``, ``src/profile.yaml``,
``src/execution-profile.yaml`` or ``src/dataset.json``):

* a version with no line yet is a release: ``{"version", "commit", "yanked"}``. Its commit is the
  last one of the first-parent history of ``REF`` that touched the entry's folder: on ``main`` the
  squash or merge commit that released it, or the last commit of a rebase merge, which holds the
  README's note for the version too. It is looked up once, when the version is first listed;
* ``profile/equitysi/<name>/`` with no ``src/profile.yaml``, where ``<name>`` with ``-`` read as
  ``_`` is a profile the core ships, is a built-in profile: one version
  ``{"version": "1.0.0", "built_in": <market_id>}``. When a profile of ``entries.MOVED_PROFILES``
  gets its own file, its first release takes the place of that version, because the core reads no
  line that holds both. For any other name the change is refused;
* an entry with no manifest there releases nothing and keeps the versions of its line. The versions
  released before the code moved to ``src/`` also name the ``folder`` they had at their commit.

A line is ``id``, ``kind``, ``owner``, ``name``, ``package`` (a package: ``<owner>.<name>``, or the
name of a legacy package), ``title``, ``tier``, ``runtime`` (a page's), ``latest``, ``versions``,
then the listing of the entry's ``README.md`` front matter (``summary``, ``tags``, ``license``,
``support_url``, and ``cover`` and ``screenshots`` with their sha256 and size when the entry has
them), the ``hosts`` and ``permissions`` of its manifest, and ``repository`` and ``former_names``
when the front matter has them. All of it is read at the commit of ``latest``, so a line shows what
an install gives; a built-in profile is read at ``REF``.

It keeps every other version of the existing ``index.json`` as it is (a version is only appended; a
pull request may flip ``yanked``), recomputes ``latest``, adds one to ``revision`` and sets
``generated_at``. The result is parsed by the core's ``parse_catalog``, which reads the manifest of
every version at its commit, before it is written, and a line that the core would leave out is
refused; nothing is written when nothing but ``revision`` and ``generated_at`` would change.

Version 4 is version 3 with the later kinds ``harness`` and ``execution-profile``. The existing
file may be of either version: the first run on a version 3 file writes version 4, also when nothing
was released, and changes no line.
``--check`` compares the lines only, so it passes on a version 3 file until that run.

``--check`` writes nothing: it exits 1 when a version released at ``REF`` has no line, or when
``index.json`` differs from what the generator writes at ``REF`` (a stale or hand-edited catalog).
Only the ``catalog.yml`` workflow writes ``index.json``.

The same run writes or checks ``releases.json``, the time of each release
(``scripts/build_releases.py``), also when ``index.json`` is up to date. When the history cannot give
a time, neither file is written.

``--tags`` prints ``<tag> <commit>`` for every version of ``index.json`` with a commit, the tag
being ``<kind>/<owner>/<name>/v<version>``; the workflow pushes the ones that are missing.

It runs ``git`` (read-only) and nothing else: no network. Exit 0 ok, 1 a check failed.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import build_releases
from entries import (
    BUILT_IN_VERSION,
    KINDS,
    LISTING,
    MOVED_PROFILES,
    PACKAGE_KINDS,
    PACKAGE_ONLY_KINDS,
    PROJECT,
    ROOT,
    Failed,
    Tree,
    built_in_profile,
    check_ref,
    git,
    is_version,
    manifest,
    ref_exists,
    shape,
)
from vector_trading.errors import ConfigError
from vector_trading.extensions import entry as entries
from vector_trading.extensions import ids
from vector_trading.extensions.catalog import (
    CATALOG_SCHEMA_V3,
    CATALOG_SCHEMA_V4,
    parse_catalog,
    version_key,
)
from vector_trading.extensions.contracts import CATALOG_PATH, parse_dataset
from vector_trading.extensions.manifest import parse_js_manifest, parse_package_manifest
from vector_trading.extensions.readme import parse_readme
from vector_trading.extensions.release import (
    manifest_path,
    payload_folder,
    release_tag,
    stated_version,
)

_SOURCE_ID: Final = "vth-community"
_IGNORED_KEYS: Final = ("revision", "generated_at")
#: The versions of ``index.json`` that are read. The generator writes the last one.
SCHEMAS: Final = (CATALOG_SCHEMA_V3, CATALOG_SCHEMA_V4)
SCHEMA_NAMES: Final = " or ".join(SCHEMAS)

Key = tuple[str, str, str]


# ---------------------------------------------------------------------------------- entries


@dataclass
class Found:
    """One entry folder of the repository at a ref."""

    kind: str
    path: str  # the entry folder: page/equitysi/yahoo-chart, dataset/equitysi/okx
    owner: str
    name: str
    package: str | None = None  # the distribution name of a package entry
    version: str | None = None  # the version its manifest states
    built_in: str | None = None  # the market id of a built-in profile
    problems: list[str] = field(default_factory=list)

    @property
    def key(self) -> Key:
        return (self.kind, self.owner, self.name)

    @property
    def id(self) -> str:
        return f"{self.owner}.{self.name}" if self.package else f"{self.owner}/{self.name}"

    @property
    def manifest(self) -> str:
        """Its manifest, from the repository root."""
        return manifest(self.kind, self.path, self.package is not None)

    @property
    def check_kind(self) -> str:
        """The kind ``entry.check_entry`` reads: a dataset package is a source (no recipe file)."""
        return "source" if self.kind == "dataset" and self.package else self.kind


def entry_folders(paths: Iterable[str]) -> tuple[dict[str, str], list[str]]:
    """``({entry folder: kind}, stray paths)`` of the kind folders."""
    folders: dict[str, str] = {}
    stray: list[str] = []
    for path in paths:
        parts = path.split("/")
        if parts[0] not in KINDS:
            continue
        if len(parts) < 4:
            stray.append(path)
        else:
            folders["/".join(parts[:3])] = parts[0]
    return folders, stray


def package_name(kind: str, owner: str, name: str) -> str:
    """The distribution name of a package entry: ``<owner>.<name>``, or a legacy package's."""
    folder = f"{kind}/{owner}/{name}"
    legacy = next((p.name for p in ids.LEGACY.values() if p.entry_folder == folder), None)
    return legacy or f"{owner}.{name}"


def find(tree: Tree, folder: str, kind: str) -> Found:
    """The entry in ``folder`` of ``kind``; its ``problems`` say which name rule it breaks."""
    _, owner, name = folder.split("/")
    found = Found(kind, folder, owner, name)
    package = kind in PACKAGE_KINDS and tree.read(f"{folder}/{PROJECT}") is not None
    if package:
        found.package = package_name(kind, owner, name)
    try:
        ids.check_owner(owner, maintainer=True)
        if package or kind in PACKAGE_ONLY_KINDS:
            ids.check_slug(name)
        else:
            ids.check_js_name(name)
    except ConfigError as exc:
        found.problems.append(f"{folder}: {exc}")
    if kind == "profile" and tree.read(found.manifest) is None:
        found.built_in = built_in_profile(owner, name)
    if found.built_in is not None:
        found.version = BUILT_IN_VERSION
        return found
    text = tree.text(found.manifest)
    stated = None if text is None else stated_version(shape(kind, package), text)
    found.version = stated if stated is not None and is_version(stated) else None
    return found


def discover(tree: Tree) -> tuple[list[Found], list[str]]:
    """Every entry of the tree, sorted by its folder, and the paths that sit in no entry folder."""
    folders, stray = entry_folders(tree.paths)
    found = [find(tree, folder, kind) for folder, kind in sorted(folders.items())]
    return found, stray


# ---------------------------------------------------------------------------------- lines


def line_key(line: dict[str, Any]) -> Key:
    """``(kind, owner, name)`` of a line."""
    return (str(line.get("kind")), str(line.get("owner")), str(line.get("name")))


def show_key(key: Key) -> str:
    return f"{key[0]}/{key[1]}/{key[2]}"


def latest_of(versions: list[dict[str, Any]]) -> str | None:
    """The highest release that is not yanked; when every version is yanked, the highest one."""
    releases = [
        v["version"]
        for v in versions
        if not v.get("yanked", False) and "-" not in str(v.get("version"))
    ]
    if not releases and versions and all(v.get("yanked", False) for v in versions):
        releases = [v["version"] for v in versions]
    return max(releases, key=version_key) if releases else None


def _latest_manifest(tree: Tree, found: Found, version: dict[str, Any]) -> str:
    """The manifest of ``version`` in ``tree``, the tree of its commit: in ``src/``, or in the
    version folder its line names."""
    form = shape(found.kind, found.package is not None)
    folder = payload_folder(found.path, form, version.get("folder"))
    return tree.text(manifest_path(form, folder)) or ""


def _advisory(found: Found, text: str, *, src: bool) -> dict[str, Any]:
    """What a line says of the manifest ``text`` (the install review reads the manifest itself):
    ``hosts``, ``https://`` URLs and for a page every origin of its ``connect``; for a page also
    ``permissions`` and ``runtime``. ``src`` is false for a version folder's. Empty when it cannot
    be read."""
    try:
        if found.package:
            hosts = parse_package_manifest(text).hosts
            return {"hosts": sorted({h if "://" in h else f"https://{h}" for h in hosts})}
        if found.kind == "page":
            page = parse_js_manifest(text)
            return {
                "hosts": sorted(set(page.connect)),
                "permissions": sorted(page.permissions),
                "runtime": page.runtime,
            }
        if found.kind == "dataset":
            return {"hosts": sorted(set(parse_dataset(text, src=src).hosts))}
    except ConfigError:
        return {}
    return {}


def listing(
    tree: Tree, found: Found, version: str
) -> tuple[str | None, dict[str, Any], dict[str, Any]]:
    """``(title, entry fields, repository and former_names)`` of the entry's ``README.md`` in
    ``tree`` (``entry.check_entry``); all empty for an entry without one (the validator refuses
    it). ``Failed`` when the entry breaks the template."""
    files = tree.under(found.path)
    if LISTING not in files:
        return None, {}, {}
    try:
        checked = entries.check_entry(
            found.check_kind, files, [version], base=found.path, files_only=True
        )
        readme = parse_readme(
            files[LISTING].decode("utf-8"), kind=found.kind,
            assets=[n for n in files if n.startswith("assets/")],
            identity=(found.owner, found.name), package=found.package is not None,
        )  # fmt: skip
    except ConfigError as exc:
        raise Failed(f"{found.path} at {tree.ref}: {exc}") from exc
    item = checked.listing
    out: dict[str, Any] = {
        "summary": item.summary,
        "tags": list(item.tags),
        "license": item.license,
        "support_url": item.support_url,
    }
    if item.cover is not None:
        out["cover"] = {
            "path": item.cover.path, "sha256": item.cover.sha256, "bytes": item.cover.bytes,
        }  # fmt: skip
    if item.screenshots:
        out["screenshots"] = [
            {"path": s.path, "sha256": s.sha256, "bytes": s.bytes, "alt": s.alt}
            for s in item.screenshots
        ]
    more: dict[str, Any] = {}
    if readme.repository is not None:
        more["repository"] = readme.repository
    if readme.former_names:
        more["former_names"] = list(readme.former_names)
    return checked.entry.title, out, more


def kept_versions(found: Found, old: dict[str, Any]) -> list[dict[str, Any]]:
    """The versions of the old line that stay: all of them, but not the built-in version of a
    profile that now releases its own file. ``Failed`` when that profile is not in
    ``MOVED_PROFILES``."""
    versions: list[dict[str, Any]] = copy.deepcopy(old.get("versions", []))
    if found.built_in is not None or found.version is None:
        return versions
    if not any("built_in" in version for version in versions):
        return versions
    if found.name not in MOVED_PROFILES:
        raise Failed(f"{found.path}: the profile is built in, so it holds no {found.manifest}.")
    return [version for version in versions if "built_in" not in version]


CommitOf = Callable[[Found], str | None]
#: The files of the repository at a commit.
TreeAt = Callable[[str], Tree]


def build_line(
    tree: Tree, found: Found, old: dict[str, Any], commit_of: CommitOf, at: TreeAt,
    missing: list[str],
) -> dict[str, Any]:  # fmt: skip
    """The line of ``found``: the old line's versions (``kept_versions``), and one appended when the
    entry states a version that is not listed (``missing`` names it when it has no commit)."""
    versions = kept_versions(found, old)
    known = {str(v.get("version")) for v in versions}
    if found.package is None and "package" in old:  # its pyproject.toml is not at the root
        found.package = str(old["package"])
    if found.version is not None and found.version not in known:
        commit = None if found.built_in else commit_of(found)
        if found.built_in is not None:
            added = {"version": found.version, "built_in": found.built_in, "yanked": False}
            versions.append(added)
        elif commit is not None:
            versions.append({"version": found.version, "commit": commit, "yanked": False})
        else:
            missing.append(f"{found.id} {found.version}")
    latest = latest_of(versions) or old.get("latest", "")
    shown = next((v for v in versions if v["version"] == latest), {})
    commit = shown.get("commit")
    there = tree if commit is None else at(commit)
    title, fields, more = listing(there, found, latest) if shown else (None, {}, {})
    text = _latest_manifest(there, found, shown) if shown else ""
    said = _advisory(found, text, src="folder" not in shown)
    line: dict[str, Any] = {"id": found.id, "kind": found.kind, "owner": found.owner}
    line["name"] = found.name
    if found.package:
        line["package"] = found.package
    line["title"] = title or old.get("title") or found.name
    line["tier"] = entries.tier_of(found.owner)
    if found.kind == "page":
        line["runtime"] = said.get("runtime") or old.get("runtime") or "iframe"
    line["latest"] = latest
    line["versions"] = versions
    line |= fields
    if fields:
        line |= {key: said[key] for key in ("hosts", "permissions") if said.get(key)}
    return line | more


def generate(
    tree: Tree, old: dict[str, Any] | None, commit_of: CommitOf, at: TreeAt, missing: list[str]
) -> dict[str, Any]:
    """The catalog of ``tree`` on top of the existing document ``old`` (``revision`` and
    ``generated_at`` are left as ``old`` has them; ``stamp`` sets them)."""
    if old is not None and old.get("schema") not in SCHEMAS:
        raise Failed(f"{CATALOG_PATH} is {old.get('schema')!r}, not {SCHEMA_NAMES}.")
    found, _stray = discover(tree)
    problems = [p for f in found for p in f.problems]
    if problems:
        raise Failed("; ".join(problems))
    old_lines = [
        (line_key(line), line) for line in (old or {}).get("entries", []) if isinstance(line, dict)
    ]
    by_key = dict(old_lines)
    built: dict[Key, dict[str, Any]] = {}
    for item in found:
        if item.version is not None or item.key in by_key:
            line = build_line(tree, item, by_key.get(item.key, {}), commit_of, at, missing)
            if line["versions"]:
                built[item.key] = line
    lines = [built.pop(key, line) for key, line in old_lines]
    lines.extend(built[key] for key in sorted(built))
    document: dict[str, Any] = {"schema": CATALOG_SCHEMA_V4}
    for field_name in _IGNORED_KEYS:
        if old is not None and field_name in old:
            document[field_name] = old[field_name]
    document["entries"] = lines
    return document


def stamp(document: dict[str, Any], old: dict[str, Any] | None, now: datetime) -> dict[str, Any]:
    out = {"schema": document["schema"]}
    previous = (old or {}).get("revision", 0)
    out["revision"] = (previous if isinstance(previous, int) else 0) + 1
    out["generated_at"] = now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    out["entries"] = document["entries"]
    return out


def same(a: dict[str, Any] | None, b: dict[str, Any] | None) -> bool:
    """Equal apart from ``revision`` and ``generated_at``."""
    strip = lambda d: {k: v for k, v in (d or {}).items() if k not in _IGNORED_KEYS}  # noqa: E731
    return strip(a) == strip(b)


def dumps(document: dict[str, Any]) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def parse(text: str, at: TreeAt) -> None:
    """The core's ``parse_catalog`` over ``text``, with the manifest of every version read at its
    commit. ``ConfigError`` also for a line of a kind that this core does not know: in version 4 the
    core only leaves it out and counts it, so nobody would see that plugin."""

    def manifest_at(commit: str, path: str) -> str | None:
        return at(commit).text(path)

    read = parse_catalog(text, source_id=_SOURCE_ID, revision="x", manifest_at=manifest_at)
    if read.left_out:
        lines = "1 line" if read.left_out == 1 else f"{read.left_out} lines"
        raise ConfigError(
            f"{CATALOG_PATH} has {lines} of a kind that the core at CORE_REVISION does not know."
        )


def trees(repo: Path) -> TreeAt:
    """The tree of a commit of ``repo``, each listed once; ``Failed`` for one that is not there."""
    cache: dict[str, Tree] = {}

    def at(commit: str) -> Tree:
        if commit not in cache:
            cache[commit] = Tree(repo, commit)
        return cache[commit]

    return at


def last_commit_of(repo: Path, ref: str) -> CommitOf:
    """The last commit of ``ref``'s first-parent history that touched the entry's folder."""

    def find_commit(found: Found) -> str | None:
        done = git(repo, "rev-list", "--first-parent", "-1", ref, "--", found.path)
        return done.stdout.decode().strip() or None

    return find_commit


def read_catalog(repo: Path) -> dict[str, Any] | None:
    path = repo / CATALOG_PATH
    if not path.is_file():
        return None
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Failed(f"{CATALOG_PATH} is not valid JSON ({exc}).") from exc
    if not isinstance(document, dict):
        raise Failed(f"{CATALOG_PATH} must be a JSON object.")
    return document


def differences(want: dict[str, Any], have: dict[str, Any] | None) -> list[str]:
    """What ``have`` (the file) would need to become ``want`` (the generator's), per line."""
    have = have or {}
    out: list[str] = []
    want_lines = {line_key(x): x for x in want.get("entries", [])}
    have_lines = {line_key(x): x for x in have.get("entries", []) if isinstance(x, dict)}
    for key, line in want_lines.items():
        current = have_lines.get(key)
        if current is None:
            out.append(f"{show_key(key)}: has no line in {CATALOG_PATH}.")
            continue
        fields = sorted(k for k in set(line) | set(current) if line.get(k) != current.get(k))
        if fields:
            out.append(
                f"{show_key(key)}: {', '.join(fields)} differ from what the generator writes."
            )
    if not out and list(want_lines) != list(have_lines):
        out.append(f"the lines of {CATALOG_PATH} are not in the generator's order.")
    return out


# ------------------------------------------------------------------------------------ main


def run(repo: Path, ref: str, *, check: bool, now: datetime | None = None) -> list[str]:
    """Write (or with ``check`` compare) the catalog and the times; the problems found."""
    if not ref_exists(repo, ref):
        raise Failed(f"the ref {ref} does not exist; fetch it first.")
    build_releases.needs_full_history(repo)
    tree = Tree(repo, ref)
    old = read_catalog(repo)
    at = trees(repo)
    missing: list[str] = []
    if check:
        want = generate(tree, old, lambda _found: None, at, missing)
        problems = [f"{m}: the released version has no line in {CATALOG_PATH}." for m in missing]
        return (
            problems
            or differences(want, old)
            or build_releases.problems(repo, ref, old or want)
        )
    want = generate(tree, old, last_commit_of(repo, ref), at, missing)
    if missing:
        return [f"{m}: no commit of {ref} touched the entry." for m in missing]
    if old is not None and same(want, old):
        build_releases.write(repo, build_releases.build(repo, ref, old))
        return []
    document = stamp(want, old, now or datetime.now(UTC))
    text = dumps(document)
    try:
        parse(text, at)
    except ConfigError as exc:
        return [f"the generated catalog is refused by the core: {exc}"]
    times = build_releases.build(repo, ref, document)
    (repo / CATALOG_PATH).write_text(text, encoding="utf-8")
    build_releases.write(repo, times)
    return []


def tags(repo: Path) -> list[str]:
    """``<tag> <commit>`` of every version of ``index.json`` that has a commit."""
    return [
        f"{release_tag(version['version'], show_key(line_key(line)))} {version['commit']}"
        for line in (read_catalog(repo) or {}).get("entries", [])
        for version in line["versions"]
        if version.get("commit")
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="build_catalog.py", description="Write or check index.json and releases.json."
    )
    parser.add_argument("--ref", default="HEAD", help="The git ref to read (default HEAD).")
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--check", action="store_true", help="Compare; write nothing.")
    which.add_argument("--tags", action="store_true", help="Print the tag of every release.")
    parser.add_argument("--repo", type=Path, default=ROOT, help="The repository (default: here).")
    args = parser.parse_args(argv)
    try:
        if args.tags:
            sys.stdout.write("".join(f"{line}\n" for line in tags(args.repo.resolve())))
            return 0
        problems = run(args.repo.resolve(), check_ref(args.ref), check=args.check)
    except Failed as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    for problem in problems:
        sys.stdout.write(f"{problem}\n")
    if problems:
        return 1
    if args.check:
        sys.stdout.write(
            f"{CATALOG_PATH} lists every version released at {args.ref}, "
            f"{build_releases.RELEASES_PATH} its time.\n"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
