"""Where the entries of the repository are, by type: the folder layout `make check`, `make build`
and `make new` share (scripts/check_entry.py, scripts/build_entry.py, scripts/new_entry.py).

An entry is `<top>/<owner>.<slug>` for a package (execution, data, broker) and
`<top>/<owner>/<name>` for a copy kind (plugins, profiles, datasets). A template is
`_template/<type>`, or `_template/<type>-<language>` for a native package (`TEMPLATE_FOLDERS`:
`execution-rust`, `data-cpp`); it is an entry of one example identity, checked where the core
skips the placeholder rule (a path part named `_template`). A template in `LOCAL_ONLY` is not an
entry: `make new` copies it, the catalog checks do not judge it, its own CI job builds it.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from build_catalog import ROOT, built_in_profile, git
from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.catalog import version_key

#: The top folder of each type.
TOP: Final = {
    "execution": "execution",
    "data": "data",
    "broker": "broker",
    "plugin": "plugins",
    "profile": "profiles",
    "dataset": "datasets",
}
TYPE_OF_TOP: Final = {top: type_ for type_, top in TOP.items()}
PACKAGES: Final = ("execution", "data", "broker")
#: The example identity each template is written for: (owner, slug or name).
TEMPLATES: Final = {
    "execution": ("kimnt93", "demo-slicer"),
    "data": ("kimnt93", "demo-feed"),
    "broker": ("kimnt93", "demo-broker"),
    "plugin": ("kimnt93", "demo-chart"),
    "profile": ("kimnt93", "demo-spot"),
    "dataset": ("kimnt93", "btc-daily"),
}
#: Every template folder under `_template/`: (type, owner, slug). A type's own template is its
#: type's name; a native package's (PLG-36) adds the language: Rust built by maturin, C++ by
#: scikit-build-core, each a wheel (scripts/build_entry.py); a worker plugin's (PLG-52) adds its
#: runtime, `make new TYPE=plugin RUNTIME=worker`.
TEMPLATE_FOLDERS: Final = {
    **{type_: (type_, *identity) for type_, identity in TEMPLATES.items()},
    "execution-rust": ("execution", "kimnt93", "demo-rust"),
    "data-cpp": ("data", "kimnt93", "demo-cpp"),
    "plugin-worker": ("plugin", "kimnt93", "demo-worker"),
    "plugin-vite": ("plugin", "kimnt93", "demo-vite"),
}
#: Templates whose builds install only on the person's own machine (`vth plugins js-install
#: <owner>/<name> --path dist`), so they are no catalog entry: `plugin-vite` (UX-08n), a Vite +
#: React + TypeScript project whose build the core checker refuses for React DOM's own code
#: (HC-URL: its XML namespace names; HC-ORDER: its cancel() and submit() calls). `make new`
#: copies them; `locate` and `every_entry` leave them out, and the `plugin-vite` job of
#: .github/workflows/check.yml builds and tests the template.
LOCAL_ONLY: Final = frozenset({"plugin-vite"})
TEMPLATE_DIR: Final = "_template"
#: Build folders a template copy leaves out (a local cargo, CMake or pip run makes them).
BUILD_FOLDERS: Final = ("node_modules", "__pycache__", "target", "build", "_skbuild", "dist")


@dataclass(frozen=True)
class Entry:
    """One entry folder: its type, its path from the repository root and its identity."""

    type: str
    path: str
    owner: str
    name: str

    @property
    def template(self) -> bool:
        return self.path.split("/", 1)[0] == TEMPLATE_DIR

    @property
    def legacy(self) -> bool:
        return any(p.folder == self.path for p in ids.LEGACY.values())

    @property
    def folder_name(self) -> str:
        """The entry's folder name where the core reads the identity from."""
        return f"{self.owner}.{self.name}" if self.type in PACKAGES else self.name


def built_in(entry: Entry, root: Path = ROOT) -> str | None:
    """The ``market_id`` of a built-in profile entry (``profiles/equitysi/<name>`` with no
    version folder, its name a profile of the core: scripts/build_catalog.py), else ``None``."""
    if entry.type != "profile" or entry.template:
        return None
    folder = root / entry.path
    for child in folder.iterdir() if folder.is_dir() else ():
        try:
            version_key(child.name)
        except ConfigError:
            continue
        if child.is_dir():
            return None
    return built_in_profile(entry.owner, entry.name)


