"""The logic step of `make check` (``scripts/check_entry.py``): the core's logic check judges every
entry of a kind that has rules. The entries are built from the core's own fixtures, in a temporary
repository; the last tests run its real `make check`, the others call the script.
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

import check_entry  # noqa: E402
import entries  # noqa: E402
import new_entry  # noqa: E402
from vector_trading.extensions import logic  # noqa: E402

FIXTURES = Path(logic.__file__).parent / "fixtures" / "execution"
ENTRY = "execution/kimnt93/first"
ISSUE = "https://github.com/EquitySI/vth-community/issues/39"
VERDICT = "holds: {}; broken: {}; not proved: {} (1000 cases, seed 1)"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """The scripts and the execution template in a git repository of its own, with no entry."""
    root = tmp_path / "repo"
    leave = shutil.ignore_patterns("node_modules", "__pycache__", "*.egg-info", "build")
    for name in ("_template/execution", "mk", "scripts"):
        shutil.copytree(ROOT / name, root / name, ignore=leave)
    shutil.copy(ROOT / "Makefile", root)
    shutil.copy(ROOT / "CORE_REVISION", root)
    (root / ".gitignore").write_text("__pycache__/\n")
    git(root, "init", "-q")
    return root


def git(root: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        **{f"GIT_{who}_NAME": "t" for who in ("AUTHOR", "COMMITTER")},
        **{f"GIT_{who}_EMAIL": "t@example.com" for who in ("AUTHOR", "COMMITTER")},
    }
    done = subprocess.run(
        ["git", "-C", str(root), *args], check=True, env=env, capture_output=True, text=True
    )
    return done.stdout.strip()


def add(repo: Path, fixture: str) -> Path:
    """``execution/kimnt93/first``: the template's files around the algorithm of a core fixture."""
    folder = new_entry.create(repo, "execution", "kimnt93", "first")
    listing = folder / "README.md"
    listing.write_text(listing.read_text().replace("vth-template-placeholder", "An example"))
    picture = folder / "assets" / "example.webp"
    picture.write_bytes(picture.read_bytes().replace(b"vth-template-placeholder", b"x" * 24))
    shutil.rmtree(folder / "tests")
    package = f"fixture_{fixture.replace('-', '_')}"
    (code,) = FIXTURES.glob(f"{fixture}/*/src/vth/community_equitysi/{package}/__init__.py")
    text = code.read_text().replace(f'"fixture-{fixture}"', '"kimnt93-first"')
    name = text.split('__all__ = ["')[1].split('"')[0]
    (folder / "src/vth/community_kimnt93/first/__init__.py").write_text(text)
    project = folder / "pyproject.toml"
    project.write_text(project.read_text().replace(":HalfAndRest", f":{name}"))
    return folder


def mark(**changes: str) -> check_entry.Mark:
    values = {"entry": ENTRY, "version": "0.1.0", "rule": "PKG-EXE-R2", "issue": ISSUE}
    return check_entry.Mark(**{**values, "tree": "0" * 40, **changes})


def judge(
    repo: Path, *marks: check_entry.Mark, path: str = ENTRY, static: bool = False
) -> check_entry.Result:
    entry = entries.locate(path)
    assert entry is not None
    scratch = repo.parent / "scratch"
    scratch.mkdir(exist_ok=True)
    return check_entry.check_one(entry, repo, scratch, static, marks=marks)


def answer(monkeypatch: pytest.MonkeyPatch, code: int, *lines: str) -> None:
    """The logic check replaced by a program that prints ``lines`` and exits with ``code``."""
    program = f"import sys; print({chr(10).join(lines)!r}); sys.exit({code})"
    monkeypatch.setattr(check_entry, "LOGIC", (sys.executable, "-c", program))


# ------------------------------------------------------------------------------ the verdict


def test_an_entry_that_keeps_every_rule_passes(repo: Path) -> None:
    add(repo, "good")
    result = judge(repo)
    assert result.failed == []
    rules = "PKG-EXE-R1, PKG-EXE-R2, PKG-EXE-R3"
    assert any(
        line.startswith(f"logic holds: {rules}; broken: none; not proved: none (1000 cases, ")
        for line in result.notes
    ), result.notes


