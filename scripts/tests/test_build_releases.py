"""``releases.json`` (``scripts/build_releases.py``) on small git repositories made by the tests.

The commits of a repository have fixed committer times. ``History`` writes ``index.json`` by hand,
one commit for each step; the last part runs the real generator over real entry folders.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS))

import build_catalog  # noqa: E402
import build_releases  # noqa: E402
import validate_catalog  # noqa: E402

START = datetime(2026, 3, 1, 8, 0, 0, tzinfo=UTC)
UNSHALLOW = "git fetch --unshallow"


def at(step: int) -> str:
    """The committer time of commit ``step`` (the first is 1), as the file writes it."""
    return (START + timedelta(hours=step)).strftime("%Y-%m-%dT%H:%M:%SZ")


class History:
    """A repository whose commits have the committer times ``at(1)``, ``at(2)``, ..."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.steps = 0
        self.revision = 0
        path.mkdir()
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str) -> str:
        env = {
            **os.environ,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
            # the author's time is another one: it must never be read
            "GIT_AUTHOR_DATE": "2001-01-01T00:00:00Z",
            "GIT_COMMITTER_DATE": at(self.steps),
        }
        done = subprocess.run(
            ["git", "-C", str(self.path), *args],
            capture_output=True, text=True, env=env, check=True,
        )  # fmt: skip
        return done.stdout.strip()

    def commit(self, message: str = "change") -> str:
        self.steps += 1
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def index(self, *lines: dict[str, Any], key: str = "entries") -> None:
        """Write ``index.json`` as one run of the generator does: ``revision`` goes up by one."""
        self.revision += 1
        document = {
            "schema": "vth.plugin.catalog.v4",
            "revision": self.revision,
            "generated_at": "2026-06-01T00:00:00Z",
            key: list(lines),
        }
        (self.path / "index.json").write_text(json.dumps(document, indent=2) + "\n")

    def listed(self, *lines: dict[str, Any]) -> str:
        self.index(*lines)
        return self.commit("catalog")

    def run(self, *args: str) -> int:
        return build_releases.main(["--repo", str(self.path), *args])

    @property
    def file(self) -> Path:
        return self.path / "releases.json"

    def released(self) -> dict[str, dict[str, str]]:
        document = json.loads(self.file.read_text(encoding="utf-8"))
        assert document["schema"] == "vth.plugin.releases.v1"
        return document["released"]


def version(number: str, commit: str, *, yanked: bool = False) -> dict[str, Any]:
    return {"version": number, "commit": commit, "yanked": yanked}


def line(name: str, *versions: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"id": f"me/{name}", "kind": "page", "owner": "me", "name": name,
            "versions": list(versions), **more}  # fmt: skip


@pytest.fixture
def history(tmp_path: Path) -> History:
    return History(tmp_path / "repo")


def test_the_two_rules_of_the_time(history: History) -> None:
    """A version of the first catalog has the time of its own commit, one that a later commit
    lists has that commit's time (not the time of the commit it was made in)."""
    first = history.commit("the entry")
    history.commit("another change")
    history.listed(line("chart", version("1.0.0", first)))
    second = history.commit("a new version")
    history.listed(line("chart", version("1.0.0", first), version("1.1.0", second)))
    history.commit("nothing of the catalog")
    assert history.run() == 0
    assert history.released() == {"me/chart": {"1.0.0": at(1), "1.1.0": at(5)}}
    assert history.run("--check") == 0


def test_the_file_is_sorted_utf_8_with_one_line_end(history: History) -> None:
    first = history.commit()
    history.listed(line("zebra", version("1.0.0", first)), line("ant", version("1.0.0", first)))
    assert history.run() == 0
    text = history.file.read_bytes().decode("utf-8")
    assert text == json.dumps(json.loads(text), indent=2, sort_keys=True) + "\n"
    assert list(history.released()) == ["me/ant", "me/zebra"]


def test_a_built_in_profile_is_left_out(history: History) -> None:
    """In the first catalog, and when a later one adds it."""
    first = history.commit()
    old = {"version": "1.0.0", "built_in": "spot", "yanked": False}
    history.listed(line("spot", old), line("chart", version("1.0.0", first)))
    history.listed(line("spot", old), line("later", old), line("chart", version("1.0.0", first)))
    assert history.run() == 0
    assert history.released() == {"me/chart": {"1.0.0": at(1)}}


