"""The step of ``index.json`` from version 3 to version 4 (``scripts/build_catalog.py``,
``scripts/validate_catalog.py``), and a chat harness and an execution profile in the catalog.

The first test reads this repository at the last commit whose ``index.json`` was version 3 when the
step was written, so it needs the history of ``main``. The others build small repositories.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import build_catalog  # noqa: E402
import entries  # noqa: E402
import new_entry  # noqa: E402
import validate_catalog  # noqa: E402
from vector_trading.extensions.catalog import parse_catalog  # noqa: E402

V3 = "vth.plugin.catalog.v3"
V4 = "vth.plugin.catalog.v4"
#: ``main`` with the version 3 catalog of 2026-12-31, written by the workflow.
LAST = "65555818431c29abc129db9a34fdb4d4577563bf"
#: What replaces the placeholder mark: as long as the mark, so that a picture stays one.
MARK_GONE = b"An example of this kind "
FIVE = {"profile", "connector", "dataset", "execution", "page"}


# ----------------------------------------------------------------------- the lines of today


def test_every_line_of_version_3_is_the_same_in_version_4() -> None:
    if not entries.ref_exists(ROOT, LAST):
        if os.environ.get("CI"):
            pytest.fail(f"CI must have the history of main: {LAST} is missing.")
        pytest.skip(f"{LAST} is not in this clone: git fetch --unshallow")
    tree = entries.Tree(ROOT, LAST)
    old = json.loads(tree.text("index.json") or "")
    assert old["schema"] == V3 and {line["kind"] for line in old["entries"]} == FIVE
    at = build_catalog.trees(ROOT)
    missing: list[str] = []
    made = build_catalog.generate(tree, old, lambda _found: None, at, missing)
    assert missing == [] and made["schema"] == V4
    # The text, so the order of the lines, of the keys and of the versions counts too.
    for before, after in zip(old["entries"], made["entries"], strict=True):
        assert json.dumps(after) == json.dumps(before), before["id"]
    read = parse_catalog(
        build_catalog.dumps(made), source_id="test", revision="x",
        manifest_at=lambda commit, path: at(commit).text(path),
    )  # fmt: skip
    assert len(read.plugins) == len(old["entries"]) and read.left_out == 0


# --------------------------------------------------------------------------- small repositories


class Repo:
    """A git repository with the real templates, and the two scripts run on it."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.mkdir()
        shutil.copytree(
            ROOT / "_template", path / "_template",
            ignore=shutil.ignore_patterns("__pycache__", "*.egg-info", "build"),
        )  # fmt: skip
        (path / ".github").mkdir()
        (path / ".github" / "MAINTAINERS").write_text("boss\n")
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str) -> str:
        env = {
            **os.environ,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            **{f"GIT_{who}_NAME": "t" for who in ("AUTHOR", "COMMITTER")},
            **{f"GIT_{who}_EMAIL": "t@example.com" for who in ("AUTHOR", "COMMITTER")},
        }
        done = subprocess.run(
            ["git", "-C", str(self.path), *args],
            check=True, env=env, capture_output=True, text=True,
        )  # fmt: skip
        return done.stdout.strip()

    def commit(self, message: str = "change") -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def add(self, kind: str, name: str) -> Path:
        """An entry of ``kimnt93`` from the template, its placeholders replaced."""
        folder = new_entry.create(self.path, kind, "kimnt93", name)
        for path in folder.rglob("*"):
            if path.is_file():
                text = path.read_bytes().replace(b"vth-template-placeholder", MARK_GONE)
                path.write_bytes(text)
        return folder

    def merge(self) -> None:
        """The branch ``pr`` becomes ``main``."""
        self.git("branch", "-f", "main", "pr")

    @property
    def index(self) -> dict[str, Any]:
        return json.loads((self.path / "index.json").read_text())

    def write_index(self, document: dict[str, Any]) -> None:
        (self.path / "index.json").write_text(build_catalog.dumps(document))

    @property
    def released(self) -> dict[str, dict[str, str]]:
        return json.loads((self.path / "releases.json").read_text())["released"]

    def build(self, *args: str) -> int:
        return build_catalog.main(["--repo", str(self.path), *args])

    def validate(self, *args: str) -> int:
        return validate_catalog.main(["--repo", str(self.path), "--main", "main", *args])


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    """``main`` as it is before the step: a page and an execution algorithm in a version 3
    catalog. The branch ``pr`` is checked out."""
    made = Repo(tmp_path / "repo")
    made.add("page", "chart")
    made.add("execution", "slicer")
    made.commit("entries")
    assert made.build() == 0
    made.write_index({**made.index, "schema": V3})
    made.commit("catalog")
    made.git("checkout", "-q", "-b", "pr")
    return made


