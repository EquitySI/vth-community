"""The kind `execution-profile` in `make new`, `make check` and `make build`: the entries are made
from `_template/execution-profile`. A file that is incomplete or contradicts itself is refused by
the core's own reader, which names the field (EXP-R1 of Spec 44). No test plans or sends an order,
and none needs an account.
"""

from __future__ import annotations

import re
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
from vector_trading.extensions.contracts import PLUGIN_KIND_LABELS  # noqa: E402
from vector_trading.services.execution.profiles.model import KIND_OF  # noqa: E402

KIND = "execution-profile"
ENTRY = f"{KIND}/kimnt93/calm"
FILE = "src/execution-profile.yaml"
#: The template's placeholder mark, and what replaces it: as long as the mark, so that a picture
#: stays one.
MARK = b"vth-template-placeholder"
MARK_GONE = b"An example of this kind "


def fill(folder: Path, *skipped: str) -> None:
    """The placeholders of a new entry replaced, as its author does, except in ``skipped``."""
    for path in folder.rglob("*"):
        if path.is_file() and path.relative_to(folder).as_posix() not in skipped:
            path.write_bytes(path.read_bytes().replace(MARK, MARK_GONE))


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """The template, the scripts and one finished execution profile, ``ENTRY``."""
    root = tmp_path / "repo"
    leave = shutil.ignore_patterns("node_modules", "__pycache__", "*.egg-info", "build")
    for name in (f"_template/{KIND}", "mk", "scripts"):
        shutil.copytree(ROOT / name, root / name, ignore=leave)
    for name in ("Makefile", "CORE_REVISION"):
        shutil.copy(ROOT / name, root)
    fill(new_entry.create(root, KIND, "kimnt93", "calm"))
    return root


def change(repo: Path, old: str, new: str) -> None:
    """The first ``old`` of the file of ``ENTRY`` replaced by ``new``."""
    path = repo / ENTRY / FILE
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{FILE} has no {old!r}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def checked(repo: Path, *, static: bool = False, entry: str = ENTRY) -> check_entry.Result:
    found = entries.locate(entry)
    assert found is not None
    scratch = repo.parent / "scratch"
    scratch.mkdir(exist_ok=True)
    return check_entry.check_one(found, repo, scratch, static)


# ---------------------------------------------------------------------------- what is refused


def test_a_profile_without_at_end_is_refused_and_the_field_is_named(repo: Path) -> None:
    change(repo, "  at_end: last-order\n", "")
    failed = checked(repo).failed
    assert any(
        line.startswith(f"MAN-PARSE {FILE}") and "timing.at_end: it is missing" in line
        for line in failed
    ), failed


def test_slices_that_cannot_reach_the_order_are_refused(repo: Path) -> None:
    """The template has 10 slices, a window of 10 minutes with one every minute, and 10 slices of at
    most 0.05 of the order fill half of it."""
    change(repo, "share_of_order: 0.2\n", "share_of_order: 0.05\n")
    failed = checked(repo).failed
    assert any(
        line.startswith(f"MAN-PARSE {FILE}")
        and "size.largest_slice.share_of_order: 10 slices of at most 0.05 of the order" in line
        for line in failed
    ), failed


@pytest.mark.parametrize(
    ("old", "new", "field"),
    [
        # `null` is not `none`, and nothing is filled in
        ("pauses: none\n", "pauses:\n", "timing.pauses"),
        # the id of the file is the name of the folder
        ("\nid: calm\n", "\nid: other\n", "id: "),
        # a quoted text is not the number that a share is
        ("share_of_order: 0.2\n", 'share_of_order: "0.2"\n', "size.largest_slice.share_of_order"),
    ],
)
def test_a_wrong_file_is_refused_with_its_field(repo: Path, old: str, new: str, field: str) -> None:
    change(repo, old, new)
    failed = checked(repo, static=True).failed
    assert any(line.startswith("MAN-PARSE ") and field in line for line in failed), failed


