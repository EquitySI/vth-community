"""Copy the shared code into the packages that hold it: `make vendor` runs this.

    python scripts/vendor.py           # write every copy
    python scripts/vendor.py --check   # compare every copy and name each file that differs

An installed plugin is one package, so code that several entries need is written once, in
``shared/<name>/``, and each entry holds a copy of it in a private folder ``_<name>`` below its
``src/`` or its ``tests/``. An entry says which copies it holds by having those folders; a folder
whose name is not in ``shared/`` is the entry's own. A copy is the same files, byte for byte (SPL-R9):
change ``shared/<name>/``, then run ``make vendor``. ``scripts/check_entry.py`` compares the copies
of every entry it checks, and `make check` therefore fails on one that differs.

Exit 0 when every copy equals its source, 1 when one does not.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from entries import KINDS, ROOT, is_build_output

SHARED: Final = "shared"
#: The folders of an entry that may hold a copy.
_HOLDERS: Final = ("src", "tests")


def _files(folder: Path) -> dict[str, Path]:
    """The files and the links below ``folder`` by their path in it, without a run's caches."""
    return {
        path.relative_to(folder).as_posix(): path
        for path in sorted(folder.rglob("*"))
        if (path.is_symlink() or path.is_file())
        and not is_build_output(path.relative_to(folder).parts)
    }


@dataclass(frozen=True)
class Copy:
    """One private folder and the shared folder it is a copy of."""

    folder: Path
    source: Path
    place: str

    def differences(self) -> list[str]:
        """One line for each file that is not the source's; empty when the copy is right."""
        ours, theirs = _files(self.folder), _files(self.source)
        origin = f"{SHARED}/{self.source.name}"
        found = []
        for name in sorted(ours.keys() | theirs.keys()):
            if name not in ours:
                why = f"missing, it is in {origin}"
            elif name not in theirs:
                why = f"extra, it is not in {origin}"
            elif ours[name].is_symlink() or theirs[name].is_symlink():
                why = "a link, a copy holds files"
            elif ours[name].read_bytes() != theirs[name].read_bytes():
                why = f"differs from {origin}/{name}"
            else:
                continue
            found.append(f"{self.place}/{name}: {why}")
        return found

    def write(self) -> None:
        """Make the folder the source's files and nothing else."""
        shutil.rmtree(self.folder)
        for name, path in _files(self.source).items():
            target = self.folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)


def copies_in(entry: Path, root: Path, place: str) -> list[Copy]:
    """The copies the entry in the folder ``entry`` holds of what is in ``root``'s ``shared/``;
    ``place`` is the entry's path for the messages."""
    return [
        Copy(folder, root / SHARED / folder.name[1:], f"{place}/{folder.relative_to(entry).as_posix()}")
        for holder in _HOLDERS
        for folder in sorted((entry / holder).rglob("_*"))
        if folder.is_dir() and not folder.is_symlink() and (root / SHARED / folder.name[1:]).is_dir()
    ]  # fmt: skip


def copies(root: Path = ROOT) -> list[Copy]:
    """Every copy in the working tree, by entry."""
    return [
        copy
        for kind in KINDS
        for entry in sorted((root / kind).glob("*/*"))
        if entry.is_dir()
        for copy in copies_in(entry, root, entry.relative_to(root).as_posix())
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="Compare only; write nothing.")
    parser.add_argument("--repo", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    failed = False
    for copy in copies(args.repo.resolve()):
        if not args.check:
            copy.write()
        wrong = copy.differences()
        failed = failed or bool(wrong)
        for line in wrong:
            sys.stdout.write(f"FAIL {line}\n")
        if not wrong:
            count = len(_files(copy.source))
            sys.stdout.write(f"ok   {copy.place} = {SHARED}/{copy.source.name} ({count} files)\n")
    if failed:
        sys.stdout.write(f"Change {SHARED}/, then run `make vendor`.\n")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
