"""Write ``index.json`` (``vth.plugin.catalog.v2``) from the entry folders (Spec 41 section 15.6).

    python scripts/build_catalog.py [--ref REF] [--check] [--repo DIR]

One generator for every kind. It reads the entries at the git ref ``REF`` (default ``HEAD``), laid
out as ``scripts/entries.py`` says, ``<kind>/<owner>/<name>/<version>/``:

* a version folder that holds its manifest (``vth-plugin.json``, ``profile.yaml``,
  ``dataset.json``) is a copy version, ``{"version", "folder", "yanked"}``;
* a version folder that holds ``pyproject.toml`` is a package version; it also gets the
  ``commit`` pip builds it at: the first commit of the first-parent history of ``REF`` whose
  ``<folder>/pyproject.toml`` has that version (on ``main``, the merge commit that released it);
* ``profile/equitysi/<name>/`` with no version folder, where ``<name>`` with ``-`` read as ``_`` is
  a profile the core ships: a built-in profile, one version ``{"version": "1.0.0", "built_in":
  <market_id>}``.

A line is ``id``, ``kind``, ``owner``, ``name``, ``package`` (a package: ``<owner>.<name>``, or the
name of a legacy package), ``title``, ``tier``, ``runtime`` (a page: its latest manifest's),
``latest``, ``versions``, then the listing of the entry's ``README.md`` front matter (``summary``,
``tags``, ``license``, ``support_url``, and ``cover`` and ``screenshots`` with their sha256 and
size when the entry has them) and the ``hosts`` and ``permissions`` of the latest manifest.

It keeps every version of the existing ``index.json`` as it is (a version is only ever appended; a
pull request may flip ``yanked``), appends one for each new version folder, recomputes ``latest``,
writes the derived fields and the listing, adds one to ``revision`` and sets ``generated_at``. A
version 1 ``index.json`` is converted once: each line becomes the line of its entry with the same
versions and yank flags, a package version at the commit where its version folder first holds
it; a line of ``REPLACED`` has no version 2 line. The result is parsed by the core's
``parse_catalog`` before it is written; nothing is written when nothing but ``revision`` and
``generated_at`` would change.

``--check`` writes nothing: it exits 1 when a version released at ``REF`` has no line, or when
``index.json`` differs from what the generator writes at ``REF`` (a stale or hand-edited catalog).
With a version 1 ``index.json`` (before its conversion) it checks only that every version
released at ``REF`` has a line, in either layout. Only the ``catalog.yml`` workflow writes
``index.json``.

It runs ``git`` (read-only) and nothing else: no network. Exit 0 ok, 1 a check failed.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from entries import (
    BUILT_IN_VERSION,
    COPY_MANIFEST,
    KINDS,
    LISTING,
    PACKAGE_KINDS,
    PROJECT,
    ROOT,
    V1_TOPS,
    Failed,
    Tree,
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
from vector_trading.extensions.catalog import (
    CATALOG_SCHEMA,
    CATALOG_SCHEMA_V2,
    parse_catalog,
    version_key,
)
from vector_trading.extensions.contracts import (
    CATALOG_PATH,
    V1_KIND_OF,
    parse_dataset,
    plugin_kind,
)
from vector_trading.extensions.manifest import parse_js_manifest, parse_package_manifest

#: The lines of the version 1 catalog that have no version 2 line, by id: what replaced each.
REPLACED: Final = {
    "equitysi.exec": (
        "execution/equitysi/iceberg",
        "vector-trading-exec 0.1.0 is re-released as the package equitysi.iceberg; the algorithm "
        "keeps its name, iceberg",
    ),
}

_SOURCE_ID: Final = "vth-community"
_IGNORED_KEYS: Final = ("revision", "generated_at")
_PLACEHOLDER_COMMIT: Final = "0" * 40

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
    versions: tuple[str, ...] = ()
    built_in: str | None = None  # the market id of a built-in profile
    problems: list[str] = field(default_factory=list)

    @property
    def key(self) -> Key:
        return (self.kind, self.owner, self.name)

    @property
    def id(self) -> str:
        return f"{self.owner}.{self.name}" if self.package else f"{self.owner}/{self.name}"

    @property
    def check_kind(self) -> str:
        """The kind ``entry.check_entry`` reads: a dataset package is a source (no recipe file)."""
        return "source" if self.kind == "dataset" and self.package else self.kind


def entry_folders(paths: Iterable[str]) -> tuple[dict[str, str], list[str]]:
    """``({entry folder: kind}, stray paths)`` of the five kind folders."""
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


def _project(tree: Tree, path: str) -> dict[str, Any]:
    try:
        document = tomllib.loads(tree.text(path) or "")
    except tomllib.TOMLDecodeError:
        return {}
    return document if isinstance(document, dict) else {}


def _package_version(tree: Tree, found: Found, number: str) -> str | None:
    """The distribution name of the package in the version folder ``number``; a problem of
    ``found`` for each rule it breaks."""
    where = f"{found.path}/{number}"
    document = _project(tree, f"{where}/{PROJECT}")
    project = document.get("project", {}) if isinstance(document.get("project"), dict) else {}
    tool = document.get("tool", {}).get("vth", {}) if isinstance(document.get("tool"), dict) else {}
    name = str(project.get("name", ""))
    legacy = ids.legacy_package(name)
    if legacy is not None:
        if (legacy.plugin_kind, legacy.owner, legacy.slug) != found.key:
            found.problems.append(
                f"{where}: {legacy.name} is a legacy package; its entry is {legacy.entry_folder}."
            )
        dist = legacy.name
    else:
        dist = f"{found.owner}.{found.name}"
        if ids.pip_key(name) != ids.pip_key(dist):
            found.problems.append(f"{where}: [project].name must be the id {dist}.")
    if project.get("version") != number:
        found.problems.append(
            f"{where}: [project].version is {project.get('version')!r}; the folder is {number}."
        )
    try:
        stated = plugin_kind(str(tool.get("kind")))
    except ConfigError:
        stated = None
    if stated != found.kind:
        found.problems.append(
            f"{where}: [tool.vth] kind is {tool.get('kind')!r}, not {found.kind}."
        )
    return dist


def find(tree: Tree, folder: str, kind: str) -> Found:
    """The entry in ``folder`` of ``kind``; its ``problems`` say what breaks the layout."""
    _, owner, name = folder.split("/")
    found = Found(kind, folder, owner, name)
    numbers: set[str] = set()
    for path in tree.paths:
        parts = path.split("/")
        if path.startswith(f"{folder}/") and len(parts) >= 5 and is_version(parts[3]):
            numbers.add(parts[3])
    manifest = COPY_MANIFEST.get(kind)
    python = kind in PACKAGE_KINDS
    packages = sorted(
        (n for n in numbers if python and tree.read(f"{folder}/{n}/{PROJECT}") is not None),
        key=version_key,
    )
    copies = sorted(
        (n for n in numbers if manifest and tree.read(f"{folder}/{n}/{manifest}") is not None),
        key=version_key,
    )
    wanted = " or ".join(name for name in (manifest, PROJECT if python else None) if name)
    for number in sorted(numbers - set(packages) - set(copies), key=version_key):
        found.problems.append(f"{folder}/{number}: holds no {wanted}.")
    if packages and copies:
        found.problems.append(f"{folder}: its versions are all recipes or all Python packages.")
    try:
        ids.check_owner(owner, maintainer=True)
        if packages or kind in ("connector", "execution"):
            ids.check_slug(name)
        else:
            ids.check_js_name(name)
    except ConfigError as exc:
        found.problems.append(f"{folder}: {exc}")
    if packages:
        names = {_package_version(tree, found, n) for n in packages}
        found.package = sorted(n for n in names if n)[0] if names else None
        found.versions = tuple(packages)
    else:
        found.versions = tuple(copies)
    if kind == "profile" and not found.versions and not found.problems:
        found.built_in = built_in_profile(owner, name)
        if found.built_in is not None:
            found.versions = (BUILT_IN_VERSION,)
    return found


def discover(tree: Tree) -> tuple[list[Found], list[str]]:
    """Every entry of the tree, sorted by its folder, and the paths that sit in no entry folder."""
    folders, stray = entry_folders(tree.paths)
    found = [find(tree, folder, kind) for folder, kind in sorted(folders.items())]
    return found, stray


# ---------------------------------------------------------------------------------- lines


def line_key(line: dict[str, Any]) -> Key:
    """``(kind, owner, name)`` of a version 2 line."""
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


def _manifest_text(tree: Tree, found: Found, version: str | None) -> str:
    if version is None or found.built_in is not None:
        return ""
    name = PROJECT if found.package else COPY_MANIFEST.get(found.kind, "")
    return tree.text(f"{found.path}/{version}/{name}") or ""


def _hosts(tree: Tree, found: Found, latest: str | None) -> list[str]:
    """The hosts of the latest version (advisory; the install review reads the manifest at the
    pinned commit): ``https://`` URLs, and for a page every origin of its ``connect``."""
    text = _manifest_text(tree, found, latest)
    if not text:
        return []
    try:
        if found.package:
            hosts = parse_package_manifest(text).hosts
            return sorted({h if h.startswith("https://") else f"https://{h}" for h in hosts})
        if found.kind == "page":
            return sorted(set(parse_js_manifest(text).connect))
        if found.kind == "dataset":
            return sorted(set(parse_dataset(text).hosts))
    except ConfigError:
        return []
    return []


