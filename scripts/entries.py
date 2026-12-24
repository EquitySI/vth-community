"""The layout of the repository, shared by every script (Spec 41 sections 1.1, 15.6 and 17).

Every entry is ``<kind>/<owner>/<name>/`` for one of the five kinds (``KINDS``): its listing is
``README.md`` (YAML front matter and a markdown description) with its images in ``assets/``, and
its code is in ``src/``; a version is a release tag, never a folder:

* ``page``: ``src/vth-plugin.json`` and the page's files;
* ``profile``: ``src/profile.yaml`` (and its ``assets/``); an official profile whose name is a
  profile the core ships has no ``src/``: it is built in;
* ``dataset``: ``src/dataset.json`` (a recipe), or a Python source package;
* ``connector``, ``execution``: a Python package (``pyproject.toml``, ``src/``, ``tests/``).

The entries the catalog already lists still have the former layout, the same files in one folder
``<version>/`` per released version, until #40 and #41. The core's checker reads that layout only,
so a **bridge** gives an entry with ``src/`` such a folder in the checker's scratch copy
(``bridge_version``, ``stage``), named by the newest ``changelog`` note. #40 removes the bridge.

A template is ``_template/<kind>/``, an entry of the example identity of ``TEMPLATES``; the core
skips the placeholder rule under a path part named ``_template``.

The core checker reads a package in the version 1 form: one folder ``<v1 top>/<owner>.<slug>``
(``data/okx`` for a legacy package) with ``pyproject.toml`` at its root. ``stage`` writes that
form for one version of a package entry: the version folder's files with the entry's own files
(``README.md``, ``assets/``) over them, so the same rules judge the same files. An entry with
``src/`` has that form already.

This module also holds git, the trees the scripts read (a ref, or the working tree as git would
publish it), and the map from a version 1 catalog line to its version 2 entry. It runs ``git``
read-only and opens no network connection.
"""

from __future__ import annotations

import importlib.resources
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.catalog import version_key
from vector_trading.extensions.contracts import (
    CATALOG_KIND_FOLDER,
    FOLDER_OF_KIND,
    PACKAGE_PLUGIN_KINDS,
    PLUGIN_KINDS,
    V1_KIND_OF,
    plugin_kind,
)
from vector_trading.lazy import yaml

ROOT: Final = Path(__file__).resolve().parent.parent

#: The five kinds, each the top folder of its entries.
KINDS: Final = PLUGIN_KINDS
#: The kinds whose versions may be Python packages (``dataset`` may also be a recipe).
PACKAGE_KINDS: Final = PACKAGE_PLUGIN_KINDS
#: The manifest that makes a folder ``<version>/`` a version of a copy kind.
COPY_MANIFEST: Final = {
    "page": "vth-plugin.json",
    "profile": "profile.yaml",
    "dataset": "dataset.json",
}
PROJECT: Final = "pyproject.toml"
LISTING: Final = "README.md"
#: The folder that holds an entry's code.
SOURCE: Final = "src"
#: The one version of a built-in profile (it has no folder, so it never changes).
BUILT_IN_VERSION: Final = "1.0.0"

TEMPLATE_DIR: Final = "_template"
#: The example identity each template is written for: (owner, name). `make new` replaces every
#: spelling of it with the new entry's.
TEMPLATES: Final[dict[str, tuple[str, str]]] = {k: ("your-login", f"my-{k}") for k in KINDS}
#: Build folders a template copy leaves out (a local pip or npm run makes them).
BUILD_FOLDERS: Final = ("node_modules", "__pycache__", "build", "dist", ".pytest_cache")


def is_build_output(parts: tuple[str, ...]) -> bool:
    """Whether a path (its ``parts``) lies in what a local build made: a build folder or the
    ``*.egg-info`` of a setuptools build."""
    return bool(set(BUILD_FOLDERS) & set(parts)) or any(p.endswith(".egg-info") for p in parts)


#: The top folder of each version 1 catalog kind, and back (Spec 41 section 15.1).
V1_TOPS: Final = {top: kind for kind, top in CATALOG_KIND_FOLDER.items()}

_GIT_TIMEOUT: Final = 120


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


# --------------------------------------------------------------------------------- entries


def is_version(text: str) -> bool:
    try:
        version_key(text)
    except ConfigError:
        return False
    return True


def kind_of(text: str) -> str:
    """The kind ``text`` names: one of the five, or a former name of one (``plugin`` is a page,
    ``data`` a dataset, ``broker`` a connector)."""
    return plugin_kind(text)


@dataclass(frozen=True)
class Entry:
    """One entry folder: its kind, its path from the repository root and its identity."""

    kind: str
    path: str
    owner: str
    name: str

    @property
    def template(self) -> bool:
        return self.path.split("/", 1)[0] == TEMPLATE_DIR

    @property
    def legacy(self) -> ids.LegacyPackage | None:
        """The legacy package this entry is (``connector/equitysi/connectors``), or ``None``."""
        if self.template:
            return None
        return next((p for p in ids.LEGACY.values() if p.entry_folder == self.path), None)

    @property
    def id(self) -> str:
        return f"{self.owner}/{self.name}"