def test_a_second_run_changes_no_byte(history: History) -> None:
    first = history.commit()
    history.listed(line("chart", version("1.0.0", first)))
    assert history.run() == 0
    before = (history.file.read_bytes(), history.file.stat().st_mtime_ns)
    assert history.run() == 0
    history.commit("the times")
    assert history.run() == 0 and history.run("--check") == 0
    assert (history.file.read_bytes(), history.file.stat().st_mtime_ns) == before


def test_a_yank_changes_no_time(history: History) -> None:
    first = history.commit()
    history.listed(line("chart", version("1.0.0", first)))
    history.listed(line("chart", version("1.0.0", first), version("1.1.0", first)))
    assert history.run() == 0
    before = history.file.read_bytes()
    history.commit("the times")
    history.revision -= 1  # a pull request flips the flag and leaves the revision
    history.listed(line("chart", version("1.0.0", first, yanked=True), version("1.1.0", first)))
    assert history.run() == 0 and history.run("--check") == 0
    assert history.file.read_bytes() == before
    history.file.unlink()
    assert history.run() == 0 and history.file.read_bytes() == before


@pytest.mark.parametrize("written", [True, False])
def test_a_renamed_entry_keeps_its_times(history: History, written: bool) -> None:
    """From the file when the old id has them there, else from the history."""
    first = history.commit()
    history.listed(line("old", version("1.0.0", first)))
    history.listed(line("old", version("1.0.0", first), version("1.1.0", first)))
    if written:
        assert history.run() == 0
        history.commit("the times")
    history.listed(
        line("new", version("1.0.0", first), version("1.1.0", first), former_names=["old"])
    )
    assert history.run() == 0
    assert history.released() == {"me/new": {"1.0.0": at(1), "1.1.0": at(3)}}
    assert history.run("--check") == 0


def test_a_former_name_of_another_owner_gives_no_time(history: History) -> None:
    first = history.commit()
    theirs = {**line("old", version("1.0.0", first)), "id": "you/old", "owner": "you"}
    history.listed(theirs)
    history.listed(theirs, line("new", version("1.0.0", first), former_names=["old"]))
    assert history.run() == 0
    assert history.released() == {"me/new": {"1.0.0": at(3)}, "you/old": {"1.0.0": at(1)}}


def test_a_line_of_the_first_catalog_without_an_id_is_known_by_its_package(
    history: History,
) -> None:
    """The first catalog of this repository named its packages and had no ``id``."""
    first = history.commit()
    history.commit("the folders moved")
    history.index({"name": "legacy-feed", "kind": "source",
                   "versions": [version("0.1.0", first)]}, key="plugins")  # fmt: skip
    history.commit("the first catalog")
    moved = history.commit("another commit for the same version")
    feed = {**line("feed", version("0.1.0", moved)), "id": "me.feed", "package": "legacy-feed"}
    history.listed(feed)
    assert history.run() == 0
    assert history.released() == {"me.feed": {"0.1.0": at(1)}}


def test_only_the_first_parent_history_counts(history: History) -> None:
    """The time of a version that a merge brings is the merge's, not the one on the branch."""
    first = history.commit()
    chart = version("1.0.0", first)
    history.listed(line("chart", chart))
    history.git("checkout", "-q", "-b", "side")
    history.listed(line("chart", chart, version("1.1.0", first)))
    history.commit("more work")
    history.git("checkout", "-q", "main")
    history.steps += 1
    history.git("merge", "-q", "--no-ff", "-m", "merge", "side")
    assert history.run() == 0
    assert history.released()["me/chart"] == {"1.0.0": at(1), "1.1.0": at(5)}


def test_a_written_time_never_changes(history: History) -> None:
    """The writer keeps it when the history is made again with other times, and the check says
    that the two differ."""
    first = history.commit()
    history.listed(line("chart", version("1.0.0", first)))
    history.listed(line("chart", version("1.0.0", first), version("1.1.0", first)))
    assert history.run() == 0
    before = history.file.read_bytes()
    history.steps += 5
    history.git("commit", "-q", "--amend", "--no-edit")
    assert history.run() == 0 and history.file.read_bytes() == before
    assert history.run("--check") == 1


def test_a_version_leaves_the_file_only_with_its_line(history: History) -> None:
    first = history.commit()
    chart = version("1.0.0", first)
    history.listed(line("chart", chart), line("gone", chart))
    assert history.run() == 0
    history.commit("the times")
    history.listed(line("chart", chart))
    assert history.run("--check") == 1
    assert history.run() == 0
    assert history.released() == {"me/chart": {"1.0.0": at(1)}}
    assert history.run("--check") == 0


