"""The kind `harness` in `make new`, `make check` and `make build`: the entries are made from
`_template/harness`, and each wrong one is refused by the core's own rule, named here. No test starts
a program but the small script of `harness/equitysi/demo-harness/tests/`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import build_entry  # noqa: E402
import check_entry  # noqa: E402
import entries  # noqa: E402
import new_entry  # noqa: E402

ENTRY = "harness/kimnt93/agent"
CODE = "src/vth/community_kimnt93/agent/__init__.py"
PROGRAM = ROOT / "harness" / "equitysi" / "demo-harness" / "tests" / "demo-agent"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """The template, the scripts and one finished harness entry, ``ENTRY``."""
    root = tmp_path / "repo"
    leave = shutil.ignore_patterns("node_modules", "__pycache__", "*.egg-info", "build")
    for name in ("_template/harness", "mk", "scripts"):
        shutil.copytree(ROOT / name, root / name, ignore=leave)
    for name in ("Makefile", "CORE_REVISION"):
        shutil.copy(ROOT / name, root)
    folder = new_entry.create(root, "harness", "kimnt93", "agent")
    for path in folder.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            path.write_bytes(data.replace(b"vth-template-placeholder", b"An example of this kind "))
    return root


def change(repo: Path, name: str, old: str, new: str) -> None:
    path = repo / ENTRY / name
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{name} has no {old!r}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def checked(repo: Path, *, static: bool = False) -> check_entry.Result:
    entry = entries.locate(ENTRY)
    assert entry is not None
    scratch = repo.parent / "scratch"
    scratch.mkdir(exist_ok=True)
    return check_entry.check_one(entry, repo, scratch, static)


def test_harness_is_a_kind_of_its_own_folder() -> None:
    assert "harness" in entries.KINDS and "harness" in entries.PACKAGE_ONLY_KINDS
    assert entries.PACKAGE_ONLY_KINDS == ("connector", "execution", "harness")
    found = entries.locate("harness/equitysi/demo-harness/pyproject.toml")
    assert found == entries.Entry(
        "harness", "harness/equitysi/demo-harness", "equitysi", "demo-harness"
    )
    assert found in entries.every_entry(ROOT)
    assert entries.locate("_template/harness") in entries.every_entry(ROOT)


def test_a_finished_harness_passes_and_is_built(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = checked(repo)
    assert result.failed == []
    rules = "PKG-HAR-R1, PKG-HAR-R2, PKG-HAR-R3"
    assert any(
        line.startswith(f"logic holds: {rules}; broken: none; not proved: none (")
        for line in result.notes
    ), result.notes
    assert any(line.startswith("tests ") and "passed" in line for line in result.notes)
    argv = ["--type", "harness", "--entry", ENTRY, "--repo", str(repo)]
    assert build_entry.main(argv) == 0
    assert "installed and loaded: 0.1.0" in capsys.readouterr().out


def test_the_unchanged_sends_of_the_template_is_no_finished_entry(repo: Path) -> None:
    folder = new_entry.create(repo, "harness", "kimnt93", "second")
    shutil.rmtree(repo / ENTRY)
    folder.rename(repo / ENTRY)
    found = checked(repo, static=True).failed
    assert any(line.startswith("ENT-PLACEHOLDER pyproject.toml") for line in found), found


# ------------------------------------------------------------- a wrong harness and its rule


def test_a_harness_without_sends_is_refused(repo: Path) -> None:
    project = repo / ENTRY / "pyproject.toml"
    kept = [line for line in project.read_text().splitlines() if not line.startswith("sends")]
    project.write_text("\n".join(kept) + "\n")
    found = checked(repo, static=True).failed
    assert any("sends is required" in line for line in found), found


def test_a_harness_with_a_host_is_refused(repo: Path) -> None:
    change(repo, "pyproject.toml", "hosts = []", 'hosts = ["api.example.com"]')
    found = checked(repo, static=True).failed
    assert any("hosts must be empty" in line for line in found), found


@pytest.mark.parametrize(
    ("old", "new", "rule"),
    [
        # a program that the manifest does not name
        ('programs = ("my-agent",)', 'programs = ("my-agent", "sh")', "PKG-HAR-R3 src/"),
        # a reader that raises on a record that was cut off
        ("except (ValueError, RecursionError):", "except RecursionError:", "PKG-HAR-R2 src/"),
        # words in the order of a set, another one in each process
        ("Start([*words,", "Start([*{*words, 'a', 'b', 'c', 'd'},", "PKG-HAR-R1 src/"),
        # what a class never does
        ("import json\n", "import json\nimport subprocess\n", "SYN-LINT "),
    ],
)
def test_a_wrong_class_is_refused_by_the_rule_of_the_core(
    repo: Path, old: str, new: str, rule: str
) -> None:
    change(repo, CODE, old, new)
    found = checked(repo).failed
    assert any(rule in line for line in found), found


def test_a_reader_with_another_answer_in_each_process_is_refused(repo: Path) -> None:
    """PKG-HAR-R1 is the logic check's: one process alone does not show it."""
    change(repo, CODE, "        if not isinstance(record, dict):\n            return\n", (
        "        if not isinstance(record, dict):\n"
        "            yield Text(str(hash('x')))\n"
        "            return\n"
    ))  # fmt: skip
    found = checked(repo).failed
    assert any("PKG-HAR-R1 src/" in line for line in found), found