def test_the_folder_holds_one_file_and_no_code(repo: Path) -> None:
    (repo / ENTRY / "src" / "helper.py").write_text("x = 1\n", encoding="utf-8")
    failed = checked(repo, static=True).failed
    assert any("holds one file only" in line for line in failed), failed


def test_make_check_exits_1_for_a_broken_file(repo: Path) -> None:
    change(repo, "  at_end: last-order\n", "")
    done = subprocess.run(
        ["make", "check", f"TYPE={KIND}", f"ENTRY={ENTRY}", "STATIC=1", f"PYTHON={sys.executable}"],
        cwd=repo, capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert done.returncode != 0 and f"FAIL {ENTRY} ({KIND})" in done.stdout
    assert "timing.at_end" in done.stdout


# ------------------------------------------------------------------------- what is accepted


def test_a_finished_profile_passes_and_is_built(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = checked(repo)
    assert result.failed == []
    assert f"logic: the core has no rules for an {KIND}." in result.notes
    argv = ["--type", KIND, "--entry", ENTRY, "--repo", str(repo)]
    assert build_entry.main(argv) == 0
    assert f"ok   {ENTRY} ({KIND})" in capsys.readouterr().out


def comments(text: str) -> dict[str, str]:
    """The comment above each key of the file, by the dotted name of the key."""
    found: dict[str, str] = {}
    above: list[str] = []
    path: list[tuple[int, str]] = []
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            above.append(line.lstrip(" #"))
            continue
        key = re.match(r"( *)([a-z_]+):", line)
        if key:
            path = [step for step in path if step[0] < len(key[1])] + [(len(key[1]), key[2])]
            found[".".join(name for _, name in path)] = " ".join(above)
        above = []
    return found


def test_the_template_says_of_every_rule_if_it_is_hard_and_what_none_does() -> None:
    """The kind is the one that vth gives the rule, so a new core cannot leave the template
    behind."""
    found = comments((ROOT / "_template" / KIND / FILE).read_text(encoding="utf-8"))
    for rule, kind in KIND_OF.items():
        assert found[rule].startswith(f"{kind}. "), rule
        assert "`none`" in found[rule], rule


def test_a_new_entry_has_its_own_id_and_a_version(repo: Path) -> None:
    text = (repo / ENTRY / FILE).read_text(encoding="utf-8")
    assert "\nid: calm\n" in text and "my-execution-profile" not in text
    found = entries.locate(ENTRY)
    assert found is not None and entries.version_of(found, repo) == "1.0.0"


def test_the_unchanged_summary_of_the_file_is_no_finished_entry(repo: Path) -> None:
    fill(new_entry.create(repo, KIND, "kimnt93", "second"), FILE)
    failed = checked(repo, static=True, entry=f"{KIND}/kimnt93/second").failed
    assert failed and all(line.startswith(f"ENT-PLACEHOLDER {FILE}") for line in failed), failed


# ------------------------------------------------------------------------------- the lists


def test_the_kind_is_a_kind_of_plain_files() -> None:
    assert KIND in entries.KINDS and KIND not in entries.PACKAGE_KINDS
    assert entries.shape(KIND, False) == KIND
    assert entries.manifest(KIND, ENTRY, False) == f"{ENTRY}/{FILE}"
    template = entries.locate(f"_template/{KIND}/{FILE}")
    assert template is not None and template in entries.every_entry(ROOT)


def test_the_readme_lists_every_kind_by_its_full_name() -> None:
    """The names vth shows: a market profile and an execution profile are two kinds."""
    rows = [
        line.strip("|").split("|")
        for line in (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("| `")
    ]
    listed = {row[0].strip().strip("`"): row[1].strip() for row in rows if len(row) == 3}
    for kind in entries.KINDS:
        assert listed.get(kind) == PLUGIN_KIND_LABELS[kind], kind
    kinds = [
        row[0].strip().strip("`") for row in rows if row[0].strip().strip("`") in entries.KINDS
    ]
    assert kinds.index(KIND) == kinds.index("profile") + 1, "the two profile kinds stand together"