def _permissions(tree: Tree, found: Found, latest: str | None) -> list[str]:
    if found.kind != "page":
        return []
    try:
        return sorted(parse_js_manifest(_manifest_text(tree, found, latest)).permissions)
    except ConfigError:
        return []


def _runtime(tree: Tree, found: Found, latest: str | None, old: dict[str, Any]) -> str:
    """A page line's ``runtime``: its latest manifest's (``iframe`` when it says none), else the
    old line's, else ``iframe``."""
    try:
        return parse_js_manifest(_manifest_text(tree, found, latest)).runtime
    except ConfigError:
        stated = old.get("runtime")
        return stated if stated in ("iframe", "worker") else "iframe"


def listing(
    tree: Tree, found: Found, versions: list[str]
) -> tuple[str | None, dict[str, Any] | None]:
    """``(title, entry fields)`` of the entry's ``README.md`` (``entry.check_entry``), or
    ``(None, None)`` for an entry without one (the validator refuses it). ``Failed`` when the
    entry breaks the template."""
    files = tree.under(found.path)
    if LISTING not in files:
        return None, None
    try:
        checked = entries.check_entry(
            found.check_kind, files, versions, built_in=found.built_in is not None,
            base=found.path,
        )  # fmt: skip
    except ConfigError as exc:
        raise Failed(f"{found.path}: {exc}") from exc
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
    return checked.entry.title, out