def test_a_harness_without_a_manifest_is_not_built(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / ENTRY / "pyproject.toml").unlink()
    argv = ["--type", "harness", "--entry", ENTRY, "--repo", str(repo)]
    assert build_entry.main(argv) == 1
    assert "no pyproject.toml." in capsys.readouterr().out


def test_make_check_exits_1_for_a_wrong_harness(repo: Path) -> None:
    change(repo, "pyproject.toml", "hosts = []", 'hosts = ["api.example.com"]')
    done = subprocess.run(
        ["make", "check", "TYPE=harness", f"ENTRY={ENTRY}", "STATIC=1", f"PYTHON={sys.executable}"],
        cwd=repo, capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert done.returncode != 0 and f"FAIL {ENTRY} (harness)" in done.stdout
    assert "hosts must be empty" in done.stdout


# ------------------------------------------------------------------------------ one real turn


def turn(repo: Path, *words: str) -> subprocess.CompletedProcess[str]:
    """`tests/turn.py` of the entry with the small script of the example, in a home of its own."""
    home = repo.parent / "home"
    home.mkdir(exist_ok=True)
    return subprocess.run(
        [sys.executable, "tests/turn.py", *words],
        cwd=repo / ENTRY, env={**os.environ, "HOME": str(home), "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip


def test_turn_shows_the_events_of_a_real_turn(repo: Path) -> None:
    done = turn(repo, "--program", str(PROGRAM), "two words")
    assert done.returncode == 0, done.stderr
    events = [json.loads(line) for line in done.stdout.splitlines()]
    assert [event["event"] for event in events] == ["delta", "delta", "result"]
    assert events[-1]["response"] == "two words" and events[-1]["status"] == "SUCCESS"


@pytest.mark.parametrize(("message", "code"), [("hello", 0), ("/steps", 0), ("/cut", 1)])
def test_a_turn_that_turn_saves_passes_the_check(repo: Path, message: str, code: int) -> None:
    done = turn(repo, "--program", str(PROGRAM), "--save-as", "a real turn", message)
    assert done.returncode == code, done.stderr
    assert "Take out every key" in done.stderr
    saved = json.loads(done.stdout)
    assert saved["name"] == "a real turn" and saved["output"] and "home" not in saved
    file = repo / ENTRY / "tests" / "harness_answers.json"
    document = json.loads(file.read_text(encoding="utf-8"))
    document["turns"].append(saved)
    file.write_text(json.dumps(document), encoding="utf-8")
    assert checked(repo).failed == []


def test_turn_says_that_the_program_is_not_there(repo: Path) -> None:
    done = turn(repo, "hello")
    assert (done.returncode, done.stdout) == (1, "")
    assert done.stderr.startswith("my-agent was not found")