def test_a_shallow_clone_is_refused(
    history: History, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = history.commit()
    history.listed(line("chart", version("1.0.0", first)))
    shallow = tmp_path / "shallow"
    history.git("clone", "-q", "--depth", "1", f"file://{history.path}", str(shallow))
    for mode in ([], ["--check"]):
        assert build_releases.main(["--repo", str(shallow), *mode]) == 1
        said = capsys.readouterr().err
        assert "this is a shallow clone" in said and UNSHALLOW in said
    assert not (shallow / "releases.json").exists()


def _never_listed(history: History, first: str) -> None:
    """The catalog names a version that no commit lists."""
    history.revision -= 1
    history.index(line("chart", version("1.0.0", first), version("9.0.0", first)))


def _no_catalog_in_a_commit(history: History, first: str) -> None:
    text = (history.path / "index.json").read_text()
    (history.path / "index.json").unlink()
    history.commit("the catalog is gone")
    (history.path / "index.json").write_text(text)
    history.commit("the catalog is back")


def _catalog_that_is_no_json(history: History, first: str) -> None:
    text = (history.path / "index.json").read_text()
    (history.path / "index.json").write_text("{")
    history.commit("a broken catalog")
    (history.path / "index.json").write_text(text)
    history.commit("the catalog is back")


def _steps_left_out(history: History, first: str) -> None:
    """Three runs of the generator in one commit of the first-parent line."""
    history.revision += 2
    history.listed(line("chart", version("1.0.0", first), version("1.1.0", first)))


def _the_first_commit_is_gone(history: History, first: str) -> None:
    """The whole history made one commit: the commit of 1.0.0 is not on it."""
    history.git("checkout", "-q", "--orphan", "one")
    history.commit("all in one")


@pytest.mark.parametrize(
    "damage",
    [_never_listed, _no_catalog_in_a_commit, _catalog_that_is_no_json, _steps_left_out,
     _the_first_commit_is_gone],
)  # fmt: skip
def test_a_wrong_history_writes_nothing(
    history: History, damage: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    first = history.commit()
    history.listed(line("chart", version("1.0.0", first)))
    damage(history, first)
    assert history.run() == 1
    assert UNSHALLOW in capsys.readouterr().err
    assert not history.file.exists()
    assert history.run("--check") == 1


@pytest.mark.parametrize(
    "text",
    ["{", "[]", '{"schema": "other", "released": {}}',
     '{"schema": "vth.plugin.releases.v1", "released": {"me/chart": {"1.0.0": "yesterday"}}}',
     '{"schema": "vth.plugin.releases.v1", "released": {"me/chart": ["1.0.0"]}}'],
)  # fmt: skip
def test_a_file_that_cannot_be_read_stops_the_run(history: History, text: str) -> None:
    first = history.commit()
    history.listed(line("chart", version("1.0.0", first)))
    history.file.write_text(text)
    assert history.run() == 1 and history.run("--check") == 1
    assert history.file.read_text() == text


# ----------------------------------------------------------------- with the catalog's generator

PAGE = "page/kimnt93/demo"


def write_page(repo: History, *numbers: str) -> None:
    """The entry ``PAGE`` at the last version of ``numbers``."""
    notes = "".join(f'  "{number}": "A version."\n' for number in numbers)
    readme = (
        '---\nkind: page\ntitle: "Demo chart"\nsummary: "An entry of the tests."\n'
        "tags: [demo]\nlicense: MIT\n"
        "support_url: https://github.com/EquitySI/vth-community/issues\n"
        f"changelog:\n{notes}---\n\nDemo chart, described.\n"
    )
    manifest = {
        "schema": "vth.plugin.v1", "name": "demo", "title": "Demo chart", "version": numbers[-1],
        "entry": "index.html", "icon": "chart", "host_api": 1, "permissions": [], "connect": [],
        "sends": "Nothing.",
    }  # fmt: skip
    files = {
        "README.md": readme,
        "src/vth-plugin.json": json.dumps(manifest),
        "src/index.html": f"<!doctype html><p>{numbers[-1]}</p>\n",
    }
    for name, text in files.items():
        target = repo.path / PAGE / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)


def build(path: Path, *args: str) -> int:
    return build_catalog.main(["--repo", str(path), *args])


@pytest.fixture
def released(tmp_path: Path) -> History:
    """``main`` with two releases: the first catalog has no times, as before this file; then the
    times are filled in and a second version is released with them."""
    made = History(tmp_path / "repo")
    (made.path / ".github").mkdir()
    (made.path / ".github/MAINTAINERS").write_text("boss\n")
    write_page(made, "1.0.0")
    made.commit("the entry")
    assert build(made.path) == 0
    made.file.unlink()
    made.commit("catalog")
    assert build(made.path) == 0  # index.json is up to date; the times are not
    made.commit("the times")
    write_page(made, "1.0.0", "1.1.0")
    made.commit("a new version")
    assert build(made.path) == 0
    assert build(made.path, "--check") == 0  # as the workflow checks it, before the commit
    made.commit("catalog")
    return made


def test_a_version_of_this_run_has_the_time_of_the_catalog(released: History) -> None:
    index = json.loads((released.path / "index.json").read_text())
    assert released.released() == {
        "kimnt93/demo": {"1.0.0": at(1), "1.1.0": index["generated_at"]}
    }
    before = released.file.read_bytes()
    assert build(released.path) == 0
    assert released.file.read_bytes() == before and released.git("status", "--porcelain") == ""


@pytest.mark.parametrize("number", ["1.0.0", "1.1.0"])
@pytest.mark.parametrize("committed", [False, True])
def test_the_check_finds_a_time_changed_by_hand(
    released: History,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    number: str,
    committed: bool,
) -> None:
    assert build(released.path, "--check", "--ref", "HEAD") == 0
    copy = tmp_path / "copy"
    shutil.copytree(released.path, copy)
    document = json.loads((copy / "releases.json").read_text())
    document["released"]["kimnt93/demo"][number] = "2026-01-02T03:04:05Z"
    (copy / "releases.json").write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")
    if committed:
        subprocess.run(
            ["git", "-C", str(copy), "-c", "user.name=t", "-c", "user.email=t@example.com",
             "commit", "-qam", "by hand"], check=True,
        )  # fmt: skip
    capsys.readouterr()
    assert build(copy, "--check", "--ref", "HEAD") == 1
    assert f"kimnt93/demo {number}" in capsys.readouterr().out


def test_the_check_needs_the_file(released: History, capsys: pytest.CaptureFixture[str]) -> None:
    released.file.unlink()
    assert build(released.path, "--check") == 1
    assert "releases.json is missing" in capsys.readouterr().out


def test_a_shallow_clone_writes_no_catalog(
    released: History, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_page(released, "1.0.0", "1.1.0", "1.2.0")
    released.commit("a new version")
    shallow = tmp_path / "shallow"
    released.git("clone", "-q", "--depth", "1", f"file://{released.path}", str(shallow))
    before = [(shallow / name).read_bytes() for name in ("index.json", "releases.json")]
    for mode in ([], ["--check"]):
        assert build(shallow, *mode) == 1
        said = capsys.readouterr().err
        assert "this is a shallow clone" in said and UNSHALLOW in said
    assert [(shallow / n).read_bytes() for n in ("index.json", "releases.json")] == before


# --------------------------------------------------------------------------- a pull request


def validate(repo: History, base: str, *more: str) -> int:
    return validate_catalog.main(["--repo", str(repo.path), "--main", "main", "--base", base, *more])


def test_a_pull_request_adds_the_file_once_and_never_edits_it(
    released: History, capsys: pytest.CaptureFixture[str]
) -> None:
    released.git("checkout", "-q", "-b", "backfill", "main~2")  # the commit that adds the file
    assert "releases.json" in released.git("show", "--format=", "--name-only")
    assert validate(released, "main~3") == 0
    released.git("checkout", "-q", "main")
    assert validate(released, "main") == 0
    before = released.file.read_text()
    released.file.write_text(before.replace(at(1), at(2)))
    capsys.readouterr()
    assert validate(released, "main") == 1
    assert "releases.json was edited; only the catalog workflow" in capsys.readouterr().out
    released.file.unlink()
    assert validate(released, "main") == 1
    assert "releases.json was removed" in capsys.readouterr().out


@pytest.mark.parametrize("who", ["kimnt93/other", "kimnt93/demo"])
def test_a_time_of_a_version_that_is_not_listed_is_refused(
    released: History, who: str, capsys: pytest.CaptureFixture[str]
) -> None:
    document = json.loads(released.file.read_text())
    document["released"].setdefault(who, {})["7.0.0"] = at(1)
    released.file.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")
    assert validate(released, "main") == 1
    assert f"{who} 7.0.0 is in releases.json and not in index.json" in capsys.readouterr().out


def test_the_file_belongs_to_the_maintainers(
    released: History, capsys: pytest.CaptureFixture[str]
) -> None:
    released.git("checkout", "-q", "-b", "pr")
    released.git("rm", "-q", "releases.json")
    released.commit("no times")
    capsys.readouterr()
    assert validate(released, "main", "--author", "kimnt93") == 1
    assert "releases.json: belongs to the maintainers" in capsys.readouterr().out