CommitOf = Callable[[Found, str], str | None]


def _locator(found: Found, number: str, commit_of: CommitOf) -> dict[str, Any] | None:
    """The locator fields of version ``number``, or ``None`` when a package's commit is unknown."""
    if found.built_in is not None:
        return {"built_in": found.built_in}
    folder = f"{found.path}/{number}"
    if not found.package:
        return {"folder": folder}
    commit = commit_of(found, number)
    return None if commit is None else {"folder": folder, "commit": commit}


def build_line(
    tree: Tree, found: Found, old: dict[str, Any] | None, commit_of: CommitOf, missing: list[str]
) -> dict[str, Any]:
    """The line of ``found``: the old line's versions kept as they are (a version converted from
    a version 1 line gets its locator), and a version appended for each new version folder
    (``missing`` names the ones that cannot be placed)."""
    old = copy.deepcopy(old or {})
    versions: list[dict[str, Any]] = []
    for item in old.get("versions", []):
        if "folder" in item or "built_in" in item:
            versions.append(item)
            continue
        number = str(item.get("version"))
        where = f"{found.id} {number}"
        if number not in found.versions:
            missing.append(
                f"{where}: the version 1 line has no version folder {found.path}/{number}"
            )
            continue
        locator = _locator(found, number, commit_of)
        if locator is None:
            missing.append(where)
            continue
        versions.append({"version": number, **locator, "yanked": bool(item.get("yanked", False))})
    known = {str(v.get("version")) for v in old.get("versions", [])}
    for number in sorted(set(found.versions) - known, key=version_key):
        locator = _locator(found, number, commit_of)
        if locator is None:
            missing.append(f"{found.id} {number}")
            continue
        versions.append({"version": number, **locator, "yanked": False})
    latest = latest_of(versions)
    title, fields = listing(tree, found, [str(v["version"]) for v in versions])
    line: dict[str, Any] = {"id": found.id, "kind": found.kind, "owner": found.owner}
    line["name"] = found.name
    if found.package:
        line["package"] = found.package
    line["title"] = title or old.get("title") or found.name
    line["tier"] = entries.tier_of(found.owner)
    if found.kind == "page":
        line["runtime"] = _runtime(tree, found, latest, old)
    line["latest"] = latest if latest is not None else old.get("latest", "")
    line["versions"] = versions
    if fields is not None:
        line.update(fields)
        hosts = _hosts(tree, found, latest or old.get("latest"))
        permissions = _permissions(tree, found, latest or old.get("latest"))
        if hosts:
            line["hosts"] = hosts
        if permissions:
            line["permissions"] = permissions
    return line


