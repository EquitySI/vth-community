"""The layout of the repository, shared by every script (Spec 41 sections 1.1, 15.7 and 17).

Every entry is ``<kind>/<owner>/<name>/`` for one of the five kinds (``KINDS``): its listing is
``README.md`` (YAML front matter and a markdown description) with its images in ``assets/``, its
code is in ``src/``, and its version is written once, in its manifest:

* ``page``: ``src/vth-plugin.json`` and the page's files;
* ``profile``: ``src/profile.yaml``; an official profile whose name is a profile the core ships has
  no ``src/``: it is built in;
* ``dataset``: ``src/dataset.json`` (a recipe), or a Python source package;
* ``connector``, ``execution``: a Python package (``pyproject.toml``, ``src/``, ``tests/``).

A version is a release, one commit on ``main``, and no folder is named after one. The two entries of
``FORMER`` still have such a folder, and it is read where it is (``home``).

A template is ``_template/<kind>/``, an entry of the example identity of ``TEMPLATES``; the core
skips the placeholder rule under a path part named ``_template``.

This module also holds git and the trees the scripts read (a ref, or the working tree as git would
publish it). It runs ``git`` read-only and opens no network connection.
"""

from __future__ import annotations

import importlib.resources
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.catalog import version_key
from vector_trading.extensions.contracts import PACKAGE_PLUGIN_KINDS, PLUGIN_KINDS, plugin_kind
from vector_trading.extensions.release import (
    Shape,
    manifest_path,
    payload_folder,
    stated_version,
)

ROOT: Final = Path(__file__).resolve().parent.parent

#: The five kinds, each the top folder of its entries.
KINDS: Final = PLUGIN_KINDS
#: The kinds whose versions may be Python packages (``dataset`` may also be a recipe).
PACKAGE_KINDS: Final = PACKAGE_PLUGIN_KINDS
PROJECT: Final = "pyproject.toml"
LISTING: Final = "README.md"
#: The one version of a built-in profile (it has no manifest of its own).
BUILT_IN_VERSION: Final = "1.0.0"
#: The entries whose code is still in a folder named after its version, until #41 moves them.
FORMER: Final = ("connector/equitysi/connectors", "execution/equitysi/iceberg")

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


_GIT_TIMEOUT: Final = 120


class Failed(Exception):
    """A rule the repository breaks; the message says which."""


# ------------------------------------------------------------------------------------- git


def git(
    repo: Path, *args: str, check: bool = True, stdin: bytes = b""
) -> subprocess.CompletedProcess[bytes]:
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
        input=stdin, capture_output=True, timeout=_GIT_TIMEOUT, env=env, check=False,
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
        listed = git(repo, "ls-tree", "-r", "-z", f"{ref}^{{tree}}").stdout
        self._oids: dict[str, bytes] = {}
        for item in filter(None, listed.split(b"\0")):
            head, _tab, path = item.partition(b"\t")  # <mode> <type> <object id>
            if head.split()[1] == b"blob":
                self._oids[path.decode("utf-8", "surrogateescape")] = head.split()[2]
        self.paths: tuple[str, ...] = tuple(self._oids)
        self._cache: dict[str, bytes | None] = {}

    def read(self, path: str) -> bytes | None:
        self._load([path])
        return self._cache[path]

    def _load(self, paths: list[str]) -> None:
        """Read the files ``paths`` into the cache, all in one git process."""
        wanted = [p for p in paths if p not in self._cache]
        self._cache |= dict.fromkeys(wanted)
        known = [p for p in wanted if p in self._oids]
        if not known:
            return
        asked = b"".join(self._oids[p] + b"\n" for p in known)
        data = git(self.repo, "cat-file", "--batch", stdin=asked).stdout
        at = 0
        for path in known:  # <object id> blob <size>, the content, a line end
            end = data.index(b"\n", at)
            size = int(data[at:end].split()[2])
            self._cache[path] = data[end + 1 : end + 1 + size]
            at = end + 1 + size + 1

    def text(self, path: str) -> str | None:
        data = self.read(path)
        try:
            return None if data is None else data.decode("utf-8")
        except UnicodeDecodeError:
            return None

    def under(self, folder: str) -> dict[str, bytes]:
        """Every file under ``folder``, by its path relative to it."""
        prefix = folder.rstrip("/") + "/"
        inside = [path for path in self.paths if path.startswith(prefix)]
        self._load(inside)
        found = ((path, self._cache[path]) for path in inside)
        return {path[len(prefix) :]: data for path, data in found if data is not None}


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

    def _load(self, paths: list[str]) -> None:
        for path in paths:
            if path not in self._cache:
                target = self.repo / path
                self._cache[path] = target.read_bytes() if target.is_file() else None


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


