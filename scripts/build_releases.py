"""Write ``releases.json`` (``vth.plugin.releases.v1``): when each version of the catalog was
released.

    python scripts/build_releases.py [--ref REF] [--check] [--repo DIR]

``{"schema": ..., "released": {<id>: {<version>: "YYYY-MM-DDTHH:MM:SSZ"}}}``, in UTC, for the ids
and versions of ``index.json``. It is a file of its own because the core refuses a catalog with a key it
does not know. ``scripts/build_catalog.py`` writes and checks it in the run that writes
``index.json``; this command does the same for the times alone.

The time of a version, from the first-parent history of ``REF`` (default ``HEAD``; ``main`` on
GitHub):

* the committer time of the first commit whose ``index.json`` lists the id and the version;
* a version in the first ``index.json`` of the history was released before it: the committer time of
  the ``commit`` written there. The first lines had no ``id``, so they are known by the name of
  their package;
* a version that no commit lists yet is new in this run: the ``generated_at`` of this run's
  ``index.json``. The commit that lists it is made a second or two later, so ``--check`` expects the
  time that was written in that commit, not the time of the commit;
* a built-in profile has no commit and no time: it is left out.

An entry that changed its id is looked up under its ``former_names`` too. A time that is in the file
never changes, and a version leaves the file only with its line of ``index.json``.

It never writes a guess. A shallow clone, a commit without a readable ``index.json``, a version that
no commit lists, a commit that is not on ``REF`` or a commit that skips a run of the generator (its
``revision`` is not one more) stops it, and nothing is written.

``--check`` writes nothing: it exits 1 when the file is not what the history says. It runs ``git``
(read-only) and nothing else: no network. Exit 0 ok, 1 a check failed.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from entries import ROOT, Failed, check_ref, git, ref_exists
from vector_trading.extensions.contracts import CATALOG_PATH

RELEASES_PATH: Final = "releases.json"
RELEASES_SCHEMA: Final = "vth.plugin.releases.v1"
_TIME: Final = "%Y-%m-%dT%H:%M:%SZ"
_TIME_FORM: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_FULL_HISTORY: Final = "Fetch the full history of main (git fetch --unshallow) and run it again."

#: ``{id: {version: time}}``
Times = dict[str, dict[str, str]]


# --------------------------------------------------------------------------------- the file


def _is_time(value: object) -> bool:
    if not isinstance(value, str) or _TIME_FORM.fullmatch(value) is None:
        return False
    try:
        datetime.strptime(value, _TIME)
    except ValueError:
        return False
    return True


def parse(text: str, where: str = RELEASES_PATH) -> Times:
    """The times in the text of a ``releases.json``; ``Failed`` when it is not one."""
    try:
        document = json.loads(text)
    except ValueError as exc:
        raise Failed(f"{where} is not valid JSON ({exc}).") from exc
    if not isinstance(document, dict) or set(document) != {"schema", "released"}:
        raise Failed(f"{where} must hold schema and released, and nothing else.")
    if document["schema"] != RELEASES_SCHEMA:
        raise Failed(f"{where} is {document['schema']!r}, not {RELEASES_SCHEMA}.")
    released = document["released"]
    if not isinstance(released, dict):
        raise Failed(f"{where}: released is not an object.")
    for entry, versions in released.items():
        if not isinstance(versions, dict):
            raise Failed(f"{where}: {entry} is not an object of versions.")
        for number, time in versions.items():
            if not _is_time(time):
                raise Failed(f"{where}: {entry} {number}: {time!r} is not YYYY-MM-DDTHH:MM:SSZ.")
    return released


def dumps(times: Times) -> str:
    document = {"schema": RELEASES_SCHEMA, "released": times}
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def read_text(repo: Path) -> str | None:
    """The text of the file in the working tree, ``None`` when there is none."""
    path = repo / RELEASES_PATH
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise Failed(f"{RELEASES_PATH} cannot be read ({exc}).") from exc


# ------------------------------------------------------------------------------ the history


@dataclass(frozen=True)
class Step:
    """One commit of the first-parent history that changed ``index.json``."""

    commit: str
    time: str  # its committer time
    revision: int
    listed: dict[tuple[str, str], str | None]  # (id, version): the version's `commit`
    written: Times  # the releases.json of the same commit


def _lines(document: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """``(id, line)`` of every line; a line of the first catalogs with no id: ``package:<name>``."""
    for line in document.get("entries", document.get("plugins", [])):
        yield str(line["id"] if "id" in line else f"package:{line['name']}"), line


def _revision(document: dict[str, Any]) -> int:
    value = document.get("revision", 0)
    return value if isinstance(value, int) else 0


def _blobs(repo: Path, names: list[str]) -> list[bytes | None]:
    """The content of every ``<commit>:<path>``, ``None`` for one that is not there."""
    asked = "".join(f"{name}\n" for name in names).encode()
    data = git(repo, "cat-file", "--batch", stdin=asked).stdout
    out: list[bytes | None] = []
    at = 0
    for _name in names:  # <object id> blob <size>, the content, a line end; or <name> missing
        end = data.index(b"\n", at)
        head = data[at:end]
        if head.endswith(b" missing"):
            out.append(None)
            at = end + 1
            continue
        size = int(head.split()[2])
        out.append(data[end + 1 : end + 1 + size])
        at = end + 1 + size + 1
    return out


def _utc(seconds: str) -> str:
    return datetime.fromtimestamp(int(seconds), UTC).strftime(_TIME)


def needs_full_history(repo: Path) -> None:
    """``Failed`` in a shallow clone."""
    shallow = git(repo, "rev-parse", "--is-shallow-repository").stdout.decode().strip()
    if shallow != "false":
        raise Failed(f"this is a shallow clone: the first releases are not in it. {_FULL_HISTORY}")


def history(repo: Path, ref: str) -> list[Step]:
    """Every step of ``ref``, the oldest first; ``Failed`` when a part of the history is missing."""
    needs_full_history(repo)
    log = git(
        repo, "log", "--first-parent", "--reverse", "--format=%H %ct", ref, "--", CATALOG_PATH
    )
    commits = [row.split() for row in log.stdout.decode().splitlines()]
    paths = (CATALOG_PATH, RELEASES_PATH)
    blobs = _blobs(repo, [f"{commit}:{path}" for commit, _time in commits for path in paths])
    steps: list[Step] = []
    for number, (commit, seconds) in enumerate(commits):
        text, times = blobs[2 * number], blobs[2 * number + 1]
        try:
            document = json.loads(text or b"")
            listed = {
                (entry, str(version["version"])): version.get("commit")
                for entry, line in _lines(document)
                for version in line["versions"]
            }
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise Failed(
                f"the commit {commit} holds no readable {CATALOG_PATH}, so the history does not "
                f"say when a version was released. {_FULL_HISTORY}"
            ) from exc
        where = f"{RELEASES_PATH} at {commit}"
        written = {} if times is None else parse(times.decode("utf-8", "replace"), where)
        steps.append(Step(commit, _utc(seconds), _revision(document), listed, written))
    return steps


# -------------------------------------------------------------------------------- the times


def _names(entry: str, line: dict[str, Any]) -> list[str]:
    """The names a line has or had: its id, its id under each former name, its package."""
    owner = str(line.get("owner"))
    mark = entry[len(owner) : len(owner) + 1]  # "." for a package, "/" for the others
    former = [f"{owner}{mark}{name}" for name in line.get("former_names", [])]
    return [entry, *former, *([f"package:{line['package']}"] if "package" in line else [])]


def _find(times: Times, names: list[str], number: str) -> str | None:
    return next((times[name][number] for name in names if number in times.get(name, {})), None)


def _own_commit(repo: Path, ref: str, commit: str, what: str) -> str:
    """The committer time of ``commit``, which must be on ``ref``."""
    # `commit^{commit}` fails for an object that is not there, --is-ancestor for one beside ref
    known = git(repo, "merge-base", "--is-ancestor", f"{commit}^{{commit}}", ref, check=False)
    if known.returncode != 0:
        raise Failed(f"{what}: its commit {commit} is not in the history of {ref}. {_FULL_HISTORY}")
    shown = git(repo, "show", "-s", "--format=%ct", f"{commit}^{{commit}}").stdout
    return _utc(shown.decode().strip())


def expected(repo: Path, ref: str, document: dict[str, Any]) -> Times:
    """The time of every version of ``document``, the ``index.json`` of this run, from the history
    of ``ref`` alone."""
    steps = history(repo, ref)
    out: Times = {}
    for entry, line in _lines(document):
        names = _names(entry, line)
        for version in line["versions"]:
            if version.get("commit") is None:  # a built-in profile
                continue
            number = str(version["version"])
            what = f"{entry} {number}"
            out.setdefault(entry, {})[number] = _time(repo, ref, document, steps, names, what)
    return out


def _time(
    repo: Path, ref: str, document: dict[str, Any], steps: list[Step], names: list[str], what: str
) -> str:
    number = what.rpartition(" ")[2]
    before = 0  # the revision of the step before
    for step in steps:
        name = next((n for n in names if (n, number) in step.listed), None)
        if name is None:
            before = step.revision
            continue
        written = _find(step.written, names, number)
        if written is not None:
            return written
        if step is steps[0]:
            commit = step.listed[name, number]
            if commit is None:
                raise Failed(f"{what}: the first {CATALOG_PATH} names no commit. {_FULL_HISTORY}")
            return _own_commit(repo, ref, commit, what)
        _one_more(before, step.revision, f"{what}: the commit {step.commit}")
        return step.time
    if steps:
        where = f"{what}: no commit of {ref} lists it, and {CATALOG_PATH}"
        _one_more(before, _revision(document), where)
    made = document.get("generated_at")
    if not isinstance(made, str) or not _is_time(made):
        raise Failed(f"{CATALOG_PATH}: generated_at is {made!r}, not YYYY-MM-DDTHH:MM:SSZ.")
    return made


def _one_more(before: int, revision: int, what: str) -> None:
    """The generator adds one to ``revision`` in each run. Another number where a version first
    shows says that a commit between the two is missing, and with it the time."""
    if revision != before + 1:
        raise Failed(f"{what} has revision {revision} after {before}. {_FULL_HISTORY}")


def build(repo: Path, ref: str, document: dict[str, Any]) -> str:
    """The text of ``releases.json`` for ``document``: the times the file has stay as they are."""
    text = read_text(repo)
    have = {} if text is None else parse(text)
    want = expected(repo, ref, document)
    names = {entry: _names(entry, line) for entry, line in _lines(document)}
    for entry, versions in want.items():
        for number in versions:
            versions[number] = _find(have, names[entry], number) or versions[number]
    return dumps(want)


def write(repo: Path, text: str) -> None:
    """Write the file, unless it holds ``text`` already."""
    if text != read_text(repo):
        (repo / RELEASES_PATH).write_text(text, encoding="utf-8")


def problems(repo: Path, ref: str, document: dict[str, Any]) -> list[str]:
    """How the file differs from what the history of ``ref`` says of ``document``."""
    want, text = expected(repo, ref, document), read_text(repo)
    if text is None:
        return [f"{RELEASES_PATH} is missing."]
    have = parse(text)
    out: list[str] = []
    for entry in sorted(set(want) | set(have)):
        old, new = have.get(entry, {}), want.get(entry, {})
        for number in sorted(set(old) | set(new)):
            if number not in old:
                out.append(f"{entry} {number}: has no time in {RELEASES_PATH}.")
            elif number not in new:
                out.append(f"{entry} {number}: has a time but no release in {CATALOG_PATH}.")
            elif old[number] != new[number]:
                out.append(
                    f"{entry} {number}: {RELEASES_PATH} says {old[number]}, the history "
                    f"{new[number]}."
                )
    if not out and text != dumps(want):
        out.append(f"{RELEASES_PATH} is not written as the generator writes it.")
    return out


# ------------------------------------------------------------------------------------ main


def _catalog(repo: Path) -> dict[str, Any]:
    try:
        document = json.loads((repo / CATALOG_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Failed(f"{CATALOG_PATH} cannot be read ({exc}).") from exc
    if not isinstance(document, dict):
        raise Failed(f"{CATALOG_PATH} must be a JSON object.")
    return document


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="build_releases.py", description="Write or check releases.json from the history."
    )
    parser.add_argument("--ref", default="HEAD", help="The git ref to read (default HEAD).")
    parser.add_argument("--check", action="store_true", help="Compare; write nothing.")
    parser.add_argument("--repo", type=Path, default=ROOT, help="The repository (default: here).")
    args = parser.parse_args(argv)
    repo = args.repo.resolve()
    try:
        ref = check_ref(args.ref)
        if not ref_exists(repo, ref):
            raise Failed(f"the ref {ref} does not exist; fetch it first.")
        if not args.check:
            write(repo, build(repo, ref, _catalog(repo)))
            return 0
        found = problems(repo, ref, _catalog(repo))
    except Failed as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    for problem in found:
        sys.stdout.write(f"{problem}\n")
    if found:
        return 1
    sys.stdout.write(f"{RELEASES_PATH} has the time of every release of {CATALOG_PATH}.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