def is_v1(document: dict[str, Any] | None) -> bool:
    return document is not None and document.get("schema") == CATALOG_SCHEMA


def convert(old: dict[str, Any]) -> list[tuple[Key, dict[str, Any]]]:
    """The lines of a version 1 catalog as version 2 lines without locators, in their order: the
    title, the version numbers and the yank flags. A line of ``REPLACED`` is left out."""
    out: list[tuple[Key, dict[str, Any]]] = []
    for line in old.get("plugins", []):
        if not isinstance(line, dict) or v1_id(line) in REPLACED:
            continue
        versions = [
            {"version": str(v.get("version")), "yanked": bool(v.get("yanked", False))}
            for v in line.get("versions", [])
            if isinstance(v, dict)
        ]
        out.append((v1_identity(line), {"title": line.get("title"), "versions": versions}))
    return out


def generate(
    tree: Tree, old: dict[str, Any] | None, commit_of: CommitOf, missing: list[str]
) -> dict[str, Any]:
    """The catalog of ``tree`` on top of the existing document ``old`` (``revision`` and
    ``generated_at`` are left as ``old`` has them; ``stamp`` sets them)."""
    found, _stray = discover(tree)
    problems = [p for f in found for p in f.problems]
    if problems:
        raise Failed("; ".join(problems))
    if is_v1(old):
        old_lines = convert(old or {})
        by_found = {f.key for f in found}
        for key, _line in old_lines:
            if key not in by_found:
                raise Failed(
                    f"{show_key(key)}: a line of the version 1 catalog has no entry folder; "
                    "move the entry, or name what replaced it in REPLACED."
                )
    else:
        old_lines = [
            (line_key(line), line)
            for line in (old or {}).get("entries", [])
            if isinstance(line, dict)
        ]
    by_key = dict(old_lines)
    built: dict[Key, dict[str, Any]] = {}
    for item in found:
        if item.versions or item.key in by_key:
            built[item.key] = build_line(tree, item, by_key.get(item.key), commit_of, missing)
    lines = [built.pop(key, line) for key, line in old_lines]
    lines.extend(built[key] for key in sorted(built))
    document: dict[str, Any] = {"schema": CATALOG_SCHEMA_V2}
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


def parse(text: str, tree: Tree, folder_of: Callable[[str], str] = lambda f: f) -> None:
    """The core's ``parse_catalog`` over ``text``; a page's folders are read from ``tree`` (at
    ``folder_of(folder)``: the version 1 compatibility check reads them at their new place)."""

    def manifest_of(folder: str) -> str | None:
        return tree.text(f"{folder_of(folder)}/vth-plugin.json")

    parse_catalog(text, source_id=_SOURCE_ID, revision=tree.ref.replace("/", "-")[:128] or "x",
                  manifest_of=manifest_of)  # fmt: skip


def first_commit_of(repo: Path, ref: str) -> CommitOf:
    """The first commit of ``ref``'s first-parent history whose
    ``<entry>/<version>/pyproject.toml`` has the version: on ``main``, the merge commit that
    released it."""

    def find_commit(found: Found, version: str) -> str | None:
        path = f"{found.path}/{version}/{PROJECT}"
        listed = (
            git(repo, "rev-list", "--first-parent", "--reverse", ref, "--", path)
            .stdout.decode()
            .split()
        )
        for commit in listed:
            done = git(repo, "show", f"{commit}:{path}", check=False)
            if done.returncode != 0:
                continue
            try:
                project = tomllib.loads(done.stdout.decode("utf-8")).get("project", {})
            except (tomllib.TOMLDecodeError, UnicodeDecodeError):
                continue
            if isinstance(project, dict) and project.get("version") == version:
                return commit
        return None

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


# --------------------------------------------------- a version 1 catalog, before it is converted


def v1_layout(tree: Tree) -> bool:
    """Whether ``tree`` has the version 1 layout (``plugins/``, ``data/``, ``broker/`` ...)."""
    tops = set(V1_TOPS) - set(KINDS)
    return any(path.split("/", 1)[0] in tops for path in tree.paths)