def home(entry: Entry, root: Path = ROOT) -> Path:
    """The folder that holds the entry's ``pyproject.toml`` or ``src/``: the entry itself, or, for
    an entry of ``FORMER``, its newest version folder."""
    folder = root / entry.path
    if entry.path in FORMER and folder.is_dir():
        found = [p for p in folder.iterdir() if is_version(p.name) and (p / PROJECT).is_file()]
        return max(found, key=lambda p: version_key(p.name), default=folder)
    return folder


def is_package(entry: Entry, root: Path = ROOT) -> bool:
    """Whether the entry is a Python package (a connector, an execution algorithm or a dataset
    source, not a recipe): its ``pyproject.toml`` is there."""
    return entry.kind in PACKAGE_KINDS and (home(entry, root) / PROJECT).is_file()


def shape(kind: str, package: bool) -> Shape:
    """How the files of an entry of ``kind`` are laid out (``release.Shape``); ``package`` says
    whether it holds a ``pyproject.toml``, which only a dataset may leave out."""
    if kind == "page":
        return "page"
    if kind == "profile":
        return "profile"
    return "package" if package or kind != "dataset" else "recipe"


def manifest(kind: str, folder: str, package: bool) -> str:
    """The manifest of an entry of ``kind`` in ``folder``, in the ``src/`` layout."""
    form = shape(kind, package)
    return manifest_path(form, payload_folder(folder, form, None))


def version_of(entry: Entry, root: Path = ROOT) -> str | None:
    """The version the entry's manifest states; ``None`` when there is no manifest or it states
    no ``major.minor.patch``."""
    package = is_package(entry, root)
    path = home(entry, root) / manifest(entry.kind, "", package)
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8", errors="replace")
    stated = stated_version(shape(entry.kind, package), text)
    return stated if stated is not None and is_version(stated) else None


def repeats_owner(owner: str, name: str) -> str | None:
    """The name an entry should have when ``name`` starts with ``<owner>-``, else ``None``: vth
    shows ``<owner>/<name>``, so the owner would stand there twice."""
    return name.removeprefix(f"{owner}-") if name.startswith(f"{owner}-") else None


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


def built_in(entry: Entry) -> str | None:
    """The ``market_id`` of a built-in profile entry, else ``None``."""
    if entry.kind != "profile" or entry.template:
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


def stage(entry: Entry, root: Path, scratch: Path) -> Path:
    """The folder the core checks for ``entry``: a copy under ``scratch`` of the files git
    publishes, as they are, in ``<kind>/<owner>/<name>`` (``<kind>/<owner>.<name>`` for a package).
    A template's copy sits under ``<scratch>/_template/`` (the placeholder rule is skipped there).
    For an entry of ``FORMER`` the files of its version folder are at the root of the copy, with
    the entry's own files (``README.md``, ``assets/``) over them."""
    base = scratch / TEMPLATE_DIR if entry.template else scratch
    if is_package(entry, root):
        copy = base / entry.kind / f"{entry.owner}.{entry.name}"
    else:
        copy = base / entry.kind / entry.owner / entry.name
    folder, code = root / entry.path, home(entry, root)
    files = _files(entry, root)
    chosen = {rel: rel for rel in files}
    if code != folder:
        inside = f"{code.name}/"
        chosen = {r[len(inside) :]: r for r in files if r.startswith(inside)}
        chosen |= {r: r for r in files if not is_version(r.split("/", 1)[0])}
    if copy.exists():
        shutil.rmtree(copy)
    copy.mkdir(parents=True)
    for target, source in sorted(chosen.items()):
        _copy(folder / source, copy / target)
    return copy
