"""The entry scripts: where entries are (``scripts/entries.py``), `make new`
(``scripts/new_entry.py``), `make check` (``scripts/check_entry.py``), `make build`
(``scripts/build_entry.py``) and the page mock host (``scripts/js-host/host.mjs``). The checks
run with ``--static`` where the test is about the script, not about the entry's own code.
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
from vector_trading.services.js_plugins import SHIM_SOURCE  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures" / "js-host"
JSDOM = SCRIPTS / "js-host" / "node_modules" / "jsdom"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A copy of the repository's templates and scripts, with no entry."""
    for name in ("_template", "mk", "scripts"):
        shutil.copytree(
            ROOT / name,
            tmp_path / name,
            ignore=shutil.ignore_patterns("node_modules", "__pycache__", "*.egg-info", "build"),
        )
    return tmp_path


def former_entry(repo: Path) -> entries.Entry:
    """An entry of ``FORMER``, its package in the folder ``0.2.0/`` with a README of its own."""
    path = entries.FORMER[1]
    folder = repo / path
    shutil.copytree(repo / "_template" / "execution", folder)
    (folder / "0.2.0").mkdir()
    for name in ("pyproject.toml", "src", "tests"):
        (folder / name).rename(folder / "0.2.0" / name)
    project = folder / "0.2.0" / "pyproject.toml"
    project.write_text(project.read_text().replace('version = "0.1.0"', 'version = "0.2.0"'))
    (folder / "0.2.0" / "README.md").write_text("The package's own README.\n")
    entry = entries.locate(path)
    assert entry is not None
    return entry


def files_of(folder: Path) -> set[str]:
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


def test_locate() -> None:
    assert entries.locate("dataset/kimnt93/foo/0.1.0/src/x.py") == entries.Entry(
        "dataset", "dataset/kimnt93/foo", "kimnt93", "foo"
    )
    assert entries.locate("page/kimnt93/chart/1.0.0/main.js") == entries.Entry(
        "page", "page/kimnt93/chart", "kimnt93", "chart"
    )
    assert entries.locate("page/kimnt93/chart/src/main.js") == entries.Entry(
        "page", "page/kimnt93/chart", "kimnt93", "chart"
    )
    assert entries.locate("_template/profile/src/profile.yaml") == entries.Entry(
        "profile", "_template/profile", "your-login", "my-profile"
    )
    assert entries.locate("_template/plugin/1.0.0/main.js") is None
    legacy = entries.locate("dataset/equitysi/okx/0.1.0/pyproject.toml")
    assert legacy is not None and legacy.legacy is not None and legacy.owner == "equitysi"
    iceberg = entries.locate("execution/equitysi/iceberg/0.2.0/pyproject.toml")
    assert iceberg is not None and iceberg.legacy is None
    for path in ("README.md", "page/kimnt93", "plugins/kimnt93/chart/1.0.0/main.js", "data/okx"):
        assert entries.locate(path) is None, path


def test_every_kind_has_one_template_and_nothing_else_is_one() -> None:
    assert sorted(p.name for p in (ROOT / "_template").iterdir()) == sorted(entries.KINDS)
    for kind in entries.KINDS:
        folder = ROOT / "_template" / kind
        assert (folder / "README.md").is_file()
        assert (folder / ".agents" / "skills" / f"{kind}-developer" / "SKILL.md").is_file()
        assert any((folder / "docs").glob("*.md"))
        entry = entries.locate(f"_template/{kind}")
        assert entry is not None and entries.version_of(entry), kind


def test_rewrite_replaces_each_token_once() -> None:
    table = new_entry.tokens("dataset", "demo", "my-dataset-two")
    text = (
        "your-login.my-dataset vth.community_your_login.my_dataset your-login-my-dataset "
        "my-dataset your-login your_login_my_dataset"
    )
    assert new_entry.rewrite(text, table) == (
        "demo.my-dataset-two vth.community_demo.my_dataset_two demo-my-dataset-two "
        "my-dataset-two demo demo_my_dataset_two"
    )