def test_a_branch_passes_while_the_catalog_is_still_version_3(repo: Repo) -> None:
    """A pull request never edits ``index.json``, so the checks take the file as it is."""
    repo.add("harness", "agent")
    repo.commit("a harness")
    assert repo.validate("--base", "main", "--author", "kimnt93") == 0
    assert repo.build("--check", "--ref", "main") == 0
    assert repo.index["schema"] == V3


def test_the_first_run_on_main_writes_version_4_and_keeps_every_line(repo: Repo) -> None:
    """Also when nothing was released: the version is a change of its own."""
    before, times = repo.index, repo.released
    assert repo.build() == 0
    after = repo.index
    assert (after["schema"], after["revision"]) == (V4, before["revision"] + 1)
    assert after["entries"] == before["entries"] and repo.released == times
    assert repo.build("--check") == 0  # as the workflow checks it before the commit
    repo.commit("catalog")
    text = (repo.path / "index.json").read_text()
    assert repo.build() == 0 and (repo.path / "index.json").read_text() == text


def test_a_harness_has_a_line_a_time_and_a_tag(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.add("harness", "agent")
    commit = repo.commit("a harness")
    before = repo.index
    assert repo.build("--check") == 1
    assert "kimnt93.agent 0.1.0: the released version has no line" in capsys.readouterr().out
    assert repo.build() == 0
    after = repo.index
    assert after["schema"] == V4 and after["entries"][:2] == before["entries"]
    (line,) = after["entries"][2:]
    listing = {key: line.pop(key) for key in ("title", "summary", "tags", "license", "support_url")}
    assert line == {
        "id": "kimnt93.agent", "kind": "harness", "owner": "kimnt93", "name": "agent",
        "package": "kimnt93.agent", "tier": "community", "latest": "0.1.0",
        "versions": [{"version": "0.1.0", "commit": commit, "yanked": False}],
    }  # fmt: skip
    assert listing["tags"] == ["vth-community", "harness"]
    assert repo.released["kimnt93.agent"] == {"0.1.0": after["generated_at"]}
    repo.commit("catalog")
    repo.merge()
    assert repo.validate() == 0 and repo.build("--check") == 0
    capsys.readouterr()
    assert repo.build("--tags") == 0
    assert f"harness/kimnt93/agent/v0.1.0 {commit}" in capsys.readouterr().out.splitlines()


def test_an_execution_profile_has_a_line_a_time_and_a_tag(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    """Beside a market profile: two kinds, two lines, each with its own id."""
    repo.add("execution-profile", "calm")
    repo.add("profile", "spot")
    commit = repo.commit("an execution profile and a market profile")
    before = repo.index
    assert repo.validate("--base", "main", "--author", "kimnt93") == 0, capsys.readouterr().out
    assert repo.build() == 0, capsys.readouterr().out
    after = repo.index
    assert after["schema"] == V4 and after["entries"][:2] == before["entries"]
    lines = {line["id"]: line for line in after["entries"][2:]}
    assert {key: line["kind"] for key, line in lines.items()} == {
        "kimnt93/calm": "execution-profile",
        "kimnt93/spot": "profile",
    }
    line = lines["kimnt93/calm"]
    listing = {key: line.pop(key) for key in ("title", "summary", "tags", "license", "support_url")}
    assert line == {
        "id": "kimnt93/calm", "kind": "execution-profile", "owner": "kimnt93", "name": "calm",
        "tier": "community", "latest": "1.0.0",
        "versions": [{"version": "1.0.0", "commit": commit, "yanked": False}],
    }  # fmt: skip
    assert listing["title"] == "My execution profile"
    assert listing["tags"] == ["vth-community", "execution-profile"]
    assert repo.released["kimnt93/calm"] == {"1.0.0": after["generated_at"]}
    repo.commit("catalog")
    repo.merge()
    assert repo.validate() == 0 and repo.build("--check") == 0
    capsys.readouterr()
    assert repo.build("--tags") == 0
    assert f"execution-profile/kimnt93/calm/v1.0.0 {commit}" in capsys.readouterr().out.splitlines()


# ------------------------------------------------------------------------- what is refused


def _later_kind(document: dict[str, Any]) -> None:
    document["entries"].append({"kind": "bot-template", "owner": "kimnt93", "name": "x"})


def _no_commit(document: dict[str, Any]) -> None:
    del document["entries"][0]["versions"][0]["commit"]


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (_later_kind, "1 line of a kind that the core at CORE_REVISION does not know"),
        (_no_commit, "commit"),
    ],
)
def test_a_line_the_core_leaves_out_or_refuses_is_refused(
    repo: Repo,
    change: Callable[[dict[str, Any]], None],
    said: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """In version 4 the core only counts a line of a kind it does not know. This repository may hold
    none: such a line would be in no list."""
    assert repo.build() == 0
    document = repo.index
    change(document)
    repo.write_index(document)
    repo.commit("by hand")
    assert repo.validate() == 1
    assert said in capsys.readouterr().out


def test_the_generator_writes_no_line_that_the_core_leaves_out(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    document = repo.index
    _later_kind(document)
    repo.write_index(document)
    before = (repo.path / "index.json").read_bytes()
    assert repo.build() == 1
    assert "the generated catalog is refused" in capsys.readouterr().out
    assert (repo.path / "index.json").read_bytes() == before


def test_a_version_3_catalog_holds_no_harness(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.add("harness", "agent")
    repo.commit("a harness")
    assert repo.build() == 0
    repo.write_index({**repo.index, "schema": V3})
    repo.commit("by hand")
    repo.merge()
    assert repo.validate() == 1
    assert "kind must be one of profile, connector, dataset, execution, page" in (
        capsys.readouterr().out
    )


@pytest.mark.parametrize("schema", ["vth.plugin.catalog.v2", "vth.plugin.catalog.v5", None])
def test_any_other_version_is_refused(
    repo: Repo, schema: str | None, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.write_index({**repo.index, "schema": schema})
    assert repo.build() == 1 and repo.validate() == 1
    said = capsys.readouterr()
    assert f"index.json is {schema!r}, not {V3} or {V4}." in said.err
    assert f"index.json must be a {V3} or {V4} document." in said.out


def test_a_pull_request_does_not_write_version_4(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.write_index({**repo.index, "schema": V4})
    repo.commit("by hand")
    assert repo.validate("--base", "main") == 1
    assert "schema was edited; only the catalog workflow writes it" in capsys.readouterr().out


def test_a_harness_name_follows_the_rule_of_a_package(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    """Also when the entry has no ``pyproject.toml``: only a dataset may do without one."""
    folder = repo.path / "harness" / "kimnt93" / "9lives"
    folder.mkdir(parents=True)
    (folder / "README.md").write_text("x\n")
    repo.commit("a name that starts with a digit")
    assert repo.validate() == 1
    assert "harness/kimnt93/9lives: " in capsys.readouterr().out
    with pytest.raises(entries.Failed, match="harness/kimnt93/9lives: "):
        build_catalog.generate(
            entries.Tree(repo.path, "HEAD"), repo.index, lambda _found: None,
            build_catalog.trees(repo.path), [],
        )  # fmt: skip