@pytest.mark.parametrize(
    ("fixture", "rule"),
    [
        ("not-pure", "PKG-EXE-R1"),
        ("off-step", "PKG-EXE-R2"),
        ("short-plan", "PKG-EXE-R2"),
        ("wait-past", "PKG-EXE-R3"),
        ("send-other-slice", "PKG-EXE-R3"),
    ],
)
def test_a_broken_entry_fails_and_names_its_rule(repo: Path, fixture: str, rule: str) -> None:
    add(repo, fixture)
    found, verdict = judge(repo).failed
    assert found.startswith(f"{rule} src/vth/community_kimnt93/first/__init__.py:")
    assert f"; broken: {rule}; not proved: none (" in verdict


def test_a_check_that_could_not_run_fails(repo: Path) -> None:
    """The real exit 2: the entry point cannot be imported."""
    folder = add(repo, "good")
    code = folder / "src/vth/community_kimnt93/first/__init__.py"
    code.write_text(code.read_text() + '\nraise RuntimeError("no")\n')
    failed = [line for line in judge(repo).failed if "PKG-EXE-R" in line]
    assert len(failed) == 4 and "holds: none; broken: none; not proved: PKG-EXE-R1" in failed[-1]
    assert all(" not proved: " in line for line in failed)
    assert failed[0].startswith("PKG-EXE-R1 pyproject.toml:0 not proved: ")


@pytest.mark.parametrize(
    ("code", "line"),
    [
        (2, VERDICT.format("PKG-EXE-R1", "none", "PKG-EXE-R2")),
        (0, ""),
        (0, "all is well"),
        (0, VERDICT.format("PKG-EXE-R1", "PKG-EXE-R2", "none")),
        (0, VERDICT.format("PKG-EXE-R1", "none", "PKG-EXE-R2")),
        (1, "Traceback"),
        (3, VERDICT.format("PKG-EXE-R2", "none", "none")),
        (1, VERDICT.format("PKG-EXE-R2", "none", "none")),
    ],
)
def test_only_a_run_that_says_every_rule_holds_passes(
    repo: Path, monkeypatch: pytest.MonkeyPatch, code: int, line: str
) -> None:
    add(repo, "good")
    answer(monkeypatch, code, line)
    assert judge(repo).failed