def locate(path: str) -> Entry | None:
    """The entry that ``path`` (from the repository root, ``/`` separated) sits in, or ``None``."""
    parts = [p for p in path.strip("/").split("/") if p not in ("", ".")]
    if len(parts) >= 2 and parts[0] == TEMPLATE_DIR and parts[1] in TEMPLATES:
        owner, name = TEMPLATES[parts[1]]
        return Entry(parts[1], "/".join(parts[:2]), owner, name)
    if len(parts) < 3 or parts[0] not in KINDS:
        return None
    return Entry(parts[0], "/".join(parts[:3]), parts[1], parts[2])


def every_entry(root: Path = ROOT) -> list[Entry]:
    """Every entry folder in the working tree and every template, sorted by path."""
    found: dict[str, Entry] = {}
    for kind in TEMPLATES:
        if (root / TEMPLATE_DIR / kind).is_dir():
            entry = locate(f"{TEMPLATE_DIR}/{kind}")
            if entry is not None:
                found[entry.path] = entry
    for kind in KINDS:
        for folder in sorted((root / kind).glob("*/*")):
            if folder.is_dir() and not folder.name.startswith("."):
                entry = locate(folder.relative_to(root).as_posix())
                if entry is not None:
                    found[entry.path] = entry
    return [found[k] for k in sorted(found)]


def in_src(folder: Path) -> bool:
    """Whether the entry in ``folder`` keeps its code in ``src/``: a manifest in it, or a
    ``pyproject.toml`` beside it."""
    return (folder / PROJECT).is_file() or any(
        (folder / SOURCE / name).is_file() for name in COPY_MANIFEST.values()
    )


def bridge_version(folder: Path) -> str | None:
    """The bridge: the version of an entry with ``src/``, which the core's checker reads from a
    folder's name. It is the newest ``changelog`` note of ``README.md``; ``None`` when the entry
    has no ``src/`` or no such note (the checker then names what is wrong with the listing)."""
    listing = folder / LISTING
    if not in_src(folder) or not listing.is_file():
        return None
    front = re.match(r"---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", listing.read_text("utf-8"), re.DOTALL)
    try:
        fields = yaml.safe_load(front[1]) if front else None
    except yaml.YAMLError:
        return None
    notes = fields.get("changelog") if isinstance(fields, dict) else None
    if not isinstance(notes, dict):
        return None
    known = [v for v in notes if isinstance(v, str) and is_version(v)]
    return max(known, key=version_key, default=None)


def versions(folder: Path) -> list[str]:
    """The versions of the entry in ``folder``, lowest first: its version folders (a manifest or a
    ``pyproject.toml`` in each), or, by the bridge, the one version of an entry with ``src/``."""
    folders = version_folders(folder)
    bridged = None if folders else bridge_version(folder)
    return folders if bridged is None else [bridged]


def version_folders(folder: Path) -> list[str]:
    """The version folders of an entry in the former layout, lowest first."""
    found = (
        [
            child.name
            for child in folder.iterdir()
            if child.is_dir()
            and is_version(child.name)
            and any((child / name).is_file() for name in (PROJECT, *COPY_MANIFEST.values()))
        ]
        if folder.is_dir()
        else []
    )
    return sorted(found, key=version_key)


def is_package(entry: Entry, folder: Path) -> bool:
    """Whether the entry's versions are Python packages (a connector, an execution algorithm or a
    dataset source, not a recipe)."""
    if entry.kind not in PACKAGE_KINDS:
        return False
    return (
        entry.kind != "dataset"
        or (folder / PROJECT).is_file()
        or any((folder / v / PROJECT).is_file() for v in version_folders(folder))
    )


def package_source(folder: Path, version: str) -> Path:
    """Where a package's ``pyproject.toml`` is: the entry itself when its code is in ``src/``, else
    its version folder."""
    return folder if in_src(folder) else folder / version


def both_layouts(folder: Path) -> str | None:
    """What is wrong with an entry that has ``src/`` and a version folder too, else ``None``: only
    one of them would be checked."""
    old = version_folders(folder)
    if not old or not in_src(folder):
        return None
    return (
        f"ENT-FILE {old[0]}/:0 the entry has {SOURCE}/ and the version folder {old[0]}/. Keep the "
        f"code in {SOURCE}/ only: a version is a release tag, never a folder."
    )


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


def built_in(entry: Entry, root: Path = ROOT) -> str | None:
    """The ``market_id`` of a built-in profile entry (no ``profile.yaml`` of its own), else
    ``None``."""
    folder = root / entry.path
    if entry.kind != "profile" or entry.template or in_src(folder) or version_folders(folder):
        return None
    return built_in_profile(entry.owner, entry.name)


