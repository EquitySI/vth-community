"""The copies of ``shared/`` in the packages (SPL-R9): ``scripts/vendor.py`` writes them, and `make
check` compares each one byte for byte and names the file that differs."""

from __future__ import annotations

import importlib.util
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
import vendor  # noqa: E402

ENTRY = "connector/equitysi/first"
COPY = f"{ENTRY}/src/vth/community_equitysi/first/_acme"
DEMOS = {
    "connector/equitysi/binance-demo": "src/vth/community_equitysi/binance_demo/_binance",
    "connector/equitysi/bybit-sandbox": "src/vth/community_equitysi/bybit_sandbox/_bybit",
    "connector/equitysi/dnse-sandbox": "src/vth/community_equitysi/dnse_sandbox/_dnse",
    "connector/equitysi/okx-sandbox": "src/vth/community_equitysi/okx_sandbox/_okx",
}

#: The chat harnesses whose programs print the same `stream-json`.
STREAMS = {
    "harness/equitysi/claude-code": "src/vth/community_equitysi/claude_code/_stream_json",
    "harness/kimnt93/qwen-code": "src/vth/community_kimnt93/qwen_code/_stream_json",
}


def git(root: Path, *args: str) -> None:
    names = {
        f"GIT_{who}_{what}": "t" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")
    }
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", **names}
    subprocess.run(["git", "-C", str(root), *args], check=True, env=env, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository with ``shared/acme`` and one entry that holds a right copy of it."""
    root = tmp_path / "repo"
    (root / "shared/acme/fixtures").mkdir(parents=True)
    (root / "shared/acme/wire.py").write_text("TICK = 1\n")
    (root / "shared/acme/fixtures/order.json").write_text("{}\n")
    (root / COPY).mkdir(parents=True)
    (root / COPY).parent.joinpath("__init__.py").write_text("")
    (root / ".gitignore").write_text("__pycache__/\n")
    git(root, "init", "-q")
    assert vendor.main(["--repo", str(root)]) == 0
    return root


def checked(repo: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    capsys.readouterr()
    code = vendor.main(["--check", "--repo", str(repo)])
    return code, capsys.readouterr().out


def in_make_check(repo: Path) -> list[str]:
    """What ``scripts/check_entry.py`` says about the copies of the entry."""
    entry = entries.locate(ENTRY)
    assert entry is not None
    scratch = repo.parent / "scratch"
    scratch.mkdir(exist_ok=True)
    result = check_entry.check_one(entry, repo, scratch, True)
    return [line for line in result.failed if line.startswith("SHARED")]


def test_a_right_copy_passes(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert (repo / COPY / "wire.py").read_text() == "TICK = 1\n"
    assert (repo / COPY / "fixtures/order.json").read_text() == "{}\n"
    assert checked(repo, capsys) == (0, f"ok   {COPY} = shared/acme (2 files)\n")
    assert in_make_check(repo) == []


@pytest.mark.parametrize(
    ("change", "file", "word"),
    [("byte", "wire.py", "differs"), ("missing", "fixtures/order.json", "missing"),
     ("extra", "more.py", "extra"), ("link", "wire.py", "a link")],
)  # fmt: skip
def test_a_copy_that_is_not_its_source_fails_and_names_the_file(
    repo: Path, capsys: pytest.CaptureFixture[str], change: str, file: str, word: str
) -> None:
    target = repo / COPY / file
    if change == "byte":
        target.write_text("TICK = 2\n")
    elif change == "missing":
        target.unlink()
    elif change == "extra":
        target.write_text("")
    else:
        target.unlink()
        target.symlink_to(repo / "shared/acme" / file)
    code, out = checked(repo, capsys)
    assert code == 1
    assert f"{COPY}/{file}: {word}" in out
    (said,) = in_make_check(repo)
    assert file in said and word in said and "make vendor" in said
    # `make vendor` puts the copy right, whatever was wrong with it.
    assert vendor.main(["--repo", str(repo)]) == 0
    assert checked(repo, capsys)[0] == 0
    assert not target.is_symlink()


def test_the_cache_of_a_run_is_no_file_of_a_copy(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for folder in (repo / COPY, repo / "shared/acme"):
        (folder / "__pycache__").mkdir()
        (folder / "__pycache__/wire.pyc").write_bytes(b"x")
    assert checked(repo, capsys)[0] == 0


def test_a_folder_that_names_nothing_shared_is_the_entrys_own(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / COPY).parent.joinpath("_own").mkdir()
    assert checked(repo, capsys)[0] == 0


def test_a_change_of_a_shared_folder_checks_every_entry_that_holds_a_copy(repo: Path) -> None:
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "first")
    assert check_entry.changed(repo, "HEAD") == []
    (repo / "shared/acme/wire.py").write_text("TICK = 3\n")
    assert [entry.path for entry in check_entry.changed(repo, "HEAD")] == [ENTRY]


def test_the_demo_connectors_hold_the_shared_code_byte_for_byte() -> None:
    """SPL-R9 on this repository: every copy is there and equals its source."""
    held = {copy.place for copy in vendor.copies(ROOT)}
    assert {f"{entry}/{folder}" for entry, folder in DEMOS.items()} <= held
    assert {f"{entry}/tests/_kit" for entry in DEMOS} <= held
    assert [line for copy in vendor.copies(ROOT) for line in copy.differences()] == []


def test_the_harnesses_of_one_stream_hold_the_shared_reader() -> None:
    held = {copy.place: copy for copy in vendor.copies(ROOT)}
    for entry, folder in STREAMS.items():
        copy = held[f"{entry}/{folder}"]
        assert copy.source == ROOT / vendor.SHARED / "stream_json"
        assert copy.differences() == []


def test_every_shared_folder_has_a_name_that_python_can_import() -> None:
    """The copy of ``shared/<name>/`` is the package ``_<name>``: a ``-`` would never be found."""
    shared = [path.name for path in (ROOT / vendor.SHARED).iterdir() if path.is_dir()]
    assert "stream_json" in shared
    assert [name for name in shared if not f"_{name}".isidentifier()] == []


# ------------------------------------------------- the exact exceptions of the moved text


def known_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> tuple[list[str], list[str]]:
    """What ``make check`` fails and notes about an entry of two exact exceptions whose file has
    ``text``."""
    root = tmp_path / "known"
    package = root / ENTRY / "src/vth/community_equitysi/first"
    package.mkdir(parents=True)
    shutil.copy(ROOT / "connector/equitysi/okx-sandbox/pyproject.toml", root / ENTRY)
    (package / "wire.py").write_text(text)
    git(root, "init", "-q")
    entry = entries.locate(ENTRY)
    assert entry is not None
    lines = check_entry._exact(
        "first",
        ("HC-URL", "wire.py", "api.venue-one.com", "the host table"),
        ("SEC-ASSIGN", "wire.py", 'TOKEN = "TOKEN-PLACEHOLDER-ONE"', "a made-up token"),
    )
    monkeypatch.setitem(check_entry.KNOWN_EXACT, ENTRY, lines)
    (root / "scratch").mkdir()
    result = check_entry.check_one(entry, root, root / "scratch", True)
    kinds = ("KNOWN", "HC-URL", "SEC-")
    return (
        [line for line in result.failed if line.startswith(kinds)],
        [line for line in result.notes if line.startswith("known (")],
    )


HOST_LINE = 'HOSTS = ("api.venue-one.com",)\n'
TOKEN_LINE = 'TOKEN = "TOKEN-PLACEHOLDER-ONE"\n'


def test_an_exact_exception_covers_its_own_finding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    failed, noted = known_repo(tmp_path, monkeypatch, HOST_LINE + TOKEN_LINE)
    assert failed == []
    assert len(noted) == 2


@pytest.mark.parametrize(
    ("more", "rule"),
    [('MORE = ("api.venue-two.com",)\n', "HC-URL"),
     ('MORE = ("api.venue-one.com",)\n', "HC-URL"),
     ('MORE = ("https://api.venue-one.com.example",)\n', "HC-URL"),
     ('TOKEN = "TOKEN-PLACEHOLDER-TWO"\n', "SEC-ASSIGN"),
     ('SECRET = "TOKEN-PLACEHOLDER-ONE"\n', "SEC-ASSIGN")],
)  # fmt: skip
def test_another_host_or_another_secret_in_the_same_file_still_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, more: str, rule: str
) -> None:
    failed, noted = known_repo(tmp_path, monkeypatch, HOST_LINE + TOKEN_LINE + more)
    (said,) = failed
    assert said.startswith(rule) and "wire.py:3" in said
    assert len(noted) == 2


@pytest.mark.parametrize(("text", "gone"), [(HOST_LINE, "SEC-ASSIGN"), (TOKEN_LINE, "HC-URL")])
def test_an_exact_exception_whose_finding_is_gone_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str, gone: str
) -> None:
    failed, _ = known_repo(tmp_path, monkeypatch, text)
    (said,) = failed
    assert said.startswith(f"KNOWN {gone}") and "nothing is found there any more" in said


# ------------------------------------------------- the copy of shared/dnse in a plugin's repository

PLUGIN = "connector/kimnt93/dnse-lightspeed-api-v2"
NAMED = ("_dnse/testing.py", "_dnse/wire.py")
#: The two lines, each in its own file, as `shared/dnse/` has them.
LINES = (
    'TOKEN = "TOKEN-PLACEHOLDER-NOT-A-SECRET"',
    'TRADING_TOKEN = "trading_token"  # noqa: S105 - a context name',
)


def plugin_repo(
    tmp_path: Path, path: str = PLUGIN, more: tuple[str, str] = ("", ""), without: str = ""
) -> tuple[list[str], list[str]]:
    """What ``make check`` fails and notes about hosts and secrets of the entry ``path`` that holds
    the two files of ``shared/dnse/``. ``more`` is a file and a line put at its end, ``without`` a
    line that is left out."""
    root = tmp_path / "plugin"
    entry = entries.locate(path)
    assert entry is not None
    folder = f"src/vth/community_{entry.owner}/{entry.name.replace('-', '_')}"
    package = root / path / folder
    (package / "_dnse").mkdir(parents=True)
    project = (ROOT / "connector/equitysi/dnse-sandbox/pyproject.toml").read_text()
    host = 'hosts = ["sb-openapi.dnse.com.vn"]'
    assert host in project
    both = 'hosts = ["openapi.dnse.com.vn", "sb-openapi.dnse.com.vn"]'
    (root / path / "pyproject.toml").write_text(project.replace(host, both))
    for name in NAMED:
        lines = (ROOT / "shared/dnse" / name.removeprefix("_dnse/")).read_text().splitlines()
        kept = [line for line in lines if line.strip() != without]
        (package / name).write_text("\n".join(kept) + "\n")
    if more[0]:
        with (package / more[0]).open("a") as file:
            file.write(more[1] + "\n")
    git(root, "init", "-q")
    (root / "scratch").mkdir()
    result = check_entry.check_one(entry, root, root / "scratch", True)
    return (
        [
            line.replace(f"{folder}/", "")
            for line in result.failed
            if line.startswith(("KNOWN", "HC-URL", "SEC-"))
        ],
        [line for line in result.notes if line.startswith("known (")],
    )


def test_the_two_lines_of_the_plugins_copy_are_known(tmp_path: Path) -> None:
    known = check_entry.KNOWN_EXACT[PLUGIN]
    home = "src/vth/community_kimnt93/dnse_lightspeed_api_v2/"
    assert [(line.rule, line.path, line.what) for line in known] == [
        ("SEC-ASSIGN", home + name, what) for name, what in zip(NAMED, LINES, strict=True)
    ]
    failed, noted = plugin_repo(tmp_path)
    assert failed == []
    assert len(noted) == 2


@pytest.mark.parametrize(
    ("file", "line", "rule"),
    [
        # The same text in another file, also in the other one of the two, or a second time.
        ("reads.py", LINES[0], "SEC-ASSIGN"),
        ("reads.py", LINES[1], "SEC-ASSIGN"),
        ("_dnse/base.py", LINES[0], "SEC-ASSIGN"),
        ("_dnse/wire.py", LINES[0], "SEC-ASSIGN"),
        ("_dnse/testing.py", LINES[1], "SEC-ASSIGN"),
        ("_dnse/testing.py", LINES[0], "SEC-ASSIGN"),
        # Another text in one of the two files.
        ("_dnse/testing.py", 'TOKEN = "TOKEN-PLACEHOLDER-NUMBER-TWO"', "SEC-ASSIGN"),
        ("_dnse/testing.py", 'SECRET = "TOKEN-PLACEHOLDER-NOT-A-SECRET"', "SEC-ASSIGN"),
        ("_dnse/wire.py", 'TRADING_TOKEN = "trading_token_two"', "SEC-ASSIGN"),
        ("_dnse/testing.py", 'MORE = "https://api.venue-one.com"', "HC-URL"),
        ("_dnse/wire.py", 'MORE = "https://api.venue-one.com"', "HC-URL"),
    ],
)
def test_another_file_or_text_of_the_plugin_fails(
    tmp_path: Path, file: str, line: str, rule: str
) -> None:
    failed, noted = plugin_repo(tmp_path, more=(file, line))
    (said,) = failed
    assert said.startswith(f"{rule} ") and f"{file}:" in said
    assert len(noted) == 2


@pytest.mark.parametrize(
    "path", ["connector/kimnt93/dnse-other", "connector/equitysi/dnse-lightspeed-api-v2"]
)
def test_the_two_lines_in_another_package_fail(tmp_path: Path, path: str) -> None:
    failed, noted = plugin_repo(tmp_path, path)
    assert [said.split(":")[0] for said in sorted(failed)] == [f"SEC-ASSIGN {n}" for n in NAMED]
    assert noted == []


@pytest.mark.parametrize("number", [0, 1])
def test_a_known_line_that_the_plugin_no_longer_has_fails(tmp_path: Path, number: int) -> None:
    failed, noted = plugin_repo(tmp_path, without=LINES[number])
    (said,) = failed
    assert said.startswith(f"KNOWN SEC-ASSIGN {NAMED[number]}")
    assert "nothing is found there any more" in said
    assert len(noted) == 1


# ------------------------------------------------- what the demo connectors test and ship

#: Prints the connector classes a plugin gives, and those its contract cases and rules run on.
CASES = """
import importlib, inspect, json, sys, tomllib
entry = sys.argv[1]
sys.path[:0] = [f"{entry}/src", f"{entry}/tests"]
points = tomllib.load(open(f"{entry}/pyproject.toml", "rb"))["project"]["entry-points"]
given = set()
for target in points["vector_trading.connectors"].values():
    module, _, name = target.partition(":")
    found = getattr(importlib.import_module(module), name)
    given |= {found} if inspect.isclass(found) else set(found())
said = {"given": sorted(map(repr, given))}
for name in ("test_contract", "test_rules"):
    module = importlib.import_module(name)
    said[name] = sorted(
        repr(case.connector_class) for case in vars(module).values()
        if inspect.isclass(case) and case.__module__ == name and case.__name__.startswith("Test")
        and "connector_class" in vars(case)
    )
print(json.dumps(said))
"""


def without_a_case(entry: Path) -> dict[str, list[str]]:
    """The connector classes of ``entry`` that its contract cases and its rules do not run on."""
    done = subprocess.run(
        [sys.executable, "-P", "-B", "-c", CASES, str(entry)], capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
    said = json.loads(done.stdout)
    assert said["given"]
    return {
        name: [found for found in said["given"] if found not in said[name]]
        for name in ("test_contract", "test_rules")
    }


@pytest.mark.parametrize("entry", sorted(DEMOS))
def test_each_demo_connector_has_a_contract_case_of_its_own_class(entry: str) -> None:
    assert without_a_case(ROOT / entry) == {"test_contract": [], "test_rules": []}


@pytest.mark.parametrize("change", ["no case", "the base"])
def test_a_demo_connector_without_a_contract_case_of_its_own_is_named(
    tmp_path: Path, change: str
) -> None:
    entry = tmp_path / "entry"
    skip = shutil.ignore_patterns("__pycache__", "*.egg-info")
    shutil.copytree(ROOT / "connector/equitysi/bybit-sandbox", entry, ignore=skip)
    suite = entry / "tests/test_contract.py"
    text = suite.read_text()
    line = "    connector_class = BybitSandbox\n"
    assert line in text
    other = "    connector_class = BybitSandbox.__mro__[1]\n" if change == "the base" else ""
    suite.write_text(text.replace(line, other))
    found = without_a_case(entry)
    assert [name for name in found["test_contract"] if "BybitSandbox" in name]
    assert found["test_rules"] == []


@pytest.mark.parametrize("entry", sorted(DEMOS))
def test_the_built_package_holds_the_shared_code_and_not_the_test_kit(
    entry: str, tmp_path: Path
) -> None:
    """What `make build` installs: every file of the venue's copy, and none of ``shared/kit``."""
    assert build_entry.build_package(ROOT / entry, tmp_path) == []
    (stage,) = tmp_path.glob("stage-*")
    files = {path.relative_to(stage).as_posix() for path in stage.rglob("*") if path.is_file()}
    copy = Path(DEMOS[entry]).relative_to("src").as_posix()
    source = ROOT / vendor.SHARED / copy.rpartition("/_")[2]
    assert {file for file in files if file.startswith(f"{copy}/")} >= {
        f"{copy}/{path.relative_to(source).as_posix()}"
        for path in source.rglob("*") if path.is_file() and "__pycache__" not in path.parts
    }  # fmt: skip
    kit = {path.name for path in (ROOT / vendor.SHARED / "kit").glob("*.py")} - {"__init__.py"}
    assert kit
    assert not [file for file in files if "kit" in file.split("/") or "_kit" in file.split("/")]
    assert not [file for file in files if Path(file).name in kit or "tests" in file.split("/")]


def test_the_saved_requests_are_those_of_the_core() -> None:
    """``scripts/save_requests.py --check``, while the core at CORE_REVISION has the classes."""
    if importlib.util.find_spec("vector_trading.connectors.venues.binance") is None:
        pytest.skip("this core has no venue code any more")
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / "save_requests.py"), "--check"],
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stdout + done.stderr
