"""Write ``index.json``, the catalog of this repository, from its folders (Spec 41 section 15).

    python scripts/build_catalog.py [--ref REF] [--check] [--repo DIR]

One generator for every kind. It reads the entries at the git ref ``REF`` (default ``HEAD``):

* ``data|execution|broker/<owner>.<slug>/`` (and the seven legacy folders): a package; its version
  is ``[project].version`` of ``pyproject.toml`` and a new version's line names the commit that
  carries it (the first commit of the first-parent history of ``REF`` whose ``pyproject.toml``
  has that version: on ``main``, the merge commit that released it);
* ``plugins|profiles|datasets/<owner>/<name>/<version>/``: a copy kind; each version folder that
  holds its manifest (``vth-plugin.json``, ``profile.yaml``, ``dataset.json``) is a version;
* ``profiles/equitysi/<name>/`` with no version folder, where ``<name>`` with ``-`` read as ``_``
  is the ``market_id`` of a profile the core ships: a built-in profile. Its one version,
  ``BUILT_IN_VERSION``, has the locator ``built_in: <market_id>`` and no folder (Spec 41
  section 17: a built-in profile has no ``profile.yaml``, so no copy can drift from the core).

It keeps every line of the existing ``index.json`` as it is (a line is only ever appended; a
pull request may flip ``yanked``), appends a line for every version that has none, recomputes
``latest``, writes the derived fields (``id``, ``owner``, ``slug``, ``tier``, and on every JS
line ``runtime``, ``iframe`` or ``worker`` from the latest manifest) and the entry fields of
``entry.json`` (``extensions/entry.py``), adds one to ``revision`` and sets ``generated_at``.
A native package's line lists the prebuilt wheels the tree holds for its versions,
``wheels/<id>/<version>/<file>.whl`` (written by the ``catalog.yml`` workflow only), as
``wheels: [{file, platform, sha256, bytes}]`` (scripts/wheels.py); a line with none has no
``wheels``.
The result is parsed by the core's own ``parse_catalog`` before it is written. Nothing is
written when nothing but ``revision`` and ``generated_at`` would change.

``--check`` writes nothing: it exits 1 when a version released at ``REF`` has no line, or when
``index.json`` differs from what the generator writes at ``REF`` (a stale or hand-edited
catalog; a JS line without ``runtime`` is read as ``iframe``, as the core reads it), and 0
otherwise. Only the ``catalog.yml`` workflow writes ``index.json`` on ``main``.

It runs ``git`` (read-only) and nothing else: no network. Exit 0 ok, 1 a check failed, 2 usage.
"""

from __future__ import annotations

import argparse
import copy
import importlib.resources
import json
import os
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from vector_trading.errors import ConfigError
from vector_trading.extensions import entry as entries
from vector_trading.extensions import ids
from vector_trading.extensions.catalog import CATALOG_SCHEMA, parse_catalog, version_key
from vector_trading.extensions.contracts import CATALOG_PATH, parse_dataset
from vector_trading.extensions.manifest import (
    JS_RUNTIMES,
    parse_js_manifest,
    parse_package_manifest,
)
from wheels import WHEELS_DIR
from wheels import listing as wheel_listing

ROOT: Final = Path(__file__).resolve().parent.parent

#: The top folder of each package kind and of each copy kind (``contracts.CATALOG_KIND_FOLDER``).
PACKAGE_TOPS: Final = {"data": "source", "execution": "execution", "broker": "connector"}
COPY_TOPS: Final = {"plugins": "js", "profiles": "profile", "datasets": "dataset"}
#: The manifest that makes a folder ``<version>/`` of a copy kind a version.
MANIFEST_OF: Final = {"js": "vth-plugin.json", "profile": "profile.yaml", "dataset": "dataset.json"}

#: Entries allowed to lack their entry files (``entry.json``, ``DESCRIPTION.txt``,
#: ``CHANGELOG.md``, cover and screenshots) for now. PLG-31 wrote them for every entry and emptied
#: it; an entry listed here that has an ``entry.json`` is checked in full.
PENDING_ENTRIES: Final[tuple[str, ...]] = ()

