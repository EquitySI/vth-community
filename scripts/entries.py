"""Where the entries of the repository are, by type: the folder layout `make check`, `make build`
and `make new` share (scripts/check_entry.py, scripts/build_entry.py, scripts/new_entry.py).

An entry is `<top>/<owner>.<slug>` for a package (execution, data, broker) and
`<top>/<owner>/<name>` for a copy kind (plugins, profiles, datasets). A template is
`_template/<type>`; it is an entry of one example identity (`TEMPLATES`), checked where the core
skips the placeholder rule (a path part named `_template`).
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from build_catalog import ROOT
from vector_trading.extensions import ids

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
TEMPLATE_DIR: Final = "_template"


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


def entry_path(type_: str, owner: str, name: str) -> str:
    """The folder of the entry of ``type_`` with that owner and slug or name."""
    if type_ in PACKAGES:
        return f"{TOP[type_]}/{owner}.{name}"
    return f"{TOP[type_]}/{owner}/{name}"


def locate(path: str) -> Entry | None:
    """The entry that ``path`` (from the repository root, `/` separated) sits in, or None."""
    parts = [p for p in path.strip("/").split("/") if p not in ("", ".")]
    if len(parts) >= 2 and parts[0] == TEMPLATE_DIR and parts[1] in TEMPLATES:
        owner, name = TEMPLATES[parts[1]]
        return Entry(parts[1], "/".join(parts[:2]), owner, name)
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
    for type_ in TEMPLATES:
        if (root / TEMPLATE_DIR / type_).is_dir():
            found[f"{TEMPLATE_DIR}/{type_}"] = Entry(
                type_, f"{TEMPLATE_DIR}/{type_}", *TEMPLATES[type_]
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
    """The folder the core checks for ``entry``: the entry itself, or for a template a copy at
    `<scratch>/_template/<top>/<the template's identity>`, where the core reads the identity
    from the path and skips the placeholder rule."""
    if not entry.template:
        return root / entry.path
    parent = scratch / TEMPLATE_DIR / TOP[entry.type]
    if entry.type not in PACKAGES:
        parent = parent / entry.owner
    copy = parent / entry.folder_name
    if copy.exists():
        shutil.rmtree(copy)
    shutil.copytree(
        root / entry.path, copy, ignore=shutil.ignore_patterns("node_modules", "__pycache__")
    )
    return copy