def test_a_check_that_takes_too_long_fails(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    add(repo, "good")
    program = "import time; time.sleep(60)"
    monkeypatch.setattr(check_entry, "LOGIC", (sys.executable, "-c", program))
    monkeypatch.setattr(check_entry, "LOGIC_TIMEOUT", 1)
    assert judge(repo).failed == ["logic not proved: no result within 1 s."]


def test_a_template_is_not_judged(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    answer(monkeypatch, 1, "PKG-EXE-R2 x:1 no", VERDICT.format("none", "PKG-EXE-R2", "none"))
    result = judge(repo, path="_template/execution")
    assert result.failed == []
    assert "logic: templates are not judged." in result.notes


def test_static_runs_no_code_and_proves_nothing(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    add(repo, "off-step")
    result = judge(repo, static=True)
    assert result.failed == [] and result.unproved
    assert "logic not proved: --static runs no code." in result.notes
    argv = ["--type", "execution", "--entry", ENTRY, "--static", "--repo", str(repo)]
    assert check_entry.main(argv) == 0
    out = capsys.readouterr().out
    assert f"ok   {ENTRY} (execution), its logic not proved\n" in out
    assert out.endswith("1 checked, 0 failed, the logic of 1 not proved.\n")
    assert "holds" not in out


# -------------------------------------------------------------------------------- the marks


def test_a_mark_counts_only_for_its_own_code_version_and_rule(repo: Path) -> None:
    folder = add(repo, "off-step")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "x")
    tree = git(repo, "rev-parse", f"HEAD:{ENTRY}/src")
    result = judge(repo, mark(tree=tree))
    assert result.failed == []
    assert any(n.startswith(f"Broken (known: {ISSUE}): PKG-EXE-R2 src/") for n in result.notes)

    other = judge(repo, mark(tree="0" * 40)).failed
    assert other[0].startswith("PKG-EXE-R2 src/")
    assert other[-1] == f"the mark {ISSUE} is for other code: tree {'0' * 40}, not {tree}."
    for change in ({"version": "0.1.1"}, {"rule": "PKG-EXE-R1"}, {"entry": "execution/a/first"}):
        assert judge(repo, mark(tree=tree, **change)).failed, change

    # What a commit would publish counts, also a file that an ignore rule names.
    (folder / "src" / "note.txt").write_text("one line\n")
    assert judge(repo, mark(tree=tree)).failed


@pytest.mark.parametrize(
    "lines",
    [
        ["PKG-EXE-R2 x:1 not proved: no", VERDICT.format("none", "none", "PKG-EXE-R2")],
        [
            "PKG-EXE-R2 x:1 off",
            "PKG-EXE-R3 x:1 not proved: no",
            VERDICT.format("PKG-EXE-R1", "PKG-EXE-R2", "PKG-EXE-R3"),
        ],
        [
            "PKG-EXE-R2 x:1 off",
            "PKG-EXE-R2 x:1 not proved: another algorithm",
            VERDICT.format("PKG-EXE-R1, PKG-EXE-R3", "PKG-EXE-R2", "none"),
        ],
        [
            "PKG-EXE-R2 x:1 off",
            "PKG-EXE-R3 x:1 off",
            VERDICT.format("PKG-EXE-R1", "PKG-EXE-R2, PKG-EXE-R3", "none"),
        ],
    ],
)
def test_a_mark_never_covers_what_is_not_proved_or_another_rule(
    repo: Path, monkeypatch: pytest.MonkeyPatch, lines: list[str]
) -> None:
    folder = add(repo, "good")
    tree = check_entry.code_tree(folder / "src", repo.parent)
    answer(monkeypatch, 2 if "broken: none" in lines[-1] else 1, *lines)
    assert judge(repo, mark(tree=tree)).failed


def test_the_marks_of_this_repository_can_be_read() -> None:
    check_entry.read_marks()


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{}",
        '["x"]',
        json.dumps([{**vars(mark()), "why": "x"}]),
        json.dumps([{**vars(mark()), "issue": ""}]),
        json.dumps([{**vars(mark()), "issue": "https://example.com/1"}]),
        json.dumps([{**vars(mark()), "tree": "main"}]),
    ],
)
def test_a_list_of_marks_that_is_not_complete_is_refused(tmp_path: Path, text: str) -> None:
    path = tmp_path / "logic_known.json"
    with pytest.raises(check_entry.ConfigError, match="cannot be read"):
        check_entry.read_marks(path)
    path.write_text(text)
    with pytest.raises(check_entry.ConfigError, match=r"logic_known\.json"):
        check_entry.read_marks(path)


# --------------------------------------------------------------------- the real `make check`


def make_check(repo: Path) -> tuple[int, str]:
    if shutil.which("node") is None:
        if os.environ.get("CI"):
            pytest.fail("CI must run `make check`: install node.")
        pytest.skip("node is missing")
    done = subprocess.run(
        ["make", "-C", str(repo), "check", "TYPE=execution", f"ENTRY={ENTRY}",
         f"PYTHON={sys.executable}"],
        capture_output=True, text=True, check=False, timeout=300,
    )  # fmt: skip
    return done.returncode, done.stdout


def test_make_check_refuses_a_broken_entry(repo: Path) -> None:
    add(repo, "off-step")
    code, out = make_check(repo)
    assert code == 2 and f"FAIL {ENTRY} (execution)\n" in out
    assert "     PKG-EXE-R2 src/" in out and "1 checked, 1 failed." in out


def test_make_check_passes_a_marked_entry_until_its_code_changes(repo: Path) -> None:
    folder = add(repo, "off-step")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "x")
    known = mark(tree=git(repo, "rev-parse", f"HEAD:{ENTRY}/src"))
    (repo / "scripts" / "logic_known.json").write_text(json.dumps([vars(known)]))
    code, out = make_check(repo)
    assert code == 0, out
    assert f"Broken (known: {ISSUE}): PKG-EXE-R2 src/" in out

    source = folder / "src/vth/community_kimnt93/first/__init__.py"
    source.write_text(source.read_text() + "# one more line\n")
    code, out = make_check(repo)
    assert code == 2 and "     PKG-EXE-R2 src/" in out and f"(known: {ISSUE})" not in out