#: The one version of a built-in profile entry (a built-in has exactly one, so it never changes).
BUILT_IN_VERSION: Final = "1.0.0"

_SOURCE_ID: Final = "vth-community"
_GIT_TIMEOUT: Final = 120
_IGNORED_KEYS: Final = ("revision", "generated_at")


class Failed(Exception):
    """A rule the repository breaks; the message says which."""


# ------------------------------------------------------------------------------------- git


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    """``git -C repo args`` with no user or system configuration, hooks or prompts."""
    exe = shutil.which("git")
    if exe is None:
        raise Failed("git is not installed.")
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(repo),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "LC_ALL": "C",
    }
    done = subprocess.run(
        [exe, "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-C", str(repo),
         *args],
        capture_output=True, timeout=_GIT_TIMEOUT, env=env, check=False,
    )  # fmt: skip
    if check and done.returncode != 0:
        message = done.stderr.decode("utf-8", "replace").strip()[:300]
        raise Failed(f"git {' '.join(args[:3])} failed: {message}")
    return done


def ref_exists(repo: Path, ref: str) -> bool:
    return (
        git(repo, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}", check=False).returncode == 0
    )


def check_ref(ref: str) -> str:
    if not ref or ref.startswith("-") or any(c.isspace() for c in ref):
        raise Failed(f"{ref!r} is not a git ref.")
    return ref


class Tree:
    """The files of the repository at one git ref: paths and their bytes."""

    def __init__(self, repo: Path, ref: str) -> None:
        self.repo = repo
        self.ref = check_ref(ref)
        listed = git(repo, "ls-tree", "-r", "-z", "--name-only", f"{ref}^{{tree}}").stdout
        self.paths: tuple[str, ...] = tuple(
            p.decode("utf-8", "surrogateescape") for p in listed.split(b"\0") if p
        )
        self._cache: dict[str, bytes | None] = {}

    def read(self, path: str) -> bytes | None:
        if path not in self._cache:
            done = git(self.repo, "cat-file", "blob", f"{self.ref}:{path}", check=False)
            self._cache[path] = done.stdout if done.returncode == 0 else None
        return self._cache[path]

    def text(self, path: str) -> str | None:
        data = self.read(path)
        try:
            return None if data is None else data.decode("utf-8")
        except UnicodeDecodeError:
            return None

    def under(self, folder: str) -> dict[str, bytes]:
        """Every file under ``folder``, by its path relative to it."""
        prefix = folder.rstrip("/") + "/"
        out: dict[str, bytes] = {}
        for path in self.paths:
            if path.startswith(prefix):
                data = self.read(path)
                if data is not None:
                    out[path[len(prefix) :]] = data
        return out


class WorkTree(Tree):
    """The files of the working tree that git tracks or would track (ignored files left out)."""

    def __init__(self, repo: Path) -> None:
        self.repo = repo
        self.ref = "worktree"
        listed = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard").stdout
        self.paths = tuple(
            p
            for p in sorted(
                {x.decode("utf-8", "surrogateescape") for x in listed.split(b"\0") if x}
            )
            if (repo / p).is_file() and not (repo / p).is_symlink()
        )
        self._cache = {}

    def read(self, path: str) -> bytes | None:
        if path not in self._cache:
            target = self.repo / path
            self._cache[path] = target.read_bytes() if target.is_file() else None
        return self._cache[path]


# ---------------------------------------------------------------------------------- entries


@dataclass
class Found:
    """One entry folder of the repository."""

    kind: str
    path: str  # the entry folder: data/okx, execution/kimnt93.ppo, plugins/equitysi/yahoo-chart
    owner: str
    name: str  # the distribution name of a package, the folder name of a copy kind
    slug: str
    legacy: bool = False
    versions: tuple[str, ...] = ()
    built_in: str | None = None  # the market id of a built-in profile
    problems: list[str] = field(default_factory=list)

    @property
    def copy(self) -> bool:
        return self.kind in MANIFEST_OF

    @property
    def id(self) -> str:
        return f"{self.owner}/{self.name}" if self.copy else f"{self.owner}.{self.slug}"