@pytest.mark.parametrize("kind", sorted(entries.KINDS))
def test_new_entry_has_the_new_identity(repo: Path, kind: str) -> None:
    owner, name = entries.TEMPLATES[kind]
    folder = new_entry.create(repo, kind, "alice-b", "my-thing")
    assert folder == repo / kind / "alice-b" / "my-thing"
    for path in folder.rglob("*"):
        if path.is_file() and path.suffix not in (".webp", ".png"):
            text = path.read_text(encoding="utf-8")
            assert owner not in text and owner.replace("-", "_") not in text, path
            assert name not in text and name.replace("-", "_") not in text, path
    assert "ROOT ?= ../../..\n" in (folder / "Makefile").read_text()
    assert f"kind: {kind}\n" in (folder / "README.md").read_text()
    if kind in ("connector", "dataset", "execution"):
        assert (folder / "src/vth/community_alice_b/my_thing/__init__.py").is_file()
        assert 'name = "alice-b.my-thing"' in (folder / "pyproject.toml").read_text()
    assert (folder / "src").is_dir()
    assert not [p for p in folder.rglob("*") if entries.is_version(p.name)]
    assert (folder / f".agents/skills/{kind}-developer/SKILL.md").is_file()


@pytest.mark.parametrize(
    ("owner", "name"), [("vth", "x"), ("Bad", "x"), ("kimnt93", "Bad_Slug"), ("kimnt93", "")]
)
def test_new_entry_refuses_a_bad_identity(repo: Path, owner: str, name: str) -> None:
    with pytest.raises(new_entry.ConfigError):
        new_entry.create(repo, "dataset", owner, name)


def test_new_entry_refuses_a_former_kind_and_a_legacy_name(repo: Path) -> None:
    with pytest.raises(new_entry.ConfigError, match="the kind must be one of"):
        new_entry.create(repo, "plugin", "kimnt93", "x")
    with pytest.raises(new_entry.ConfigError, match="legacy package"):
        new_entry.create(repo, "dataset", "equitysi", "okx")


def test_new_entry_refuses_an_existing_folder(repo: Path) -> None:
    new_entry.create(repo, "profile", "kimnt93", "spot")
    with pytest.raises(new_entry.ConfigError, match="already exists"):
        new_entry.create(repo, "profile", "kimnt93", "spot")