def entry_path(type_: str, owner: str, name: str) -> str:
    """The folder of the entry of ``type_`` with that owner and slug or name."""
    if type_ in PACKAGES:
        return f"{TOP[type_]}/{owner}.{name}"
    return f"{TOP[type_]}/{owner}/{name}"


def locate(path: str) -> Entry | None:
    """The entry that ``path`` (from the repository root, `/` separated) sits in, or None."""
    parts = [p for p in path.strip("/").split("/") if p not in ("", ".")]
    if len(parts) >= 2 and parts[0] == TEMPLATE_DIR and parts[1] in LOCAL_ONLY:
        return None
    if len(parts) >= 2 and parts[0] == TEMPLATE_DIR and parts[1] in TEMPLATE_FOLDERS:
        type_, owner, name = TEMPLATE_FOLDERS[parts[1]]
        return Entry(type_, "/".join(parts[:2]), owner, name)
    if not parts or parts[0] not in TYPE_OF_TOP:
        return None
    type_ = TYPE_OF_TOP[parts[0]]
    if type_ in PACKAGES:
        if len(parts) < 2:
            return None
        legacy = next((p for p in ids.LEGACY.values() if p.folder == "/".join(parts[:2])), None)
        if legacy is not None:
            return Entry(type_, legacy.folder, ids.MAINTAINER_OWNER, legacy.slug)
        owner, _, slug = parts[1].partition(".")
        return Entry(type_, "/".join(parts[:2]), owner, slug)
    if len(parts) < 3:
        return None
    return Entry(type_, "/".join(parts[:3]), parts[1], parts[2])


def every_entry(root: Path = ROOT) -> list[Entry]:
    """Every entry folder in the working tree and every template, sorted by path."""
    found: dict[str, Entry] = {}
    for folder, (type_, owner, name) in TEMPLATE_FOLDERS.items():
        if folder not in LOCAL_ONLY and (root / TEMPLATE_DIR / folder).is_dir():
            found[f"{TEMPLATE_DIR}/{folder}"] = Entry(
                type_, f"{TEMPLATE_DIR}/{folder}", owner, name
            )
    for type_, top in TOP.items():
        depth = 1 if type_ in PACKAGES else 2
        for folder in sorted((root / top).glob("/".join(["*"] * depth))):
            if folder.is_dir() and not folder.name.startswith("."):
                entry = locate(folder.relative_to(root).as_posix())
                if entry is not None:
                    found[entry.path] = entry
    return [found[k] for k in sorted(found)]


def stage(entry: Entry, root: Path, scratch: Path) -> Path:
    """The folder the core checks for ``entry``: a copy, under ``scratch``, of the entry's files
    that git tracks or would track (what a commit publishes; ignored files such as caches and
    ``*.egg-info`` are left out), at the entry's own path; for a template, a copy at
    `<scratch>/_template/<top>/<the template's identity>`, where the core reads the identity
    from the path and skips the placeholder rule."""
    if not entry.template:
        copy = scratch / entry.path
        if copy.exists():
            shutil.rmtree(copy)
        done = git(
            root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--",
            entry.path, check=False,
        )  # fmt: skip
        if done.returncode != 0:  # not a git checkout: every file of the folder
            shutil.copytree(root / entry.path, copy, symlinks=True)
            return copy
        copy.mkdir(parents=True)
        for raw in filter(None, done.stdout.split(b"\0")):
            path = raw.decode("utf-8", "surrogateescape")
            source, target = root / path, copy / path[len(entry.path) + 1 :]
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.is_symlink():  # kept a link, so the checker's link rule sees it
                os.symlink(os.readlink(source), target)
            elif source.is_file():
                shutil.copy2(source, target)
        return copy
    parent = scratch / TEMPLATE_DIR / TOP[entry.type]
    if entry.type not in PACKAGES:
        parent = parent / entry.owner
    copy = parent / entry.folder_name
    if copy.exists():
        shutil.rmtree(copy)
    shutil.copytree(root / entry.path, copy, ignore=shutil.ignore_patterns(*BUILD_FOLDERS))
    return copy