def entry_folders(paths: Iterable[str]) -> tuple[dict[str, str], list[str]]:
    """``({entry folder: catalog kind}, stray paths)`` of the repository's kind folders."""
    folders: dict[str, str] = {}
    stray: list[str] = []
    for path in paths:
        parts = path.split("/")
        if parts[0] in PACKAGE_TOPS:
            if len(parts) < 3:
                stray.append(path)
            else:
                folders["/".join(parts[:2])] = PACKAGE_TOPS[parts[0]]
        elif parts[0] in COPY_TOPS:
            if len(parts) < 4:
                stray.append(path)
            else:
                folders["/".join(parts[:3])] = COPY_TOPS[parts[0]]
    return folders, stray


def core_profiles() -> frozenset[str]:
    """The ``market_id`` of every profile the installed core ships (``vector_trading/profiles``)."""
    folder = importlib.resources.files("vector_trading.profiles")
    return frozenset(
        item.name.removesuffix(".yaml") for item in folder.iterdir() if item.name.endswith(".yaml")
    )


def built_in_profile(owner: str, name: str) -> str | None:
    """The ``market_id`` a profile entry ``<owner>/<name>`` stands for when it is a built-in: an
    official entry whose name, ``-`` read as ``_``, is a profile of the core. ``None`` otherwise."""
    market = name.replace("-", "_")
    if owner != ids.MAINTAINER_OWNER or market not in core_profiles():
        return None
    return market


def _project(tree: Tree, folder: str) -> dict[str, Any]:
    text = tree.text(f"{folder}/pyproject.toml")
    if text is None:
        return {}
    try:
        project = tomllib.loads(text).get("project", {})
    except tomllib.TOMLDecodeError:
        return {}
    return project if isinstance(project, dict) else {}


def find(tree: Tree, folder: str, kind: str) -> Found:
    """The entry in ``folder`` of ``kind``; its ``problems`` say what breaks the id rules."""
    if kind in MANIFEST_OF:
        _, owner, name = folder.split("/")
        found = Found(kind, folder, owner, name, name)
        try:
            ids.check_owner(owner, maintainer=True)
            ids.check_js_name(name)
        except ConfigError as exc:
            found.problems.append(f"{folder}: {exc}")
        manifest = MANIFEST_OF[kind]
        numbers = {
            p[len(folder) + 1 :].split("/", 1)[0]
            for p in tree.paths
            if p.startswith(f"{folder}/") and p.endswith(f"/{manifest}") and p.count("/") == 4
        }
        found.versions = tuple(sorted((v for v in numbers if _is_version(v)), key=version_key))
        if kind == "profile" and not found.versions and not found.problems:
            found.built_in = built_in_profile(owner, name)
            if found.built_in is not None:
                found.versions = (BUILT_IN_VERSION,)
        return found
    top, base = folder.split("/")
    project = _project(tree, folder)
    name = project.get("name") if isinstance(project.get("name"), str) else base
    version = project.get("version")
    legacy = next((p for p in ids.LEGACY.values() if p.folder == folder), None)
    if legacy is not None:
        found = Found(kind, folder, ids.MAINTAINER_OWNER, legacy.name, legacy.slug, legacy=True)
        if ids.pip_key(str(name)) != ids.pip_key(legacy.name):
            found.problems.append(f"{folder}: [project].name must stay {legacy.name}.")
    else:
        owner, dot, slug = base.partition(".")
        found = Found(kind, folder, owner, base, slug)
        if not dot:
            found.problems.append(f"{folder}: a package folder is {top}/<owner>.<slug>.")
        else:
            try:
                ids.check_owner(owner, maintainer=True)
                ids.check_slug(slug)
            except ConfigError as exc:
                found.problems.append(f"{folder}: {exc}")
            if ids.pip_key(str(name)) != ids.pip_key(base):
                found.problems.append(f"{folder}: [project].name must be the id {base}.")
    if tree.read(f"{folder}/pyproject.toml") is None:
        found.problems.append(f"{folder}: pyproject.toml is missing.")
    if isinstance(version, str) and _is_version(version):
        found.versions = (version,)
    else:
        found.problems.append(f"{folder}: [project].version is not a version.")
    return found