def test_new_entry_refuses_a_name_that_repeats_the_owner(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["--type", "page", "--owner", "kimnt93", "--repo", str(repo)]
    assert new_entry.main([*argv, "--slug", "kimnt93-trading-stats"]) == 2
    assert capsys.readouterr().err == (
        "error: kimnt93-trading-stats repeats the owner; use trading-stats: vth shows "
        "kimnt93/trading-stats.\n"
    )
    assert not (repo / "page").exists()


def test_new_entry_refuses_a_name_the_owner_has_for_another_kind(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["--slug", "trading-stats", "--repo", str(repo)]
    assert new_entry.main(["--type", "page", "--owner", "kimnt93", *argv]) == 0
    folder = "page/kimnt93/trading-stats"
    assert capsys.readouterr().out == (
        f"Made {folder} from _template/page.\n"
        "Next: write README.md for the person who installs it, put your own pictures in assets/, "
        f"then `make check TYPE=page ENTRY={folder}`.\n"
    )
    assert new_entry.main(["--type", "dataset", "--owner", "kimnt93", *argv]) == 2
    assert capsys.readouterr().err == (
        "error: kimnt93/trading-stats is a page already; one owner uses a name once.\n"
    )
    assert new_entry.main(["--type", "dataset", "--owner", "alice", *argv]) == 0


def test_new_entry_leaves_out_what_a_local_build_made(repo: Path) -> None:
    built = repo / "_template/connector/src/your_login.my_connector.egg-info"
    built.mkdir()
    (built / "PKG-INFO").write_text("Name: your-login.my-connector\n")
    (repo / "_template/connector/build").mkdir()
    (repo / "_template/connector/build/x.txt").write_text("x\n")
    folder = new_entry.create(repo, "connector", "kimnt93", "venue")
    leftovers = [p for p in folder.rglob("*") if "egg-info" in p.name or p.name == "build"]
    assert leftovers == []


@pytest.mark.parametrize("kind", sorted(entries.KINDS))
def test_template_passes_and_its_copy_fails_only_on_placeholders(
    repo: Path, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    argv = ["--type", kind, "--entry", f"_template/{kind}", "--static", "--repo", str(repo)]
    assert check_entry.main(argv) == 0, capsys.readouterr().out
    new_entry.create(repo, kind, "kimnt93", "first")
    entry = entries.locate(f"{kind}/kimnt93/first")
    assert entry is not None
    failed = check_entry.check_one(entry, repo, repo / "scratch", static=True).failed
    assert failed and all(line.startswith("ENT-PLACEHOLDER ") for line in failed), failed


def test_a_recipe_with_src_is_checked_and_built(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``docs/RECIPE.md`` of the dataset template: no package, one ``src/dataset.json``."""
    folder = new_entry.create(repo, "dataset", "kimnt93", "majors")
    own_listing(folder)
    (folder / "pyproject.toml").unlink()
    shutil.rmtree(folder / "tests")
    shutil.rmtree(folder / "src")
    (folder / "src").mkdir()
    guide = (folder / "docs" / "RECIPE.md").read_text()
    recipe = guide.split("```json\n")[1].split("```")[0]
    (folder / "src" / "dataset.json").write_text(recipe)
    listing = folder / "README.md"
    listing.write_text(listing.read_text().replace('"0.1.0":', '"1.0.0":'))
    entry = entries.locate("dataset/kimnt93/majors")
    assert entry is not None and not entries.is_package(entry, repo)
    argv = ["--type", "dataset", "--entry", "dataset/kimnt93/majors", "--repo", str(repo)]
    assert check_entry.main([*argv, "--static"]) == 0, capsys.readouterr().out
    assert build_entry.main(argv) == 0, capsys.readouterr().out
    (folder / "src" / "dataset.json").write_text("{}\n")
    assert check_entry.main([*argv, "--static"]) == 1 and build_entry.main(argv) == 1


def own_listing(folder: Path) -> None:
    """The placeholders of a new entry replaced, as its author does: the text of ``README.md`` and
    the example picture."""
    listing = folder / "README.md"
    listing.write_text(listing.read_text().replace("vth-template-placeholder", "An example"))
    for picture in (folder / "assets").glob("*"):
        picture.write_bytes(picture.read_bytes().replace(b"vth-template-placeholder", b"x" * 24))


@pytest.mark.parametrize("kind", sorted(entries.KINDS))
def test_an_entry_is_checked_and_built_and_nothing_is_written_beside_it(
    repo: Path, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    folder = new_entry.create(repo, kind, "kimnt93", "first")
    own_listing(folder)
    entry = entries.locate(f"{kind}/kimnt93/first")
    version = "0.1.0" if kind in entries.PACKAGE_KINDS else "1.0.0"
    assert entry is not None and entries.version_of(entry, repo) == version
    before = files_of(repo)
    argv = ["--type", kind, "--entry", f"{kind}/kimnt93/first", "--repo", str(repo)]
    assert check_entry.main([*argv, "--static"]) == 0, capsys.readouterr().out
    assert build_entry.main(argv) == 0, capsys.readouterr().out
    assert files_of(repo) == before


@pytest.mark.parametrize("kind", ["page", "connector"])
def test_a_folder_named_after_a_version_is_refused(repo: Path, kind: str) -> None:
    folder = new_entry.create(repo, kind, "kimnt93", "mixed")
    own_listing(folder)
    (folder / "docs" / "0.0.1").mkdir()
    (folder / "docs" / "0.0.1" / "notes.md").write_text("Notes.\n")
    entry = entries.locate(f"{kind}/kimnt93/mixed")
    assert entry is not None
    (failed,) = check_entry.check_one(entry, repo, repo / "scratch", static=True).failed
    assert failed.startswith("ENT-VERSION-FOLDER docs/0.0.1 ")


def test_no_copy_holds_a_folder_named_after_a_version(repo: Path) -> None:
    """One entry of each kind and one of ``FORMER``: each copy holds the entry's files as they are;
    the files of the version folder ``FORMER`` allows are at the root of its copy."""
    former = former_entry(repo)
    for kind in entries.KINDS:
        folder = new_entry.create(repo, kind, "kimnt93", f"a-{kind}")
        entry = entries.locate(f"{kind}/kimnt93/a-{kind}")
        assert entry is not None
        assert files_of(entries.stage(entry, repo, repo / "scratch")) == files_of(folder)
    copy = entries.stage(former, repo, repo / "scratch")
    assert copy == repo / "scratch" / "execution" / "equitysi.iceberg"
    assert entries.version_of(former, repo) == "0.2.0"
    assert {"pyproject.toml", "README.md", "Makefile"} <= files_of(copy)
    assert (copy / "README.md").read_bytes() == (repo / former.path / "README.md").read_bytes()
    folders = [p for p in (repo / "scratch").rglob("*") if p.is_dir()]
    assert folders and not [p for p in folders if entries.is_version(p.name.removeprefix("v"))]


def test_no_folder_of_this_repository_is_named_after_a_version() -> None:
    """Only the two entries of ``FORMER`` still have one."""
    git = ["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    listed = subprocess.run(git, capture_output=True, text=True, check=True).stdout.split("\0")
    named = {
        "/".join(parts[: n + 1])
        for parts in (Path(path).parts[:-1] for path in listed)
        for n, part in enumerate(parts)
        if entries.is_version(part.removeprefix("v"))
    }
    assert named == {f"{entries.FORMER[0]}/0.1.0", f"{entries.FORMER[1]}/0.2.0"}


def test_check_refuses_a_folder_that_is_no_entry(repo: Path) -> None:
    argv = ["--type", "dataset", "--entry", "mk", "--static", "--repo", str(repo)]
    assert check_entry.main(argv) == 2
    new_entry.create(repo, "profile", "kimnt93", "spot")
    argv = ["--type", "dataset", "--entry", "profile/kimnt93/spot", "--static", "--repo", str(repo)]
    assert check_entry.main(argv) == 2


def test_build_installs_the_package_and_writes_nothing_into_the_repository(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = new_entry.create(repo, "execution", "kimnt93", "slicer")
    before = sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*"))
    argv = ["--type", "execution", "--entry", "execution/kimnt93/slicer", "--repo", str(repo)]
    assert build_entry.main(argv) == 0
    assert "installed and loaded: 0.1.0" in capsys.readouterr().out
    assert sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*")) == before
    project = folder / "pyproject.toml"
    project.write_text(project.read_text().replace('kind = "execution"', 'kind = "connector"'))
    assert build_entry.main(argv) == 1
    assert "FAIL execution/kimnt93/slicer" in capsys.readouterr().out


# ---------------------------------------------------------------------------------- mock host


def host(folder: Path, tmp_path: Path) -> tuple[int, list[str]]:
    if shutil.which("node") is None or not JSDOM.is_dir():
        if os.environ.get("CI"):
            pytest.fail("CI must run the mock host: install node and `make install-js`.")
        pytest.skip("node or jsdom is missing: `make install-js`.")
    shim = tmp_path / "shim.js"
    shim.write_text(SHIM_SOURCE, encoding="utf-8")
    done = subprocess.run(
        ["node", str(check_entry.HOST), "--dir", str(folder), "--shim", str(shim)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    found = [json.loads(line) for line in done.stdout.splitlines()]
    assert all(item["path"].startswith("src/") for item in found)
    return done.returncode, [item["message"] for item in found]


def test_host_passes_the_template_page(tmp_path: Path) -> None:
    assert host(ROOT / "_template" / "page" / "src", tmp_path) == (0, [])


def test_host_reports_every_broken_rule(tmp_path: Path) -> None:
    code, messages = host(FIXTURES / "bad" / "src", tmp_path)
    outside = "an origin its manifest's connect does not name."
    assert code == 1
    assert messages == [
        f"uses import() to https://outside.invalid/m.js, {outside}",
        "uses import() of a computed URL; import only the folder's own modules, by literal path.",
        f"uses fetch to https://outside.invalid/x, {outside}",
        f"uses WebSocket to wss://outside.invalid/socket, {outside}",
        f"uses EventSource to https://outside.invalid/events, {outside}",
        f"uses sendBeacon to https://outside.invalid/beacon, {outside}",
        f"uses window.open to https://outside.invalid/page, {outside}",
        f"uses XMLHttpRequest to https://outside.invalid/xhr, {outside}",
        "calls market.datasets without the permission market.read.",
        'calls vth.ui.setStatus with {"state":"ok","detail":"wrong state"}; '
        'state is "running" or "disconnected".',
        "reports an error: thrown after load",
        "never called vth.ui.setStatus within 2000 ms of loading; call it once it has rendered.",
    ]


def test_host_refuses_a_file_outside_the_folder(tmp_path: Path) -> None:
    source = tmp_path / "page" / "src"
    shutil.copytree(ROOT / "_template" / "page" / "src", source)
    page = source / "index.html"
    page.write_text(
        page.read_text().replace(
            "</head>", '<script src="https://cdn.invalid/x.js"></script></head>'
        )
    )
    code, messages = host(source, tmp_path)
    assert code == 1
    assert any("cdn.invalid" in m for m in messages)


# ---------------------------------------------------------------------------------- git clones


def run_git(root: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    done = subprocess.run(
        ["git", "-C", str(root), *args], check=True, env=env, capture_output=True, text=True
    )
    return done.stdout.strip()


def commit(root: Path) -> str:
    run_git(root, "add", "-A")
    run_git(root, "commit", "-q", "-m", "change")
    return run_git(root, "rev-parse", "HEAD")


def test_an_entry_is_checked_as_git_publishes_it(tmp_path: Path) -> None:
    """Ignored files (caches, *.egg-info) are left out of the copy the checker reads; a tracked
    symbolic link stays a link, so the core's link rule still sees it."""
    root = tmp_path / "repo"
    folder = root / "dataset" / "kimnt93" / "feed"
    (folder / "src" / "feed.egg-info").mkdir(parents=True)
    (folder / "pyproject.toml").write_text('[project]\nname = "kimnt93.feed"\n')
    (folder / "src" / "code.py").write_text("x = 1\n")
    (folder / "src" / "feed.egg-info" / "PKG-INFO").write_text("Home-page: x\n")
    (folder / "README.md").write_text("A feed.\n")
    os.symlink("README.md", folder / "LINK.md")
    (root / ".gitignore").write_text("*.egg-info/\n")
    run_git(root, "init", "-q")
    run_git(root, "add", "-A")
    entry = entries.locate("dataset/kimnt93/feed")
    assert entry is not None
    copy = entries.stage(entry, root, tmp_path / "scratch")
    found = sorted(p.relative_to(copy).as_posix() for p in copy.rglob("*") if not p.is_dir())
    assert found == ["LINK.md", "README.md", "pyproject.toml", "src/code.py"]
    assert (copy / "LINK.md").is_symlink()


def released(repo: Path, kind: str, *, yanked: bool = False) -> tuple[entries.Entry, Path]:
    """``<kind>/kimnt93/first``, committed, and the catalog that lists its version there."""
    folder = new_entry.create(repo, kind, "kimnt93", "first")
    own_listing(folder)
    entry = entries.locate(f"{kind}/kimnt93/first")
    assert entry is not None
    run_git(repo, "init", "-q")
    version = {"version": entries.version_of(entry, repo), "commit": commit(repo)}
    line = {"kind": kind, "owner": "kimnt93", "name": "first",
            "versions": [{**version, "yanked": yanked}]}  # fmt: skip
    if kind in entries.PACKAGE_KINDS:
        line["package"] = "kimnt93.first"
    catalog = {"schema": "vth.plugin.catalog.v3", "entries": [line]}
    (repo / "index.json").write_text(json.dumps(catalog))
    return entry, folder


@pytest.mark.parametrize("kind", ["page", "execution"])
def test_a_released_version_that_changed_is_refused(repo: Path, kind: str) -> None:
    entry, folder = released(repo, kind)
    assert check_entry.check_one(entry, repo, repo / "scratch", static=True).failed == []
    (folder / "tests" / "notes.txt").write_text("a test may change\n")
    assert check_entry.check_one(entry, repo, repo / "scratch", static=True).failed == []
    (folder / "src" / "more.txt").write_text("the code may not\n")
    (failed,) = check_entry.check_one(entry, repo, repo / "scratch", static=True).failed
    assert failed.startswith("ENT-RELEASED ") and "src/more.txt differs" in failed


def test_an_entry_is_compared_with_the_tags_of_its_own_repository(
    repo: Path, tmp_path_factory: pytest.TempPathFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    """``--repository``: the entry is the root of another repository, and the catalog is not read
    (here it lists a commit that repository does not have)."""
    _entry, folder = released(repo, "page")
    own = tmp_path_factory.mktemp("own") / "first"
    shutil.copytree(folder, own)
    run_git(own, "init", "-q")
    commit(own)
    argv = ["--type", "page", "--entry", "page/kimnt93/first", "--static", "--repo", str(repo)]
    argv += ["--repository", str(own)]
    assert check_entry.main(argv) == 0
    assert "not compared with a release: 1.0.0 is not released" in capsys.readouterr().out
    run_git(own, "tag", "v1.0.0")
    assert check_entry.main(argv) == 0
    (folder / "src" / "more.txt").write_text("changed\n")
    assert check_entry.main(argv) == 1
    assert "ENT-RELEASED" in capsys.readouterr().out


@pytest.mark.skipif(not JSDOM.is_dir(), reason="the mock host needs jsdom: make install-js")
@pytest.mark.parametrize("yanked", [True, False])
def test_a_yanked_version_is_not_checked_run_or_tested(repo: Path, yanked: bool) -> None:
    """An entry whose version ``index.json`` marks yanked is left out of the core checker, the
    mock host and the node tests; the same entry, not yanked, fails all three."""
    entry, folder = released(repo, "page", yanked=yanked)
    main = folder / "src" / "main.js"
    broken = '\nif (typeof window !== "undefined") vth.broker.accounts();\n'
    main.write_text(main.read_text() + broken)
    (folder / "tests" / "old.test.js").write_text(
        'require("node:test")("the old version", () => { throw new Error("old"); });\n'
    )
    result = check_entry.check_one(entry, repo, repo / "scratch", static=False)
    api = [f for f in result.failed if f.startswith("JS-API src/main.js")]
    tests = [f for f in result.failed if f.startswith("TESTS")]
    host = [f for f in result.failed if f.startswith(f"{check_entry.HOST_RULE} src/")]
    if yanked:
        assert "yanked, only the secret scan read it, not run: 1.0.0." in result.notes
        assert result.failed == []
    else:
        assert api and tests and host, result.failed


def test_a_built_in_profile_is_checked_against_the_core_profile(repo: Path) -> None:
    folder = repo / "profile" / "equitysi" / "binance-spot"
    shutil.copytree(repo / "_template" / "profile", folder)
    shutil.rmtree(folder / "src")
    own_listing(folder)
    entry = entries.locate("profile/equitysi/binance-spot")
    assert entry is not None and entries.built_in(entry) == "binance_spot"
    result = check_entry.check_one(entry, repo, repo / "scratch", static=False)
    assert (
        "built in: the core's profile binance_spot (no profile.yaml in the entry)." in result.notes
    )
    assert result.failed == []
    (folder / "src").mkdir()
    (folder / "src" / "profile.yaml").write_text("market_id: binance_spot\n")
    failed = check_entry.check_one(entry, repo, repo / "scratch", static=True).failed
    assert any("a built-in profile has no profile.yaml" in line for line in failed), failed