# ------------------------------------------------------------------------------- the stage


def published(root: Path, path: str) -> list[str] | None:
    """The files under ``path`` that git tracks or would track (what a commit publishes; ignored
    files such as caches are left out), relative to ``path``; ``None`` when ``root`` is not the
    top of a git checkout (a folder inside another checkout is read as it is)."""
    top = git(root, "rev-parse", "--show-toplevel", check=False)
    if top.returncode != 0 or Path(top.stdout.decode().strip()).resolve() != root.resolve():
        return None
    done = git(
        root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", path,
        check=False,
    )  # fmt: skip
    if done.returncode != 0:
        return None
    prefix = path.rstrip("/") + "/"
    return [
        p[len(prefix) :]
        for p in (x.decode("utf-8", "surrogateescape") for x in done.stdout.split(b"\0") if x)
        if p.startswith(prefix)
    ]


def _files(entry: Entry, root: Path) -> list[str]:
    folder = root / entry.path
    listed = None if entry.template else published(root, entry.path)
    if listed is None:
        listed = [
            p.relative_to(folder).as_posix()
            for p in sorted(folder.rglob("*"))
            if (p.is_file() or p.is_symlink()) and not is_build_output(p.relative_to(folder).parts)
        ]
    return listed


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink() or target.exists():
        target.unlink()
    if source.is_symlink():  # kept a link, so the checker's link rule sees it
        os.symlink(os.readlink(source), target)
    elif source.is_file():
        shutil.copy2(source, target)


def package_folder(entry: Entry) -> str:
    """Where the core reads one version of a package entry: ``<v1 top>/<owner>.<name>``, or the
    folder of a legacy package (``broker/connectors``)."""
    legacy = entry.legacy
    if legacy is not None:
        return legacy.folder
    return f"{FOLDER_OF_KIND[entry.kind]}/{entry.owner}.{entry.name}"


def stage(entry: Entry, root: Path, scratch: Path, version: str | None = None) -> Path:
    """The folder the core checks for ``entry``, a copy under ``scratch`` of the files git
    publishes. A template's copy sits under ``<scratch>/_template/`` (the placeholder rule is
    skipped there). With ``version``, a package entry is written in the core's package form: the
    files of ``<version>/`` at the root, then the entry's own files (every file outside a version
    folder: ``README.md``, ``assets/``, ``LICENSE`` ...) over them. A package with ``src/`` is in
    that form already. A copy kind with ``src/`` gets, by the bridge, its version folder beside
    ``src/`` (its tests read ``../src/``)."""
    files = _files(entry, root)
    base = scratch / TEMPLATE_DIR if entry.template else scratch
    if version is None:
        copy = base / entry.kind / entry.owner / entry.name
        chosen = {rel: rel for rel in files}
        folder = root / entry.path
        bridged = None if version_folders(folder) else bridge_version(folder)
        if bridged is not None:  # the bridge: the folder exists in this copy only
            inside = f"{SOURCE}/"
            chosen |= {f"{bridged}/{r[len(inside) :]}": r for r in files if r.startswith(inside)}
    else:
        copy = base / package_folder(entry)
        own = {rel: rel for rel in files if not is_version(rel.split("/", 1)[0])}
        prefix = f"{version}/"
        chosen = {rel[len(prefix) :]: rel for rel in files if rel.startswith(prefix)}
        chosen.update(own)
    if copy.exists():
        shutil.rmtree(copy)
    copy.mkdir(parents=True)
    for target, source in sorted(chosen.items()):
        _copy(root / entry.path / source, copy / target)
    return copy


# ------------------------------------------------------------------- version 1 catalog lines


def v1_identity(line: dict[str, Any]) -> tuple[str, str, str]:
    """``(kind, owner, name)`` of the version 2 entry a version 1 catalog line becomes: its kind
    of the five, its owner (``equitysi`` when the line has none) and its folder name (a package's
    slug, the folder name of a legacy package)."""
    v1_kind = line.get("kind", "js")
    kind = V1_KIND_OF[v1_kind]
    owner = line.get("owner", ids.MAINTAINER_OWNER)
    if v1_kind in COPY_MANIFEST or v1_kind == "js":
        return kind, owner, str(line.get("name"))
    legacy = ids.legacy_package(str(line.get("name", "")))
    return kind, owner, str(line.get("slug") or (legacy.slug if legacy else line.get("name")))


def v1_id(line: dict[str, Any]) -> str:
    """The id of a version 1 catalog line: ``<owner>/<name>`` or ``<owner>.<slug>``."""
    kind, owner, name = v1_identity(line)
    package = line.get("kind", "js") in ("source", "execution", "connector")
    return f"{owner}.{name}" if package else f"{owner}/{name}"