def discover(tree: Tree) -> tuple[list[Found], list[str]]:
    """Every entry of the tree, sorted by id, and the paths that sit in no entry folder."""
    folders, stray = entry_folders(tree.paths)
    found = [find(tree, folder, kind) for folder, kind in folders.items()]
    return sorted(found, key=lambda f: f.id), stray


def _is_version(text: str) -> bool:
    try:
        version_key(text)
    except ConfigError:
        return False
    return True


# ---------------------------------------------------------------------------------- lines


def line_id(line: dict[str, Any]) -> str:
    """The id of a catalog line, with the defaults of a line written before the namespace."""
    kind = line.get("kind", "js")
    owner = line.get("owner", ids.MAINTAINER_OWNER)
    if kind in MANIFEST_OF:
        return f"{owner}/{line.get('name')}"
    legacy = ids.legacy_package(str(line.get("name", "")))
    slug = line.get("slug") or (legacy.slug if legacy else line.get("name"))
    return f"{owner}.{slug}"


def latest_of(versions: list[dict[str, Any]]) -> str | None:
    releases = [
        v["version"]
        for v in versions
        if not v.get("yanked", False) and "-" not in str(v.get("version"))
    ]
    return max(releases, key=version_key) if releases else None


def _hosts(tree: Tree, found: Found, latest: str | None, old: dict[str, Any]) -> list[str]:
    """The hosts of the latest version (advisory; the install review reads the manifest at the
    pinned commit): ``https://`` URLs, and for a plugin every origin of its ``connect``, its
    ``wss://`` origins included (the core's listing takes them for a JS line). With no version
    that is not yanked, the old line's latest."""
    if latest is None:
        latest = old.get("latest") or None
    if found.copy and latest is not None:
        text = tree.text(f"{found.path}/{latest}/{MANIFEST_OF[found.kind]}") or ""
        try:
            if found.kind == "js":
                return sorted(set(parse_js_manifest(text).connect))
            if found.kind == "dataset":
                return sorted(set(parse_dataset(text).hosts))
        except ConfigError:
            return []
        return []
    if not found.copy:
        text = tree.text(f"{found.path}/pyproject.toml") or ""
        try:
            hosts = parse_package_manifest(text).hosts
        except ConfigError:
            return []
        return sorted({h if h.startswith("https://") else f"https://{h}" for h in hosts})
    return []


def _permissions(
    tree: Tree, found: Found, latest: str | None, old: dict[str, Any]
) -> list[str]:
    """The permissions of the latest manifest; with no version that is not yanked, the old line's
    latest."""
    if latest is None:
        latest = old.get("latest") or None
    if found.kind != "js" or latest is None:
        return []
    try:
        manifest = parse_js_manifest(tree.text(f"{found.path}/{latest}/vth-plugin.json") or "")
    except ConfigError:
        return []
    return sorted(manifest.permissions)


def _runtime(tree: Tree, found: Found, latest: str | None, old: dict[str, Any]) -> str:
    """A JS line's ``runtime``: the one of its latest manifest (``iframe`` when the manifest says
    none), else the old line's, else ``iframe``. The core refuses a line whose runtime is not the
    latest manifest's, and reads a line without one as ``iframe``."""
    if latest is not None:
        try:
            path = f"{found.path}/{latest}/vth-plugin.json"
            return parse_js_manifest(tree.text(path) or "").runtime
        except ConfigError:
            pass
    stated = old.get("runtime")
    return stated if stated in JS_RUNTIMES else "iframe"


def _title(tree: Tree, found: Found, old: dict[str, Any]) -> str:
    text = tree.text(f"{found.path}/entry.json")
    if text is not None:
        try:
            document = json.loads(text)
        except ValueError:
            document = {}
        if isinstance(document, dict) and isinstance(document.get("title"), str):
            return document["title"]
    if "title" in old:
        return str(old["title"])
    if found.kind == "js" and found.versions:
        try:
            path = f"{found.path}/{found.versions[-1]}/vth-plugin.json"
            return parse_js_manifest(tree.text(path) or "").title
        except ConfigError:
            pass
    return found.name