def _v1_package_key(top: str, folder: str) -> Key:
    legacy = next((p for p in ids.LEGACY.values() if p.folder == f"{top}/{folder}"), None)
    kind = V1_KIND_OF[V1_TOPS[top]]  # type: ignore[index]
    if legacy is not None:
        return kind, legacy.owner, legacy.slug
    owner, _dot, slug = folder.partition(".")
    return kind, owner, slug


def released(tree: Tree) -> set[tuple[Key, str]]:
    """``(entry, version)`` of every version released at ``tree``, in either layout."""
    if not v1_layout(tree):
        found, _stray = discover(tree)
        return {(f.key, v) for f in found for v in f.versions}
    out: set[tuple[Key, str]] = set()
    manifests = {"js": "vth-plugin.json", "profile": "profile.yaml", "dataset": "dataset.json"}
    for path in tree.paths:
        parts = path.split("/")
        v1_kind = V1_TOPS.get(parts[0])
        if v1_kind in manifests and len(parts) == 5 and parts[4] == manifests[v1_kind]:
            if is_version(parts[3]):
                out.add(((V1_KIND_OF[v1_kind], parts[1], parts[2]), parts[3]))  # type: ignore[index]
        elif v1_kind == "profile" and len(parts) == 4 and parts[3] == "entry.json":
            prefix = "/".join(parts[:3]) + "/"
            has_version = any(
                p.startswith(prefix) and is_version(p[len(prefix) :].split("/", 1)[0])
                for p in tree.paths
            )
            if not has_version and built_in_profile(parts[1], parts[2]) is not None:
                out.add((("profile", parts[1], parts[2]), BUILT_IN_VERSION))
        elif v1_kind in ("source", "execution", "connector") and len(parts) == 3:
            if parts[2] == PROJECT:
                version = _project(tree, path).get("project", {}).get("version")
                if isinstance(version, str) and is_version(version):
                    out.add((_v1_package_key(parts[0], parts[1]), version))
    return out


def v1_unlisted(tree: Tree, old: dict[str, Any]) -> list[str]:
    """The versions released at ``tree`` that the version 1 catalog ``old`` has no line for."""
    listed = {
        (v1_identity(line), str(v.get("version")))
        for line in old.get("plugins", [])
        if isinstance(line, dict)
        for v in line.get("versions", [])
        if isinstance(v, dict)
    }
    return [
        f"{show_key(key)} {version}: the released version has no line in {CATALOG_PATH}."
        for key, version in sorted(released(tree) - listed)
    ]


# ------------------------------------------------------------------------------------ main


def run(repo: Path, ref: str, *, check: bool, now: datetime | None = None) -> list[str]:
    """Write (or with ``check`` compare) the catalog; the problems found."""
    if not ref_exists(repo, ref):
        raise Failed(f"the ref {ref} does not exist; fetch it first.")
    tree = Tree(repo, ref)
    old = read_catalog(repo)
    missing: list[str] = []
    if check:
        if is_v1(old):
            return v1_unlisted(tree, old or {})
        want = generate(tree, old, lambda _found, _version: None, missing)
        problems = [f"{m}: the released version has no line in {CATALOG_PATH}." for m in missing]
        return problems or differences(want, old)
    want = generate(tree, old, first_commit_of(repo, ref), missing)
    if missing:
        return [f"{m}: no commit of {ref} carries this version." for m in missing]
    if old is not None and same(want, old):
        return []
    document = stamp(want, old, now or datetime.now(UTC))
    text = dumps(document)
    try:
        parse(text, tree)
    except ConfigError as exc:
        return [f"the generated catalog is refused by the core: {exc}"]
    (repo / CATALOG_PATH).write_text(text, encoding="utf-8")
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="build_catalog.py", description="Write or check index.json from the folders."
    )
    parser.add_argument("--ref", default="HEAD", help="The git ref to read (default HEAD).")
    parser.add_argument("--check", action="store_true", help="Compare; write nothing.")
    parser.add_argument("--repo", type=Path, default=ROOT, help="The repository (default: here).")
    args = parser.parse_args(argv)
    try:
        problems = run(args.repo.resolve(), check_ref(args.ref), check=args.check)
    except Failed as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    for problem in problems:
        sys.stdout.write(f"{problem}\n")
    if problems:
        return 1
    if args.check:
        sys.stdout.write(f"{CATALOG_PATH} lists every version released at {args.ref}.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