def listing(tree: Tree, found: Found, versions: list[str]) -> dict[str, Any] | None:
    """The entry fields of the line (``entry.check_entry``), or ``None`` for a pending entry
    without ``entry.json``. ``Failed`` when the entry breaks the template.

    The generator writes what the folders hold; the gate on missing entry files is
    ``validate_catalog.py`` and ``check_entry.py`` (``PENDING_ENTRIES``). So an entry without
    ``entry.json`` has a line without the entry fields, as the lines of ``main`` before PLG-31 have,
    and ``--check --ref <BASE>`` still reads such a base."""
    files = tree.under(found.path)
    if "entry.json" not in files:
        return None
    try:
        checked = entries.check_entry(
            found.kind, files, versions, built_in=found.built_in is not None, base=found.path
        )
    except ConfigError as exc:
        raise Failed(f"{found.path}: {exc}") from exc
    item = checked.listing
    out: dict[str, Any] = {
        "summary": item.summary,
        "tags": list(item.tags),
        "license": item.license,
        "support_url": item.support_url,
        "cover": {"path": item.cover.path, "sha256": item.cover.sha256, "bytes": item.cover.bytes},
        "screenshots": [
            {"path": s.path, "sha256": s.sha256, "bytes": s.bytes, "alt": s.alt}
            for s in item.screenshots
        ],
    }
    return out


CommitOf = Callable[[Found, str], str | None]


def build_line(
    tree: Tree, found: Found, old: dict[str, Any] | None, commit_of: CommitOf, missing: list[str]
) -> dict[str, Any]:
    """The catalog line of ``found``: the old line's versions kept as they are, a line appended
    for each new version (``missing`` names the ones ``commit_of`` cannot place)."""
    old = copy.deepcopy(old or {})
    versions: list[dict[str, Any]] = list(old.get("versions", []))
    known = {str(v.get("version")) for v in versions}
    for number in sorted(set(found.versions) - known, key=version_key):
        if found.built_in is not None:
            versions.append({"version": number, "built_in": found.built_in, "yanked": False})
            continue
        if found.copy:
            versions.append(
                {"version": number, "folder": f"{found.path}/{number}", "yanked": False}
            )
            continue
        commit = commit_of(found, number)
        if commit is None:
            missing.append(f"{found.id} {number}")
            continue
        versions.append({"version": number, "commit": commit, "yanked": False})
    latest = latest_of(versions)
    line: dict[str, Any] = {"id": found.id, "owner": found.owner}
    if not found.copy:
        line["slug"] = found.slug
    line["name"] = found.name
    line["title"] = _title(tree, found, old)
    line["kind"] = found.kind
    if found.kind == "js":
        line["runtime"] = _runtime(tree, found, latest, old)
    line["tier"] = entries.tier_of(found.owner)
    if not found.copy:
        line["folder"] = found.path
    line["latest"] = latest if latest is not None else old.get("latest", "")
    line["versions"] = versions
    fields = listing(tree, found, [str(v["version"]) for v in versions])
    if fields is not None:
        line.update(fields)
        hosts = _hosts(tree, found, latest, old)
        permissions = _permissions(tree, found, latest, old)
        if hosts:
            line["hosts"] = hosts
        if permissions:
            line["permissions"] = permissions
    if not found.copy:
        paths = tuple(p for p in tree.paths if p.startswith(f"{WHEELS_DIR}/{found.id}/"))
        listed = wheel_listing(paths, tree.read, found.id, [str(v["version"]) for v in versions])
        if listed:
            line["wheels"] = listed
    return line


def generate(
    tree: Tree, old: dict[str, Any] | None, commit_of: CommitOf, missing: list[str]
) -> dict[str, Any]:
    """The catalog of ``tree`` on top of the existing document ``old`` (``revision`` and
    ``generated_at`` are left as ``old`` has them; ``stamp`` sets them)."""
    found, _stray = discover(tree)
    problems = [p for f in found for p in f.problems]
    if problems:
        raise Failed("; ".join(problems))
    old_lines = list((old or {}).get("plugins", []))
    by_id = {line_id(line): line for line in old_lines if isinstance(line, dict)}
    built: dict[str, dict[str, Any]] = {}
    for item in found:
        if item.versions or item.id in by_id:
            built[item.id] = build_line(tree, item, by_id.get(item.id), commit_of, missing)
    lines: list[dict[str, Any]] = []
    for line in old_lines:
        key = line_id(line) if isinstance(line, dict) else ""
        lines.append(built.pop(key, line))
    lines.extend(built[key] for key in sorted(built))
    document: dict[str, Any] = {"schema": CATALOG_SCHEMA}
    for key in _IGNORED_KEYS:
        if old is not None and key in old:
            document[key] = old[key]
    document["plugins"] = lines
    return document


def stamp(document: dict[str, Any], old: dict[str, Any] | None, now: datetime) -> dict[str, Any]:
    out = {"schema": document["schema"]}
    previous = (old or {}).get("revision", 0)
    out["revision"] = (previous if isinstance(previous, int) else 0) + 1
    out["generated_at"] = now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    out["plugins"] = document["plugins"]
    return out


def same(a: dict[str, Any] | None, b: dict[str, Any] | None) -> bool:
    """Equal apart from ``revision`` and ``generated_at``."""
    strip = lambda d: {k: v for k, v in (d or {}).items() if k not in _IGNORED_KEYS}  # noqa: E731
    return strip(a) == strip(b)


def dumps(document: dict[str, Any]) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def parse(text: str, tree: Tree) -> None:
    """The core's ``parse_catalog`` over ``text``; JS folders are read from ``tree``."""

    def manifest_of(folder: str) -> str | None:
        return tree.text(f"{folder}/vth-plugin.json")

    parse_catalog(text, source_id=_SOURCE_ID, revision=tree.ref.replace("/", "-")[:128] or "x",
                  manifest_of=manifest_of)  # fmt: skip


def first_commit_of(repo: Path, ref: str) -> CommitOf:
    """The first commit of ``ref``'s first-parent history whose ``<folder>/pyproject.toml`` has
    the version: on ``main``, the merge commit that released it."""

    def find_commit(found: Found, version: str) -> str | None:
        listed = git(
            repo, "rev-list", "--first-parent", "--reverse", ref, "--",
            f"{found.path}/pyproject.toml",
        ).stdout.decode().split()  # fmt: skip
        for commit in listed:
            done = git(repo, "show", f"{commit}:{found.path}/pyproject.toml", check=False)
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


def _as_read(line: dict[str, Any]) -> dict[str, Any]:
    """``line`` as the core reads it: a JS line without ``runtime`` is an ``iframe`` one, so a
    catalog written before the generator wrote ``runtime`` is not stale for an iframe plugin."""
    if line.get("kind", "js") != "js" or "runtime" in line:
        return line
    return {**line, "runtime": "iframe"}


def differences(want: dict[str, Any], have: dict[str, Any] | None) -> list[str]:
    """What ``have`` (the file) would need to become ``want`` (the generator's), per line."""
    have = have or {}
    out: list[str] = []
    want_lines = {line_id(x): x for x in want.get("plugins", [])}
    have_lines = {line_id(x): _as_read(x) for x in have.get("plugins", []) if isinstance(x, dict)}
    for key, line in want_lines.items():
        current = have_lines.get(key)
        if current is None:
            out.append(f"{key}: has no line in {CATALOG_PATH}.")
            continue
        fields = sorted(k for k in set(line) | set(current) if line.get(k) != current.get(k))
        if fields:
            out.append(f"{key}: {', '.join(fields)} differ from what the generator writes.")
    if not out and [line_id(x) for x in want.get("plugins", [])] != list(have_lines):
        out.append(f"the lines of {CATALOG_PATH} are not in the generator's order.")
    return out


def run(repo: Path, ref: str, *, check: bool, now: datetime | None = None) -> list[str]:
    """Write (or with ``check`` compare) the catalog; the problems found."""
    if not ref_exists(repo, ref):
        raise Failed(f"the ref {ref} does not exist; fetch it first.")
    tree = Tree(repo, ref)
    old = read_catalog(repo)
    missing: list[str] = []
    if check:
        want = generate(tree, old, lambda _found, _version: None, missing)
        problems = [f"{m}: the released version has no line in {CATALOG_PATH}." for m in missing]
        if not problems:
            problems = differences(want, old)
        return problems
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
        sys.stdout.write(f"{CATALOG_PATH} is what the generator writes at {args.ref}.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
