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


def former(folder: Path, version: str) -> Path:
    """The entry in ``folder`` in the former layout, as the catalog's listed entries have it: its
    code in ``<version>/``. Goes with the bridge (#40)."""
    target = folder / version
    if (folder / "pyproject.toml").is_file():
        target.mkdir()
        for name in ("pyproject.toml", "src", "tests"):
            (folder / name).rename(target / name)
    else:
        (folder / "src").rename(target)
        for suite in (folder / "tests").glob("*.test.js"):
            suite.write_text(suite.read_text().replace('"src"', f'"{version}"'))
    return target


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
        assert entries.in_src(folder) and entries.versions(folder), kind
        assert not entries.version_folders(folder), kind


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
    assert failed and all(line.startswith("ENT-PLACEHOLDER README.md ") for line in failed), failed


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
    entry = entries.locate("dataset/kimnt93/majors")
    assert entry is not None and not entries.is_package(entry, folder)
    argv = ["--type", "dataset", "--entry", "dataset/kimnt93/majors", "--repo", str(repo)]
    assert check_entry.main([*argv, "--static"]) == 0, capsys.readouterr().out
    assert build_entry.main(argv) == 0, capsys.readouterr().out
    (folder / "src" / "dataset.json").write_text("{}\n")
    assert check_entry.main([*argv, "--static"]) == 1 and build_entry.main(argv) == 1


def own_listing(folder: Path) -> None:
    """The placeholders of a new entry's ``README.md`` replaced, as its author does."""
    listing = folder / "README.md"
    listing.write_text(listing.read_text().replace("vth-template-placeholder", "An example"))


@pytest.mark.parametrize("kind", sorted(entries.KINDS))
@pytest.mark.parametrize("layout", ["src", "former"])
def test_check_and_build_accept_both_layouts(
    repo: Path, capsys: pytest.CaptureFixture[str], kind: str, layout: str
) -> None:
    """An entry with ``src/`` goes through the bridge; one with a version folder, as the catalog's
    listed entries still have, is checked as before."""
    folder = new_entry.create(repo, kind, "kimnt93", "first")
    own_listing(folder)
    version = "0.1.0" if kind in entries.PACKAGE_KINDS else "1.0.0"
    if layout == "former":
        former(folder, version)
    assert entries.versions(folder) == [version]
    assert entries.version_folders(folder) == ([version] if layout == "former" else [])
    before = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))
    argv = ["--type", kind, "--entry", f"{kind}/kimnt93/first", "--repo", str(repo)]
    assert check_entry.main([*argv, "--static"]) == 0, capsys.readouterr().out
    assert build_entry.main(argv) == 0, capsys.readouterr().out
    assert sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*")) == before


def test_the_bridge_names_the_folder_by_the_newest_note_in_the_scratch_copy_only(
    repo: Path,
) -> None:
    folder = new_entry.create(repo, "page", "kimnt93", "chart")
    listing = folder / "README.md"
    notes = '  "1.9.0": "Later."\n  "1.10.0": "The newest."\n  "1.0.0":'
    listing.write_text(listing.read_text().replace('  "1.0.0":', notes))
    entry = entries.locate("page/kimnt93/chart")
    assert entry is not None and entries.versions(folder) == ["1.10.0"]
    copy = entries.stage(entry, repo, repo / "scratch")
    assert entries.version_folders(copy) == ["1.10.0"] and not entries.version_folders(folder)
    for path in (folder / "src").iterdir():
        assert (copy / "1.10.0" / path.name).read_bytes() == path.read_bytes()
        assert (copy / "src" / path.name).read_bytes() == path.read_bytes()
    own_listing(folder)
    result = check_entry.check_one(entry, repo, repo / "scratch", static=True)
    assert [f for f in result.failed if f.startswith("MAN-PARSE 1.10.0/vth-plugin.json")]
    assert "1.10.0/ above is src/ here: only the checker's copy has it." in result.notes


@pytest.mark.parametrize(
    "front", ["", "---\nkind: page\n---\n", "---\nchangelog: [\n---\n", "---\nchangelog: 1\n---\n"]
)
def test_the_bridge_finds_no_version_without_a_changelog(repo: Path, front: str) -> None:
    folder = new_entry.create(repo, "page", "kimnt93", "chart")
    (folder / "README.md").write_text(f"{front}Text.\n")
    entry = entries.locate("page/kimnt93/chart")
    assert entry is not None and entries.versions(folder) == []
    assert check_entry.check_one(entry, repo, repo / "scratch", static=True).failed


@pytest.mark.parametrize("kind", ["page", "connector"])
def test_an_entry_with_both_layouts_is_refused(repo: Path, kind: str) -> None:
    """Only one of the two would be checked."""
    folder = new_entry.create(repo, kind, "kimnt93", "mixed")
    own_listing(folder)
    name = "vth-plugin.json" if kind == "page" else "pyproject.toml"
    source = folder / "src" / name if kind == "page" else folder / name
    (folder / "0.0.1").mkdir()
    shutil.copy2(source, folder / "0.0.1" / name)
    entry = entries.locate(f"{kind}/kimnt93/mixed")
    assert entry is not None
    failed = check_entry.check_one(entry, repo, repo / "scratch", static=True).failed
    assert len(failed) == 1 and "has src/ and the version folder 0.0.1/" in failed[0]
    assert build_entry.build_one(entry, repo, repo / "scratch")[0] == failed


def test_check_refuses_a_folder_that_is_no_entry(repo: Path) -> None:
    argv = ["--type", "dataset", "--entry", "mk", "--static", "--repo", str(repo)]
    assert check_entry.main(argv) == 2
    new_entry.create(repo, "profile", "kimnt93", "spot")
    argv = ["--type", "dataset", "--entry", "profile/kimnt93/spot", "--static", "--repo", str(repo)]
    assert check_entry.main(argv) == 2


def test_a_package_is_staged_one_version_at_a_time(repo: Path) -> None:
    """The core reads a package in its own form: one version's files at the root, the entry's
    listing and other files over them."""
    folder = new_entry.create(repo, "execution", "kimnt93", "slicer")
    shutil.copytree(former(folder, "0.1.0"), folder / "0.2.0")
    (folder / "0.2.0" / "NEW.md").write_text("only in 0.2.0\n")
    entry = entries.locate("execution/kimnt93/slicer")
    assert entry is not None and entries.versions(folder) == ["0.1.0", "0.2.0"]
    staged = entries.stage(entry, repo, repo / "scratch", "0.1.0")
    assert staged == repo / "scratch" / "execution" / "kimnt93.slicer"
    names = {p.relative_to(staged).as_posix() for p in staged.rglob("*") if p.is_file()}
    assert {"pyproject.toml", "README.md", "Makefile"} <= names
    assert "NEW.md" not in names and not any(n.startswith("0.") for n in names)
    staged = entries.stage(entry, repo, repo / "scratch", "0.2.0")
    assert (staged / "NEW.md").is_file()


def test_a_package_with_src_is_staged_as_it_is(repo: Path) -> None:
    folder = new_entry.create(repo, "execution", "kimnt93", "slicer")
    entry = entries.locate("execution/kimnt93/slicer")
    assert entry is not None and entries.is_package(entry, folder)
    staged = entries.stage(entry, repo, repo / "scratch", "0.1.0")
    files = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    assert {p.relative_to(staged).as_posix() for p in staged.rglob("*") if p.is_file()} == files


def test_build_installs_every_version_and_writes_nothing_into_the_repository(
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
    return done.returncode, [json.loads(line)["message"] for line in done.stdout.splitlines()]


def test_host_passes_the_template_page(tmp_path: Path) -> None:
    assert host(ROOT / "_template" / "page" / "src", tmp_path) == (0, [])


def test_host_reports_every_broken_rule(tmp_path: Path) -> None:
    code, messages = host(FIXTURES / "bad" / "1.0.0", tmp_path)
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
    version = tmp_path / "page" / "1.0.0"
    shutil.copytree(ROOT / "_template" / "page" / "src", version)
    page = version / "index.html"
    page.write_text(
        page.read_text().replace(
            "</head>", '<script src="https://cdn.invalid/x.js"></script></head>'
        )
    )
    code, messages = host(version, tmp_path)
    assert code == 1
    assert any("cdn.invalid" in m for m in messages)


def test_an_entry_is_checked_as_git_publishes_it(tmp_path: Path) -> None:
    """Ignored files (caches, *.egg-info) are left out of the copy the checker reads; a tracked
    symbolic link stays a link, so the core's link rule still sees it."""
    root = tmp_path / "repo"
    folder = root / "dataset" / "kimnt93" / "feed"
    (folder / "0.1.0" / "src").mkdir(parents=True)
    (folder / "0.1.0" / "pyproject.toml").write_text('[project]\nname = "kimnt93.feed"\n')
    (folder / "0.1.0" / "src" / "code.py").write_text("x = 1\n")
    (folder / "0.1.0" / "src" / "feed.egg-info").mkdir()
    (folder / "0.1.0" / "src" / "feed.egg-info" / "PKG-INFO").write_text("Home-page: x\n")
    (folder / "README.md").write_text("A feed.\n")
    os.symlink("README.md", folder / "LINK.md")
    (root / ".gitignore").write_text("*.egg-info/\n")
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, env=env)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, env=env)
    entry = entries.locate("dataset/kimnt93/feed")
    assert entry is not None
    copy = entries.stage(entry, root, tmp_path / "scratch", "0.1.0")
    found = sorted(p.relative_to(copy).as_posix() for p in copy.rglob("*") if not p.is_dir())
    assert found == ["LINK.md", "README.md", "pyproject.toml", "src/code.py"]
    assert (copy / "LINK.md").is_symlink()


@pytest.mark.skipif(not JSDOM.is_dir(), reason="the mock host needs jsdom: make install-js")
@pytest.mark.parametrize("yanked", [True, False])
def test_a_yanked_version_is_not_checked_run_or_tested(repo: Path, yanked: bool) -> None:
    """A version folder ``index.json`` marks yanked is left out of the core checker, the mock host
    and the node tests; the same folder, not yanked, fails all three."""
    folder = new_entry.create(repo, "page", "kimnt93", "two-versions")
    shutil.copytree(former(folder, "1.0.0"), folder / "1.0.1")
    manifest = folder / "1.0.1" / "vth-plugin.json"
    manifest.write_text(manifest.read_text().replace('"1.0.0"', '"1.0.1"'))
    suite = folder / "tests" / "main.test.js"
    suite.write_text(suite.read_text().replace('"1.0.0"', '"1.0.1"'))
    listing = folder / "README.md"
    listing.write_text(listing.read_text().replace('  "1.0.0":', '  "1.0.1": "A fix."\n  "1.0.0":'))
    old = folder / "1.0.0"
    broken = '\nif (typeof window !== "undefined") vth.broker.accounts();\n'
    (old / "main.js").write_text((old / "main.js").read_text() + broken)
    (old / "tests").mkdir()
    (old / "tests" / "old.test.js").write_text(
        'require("node:test")("the old version", () => { throw new Error("old"); });\n'
    )
    versions = [
        {"version": v, "folder": f"page/kimnt93/two-versions/{v}", "yanked": y}
        for v, y in (("1.0.0", yanked), ("1.0.1", False))
    ]
    line = {"kind": "page", "owner": "kimnt93", "name": "two-versions", "versions": versions}
    catalog = {"schema": "vth.plugin.catalog.v2", "entries": [line]}
    (repo / "index.json").write_text(json.dumps(catalog))
    entry = entries.locate("page/kimnt93/two-versions")
    assert entry is not None
    result = check_entry.check_one(entry, repo, repo / "scratch", static=False)
    api = [f for f in result.failed if f.startswith("JS-API 1.0.0/main.js")]
    tests = [f for f in result.failed if f.startswith("TESTS")]
    host = [f for f in result.failed if f.startswith(f"{check_entry.HOST_RULE} 1.0.0/")]
    if yanked:
        assert "yanked, not run: 1.0.0." in result.notes
        assert (api, tests, host) == ([], [], [])
    else:
        assert api and tests and host, result.failed


def test_a_built_in_profile_is_checked_against_the_core_profile(repo: Path) -> None:
    folder = repo / "profile" / "equitysi" / "binance-spot"
    shutil.copytree(repo / "_template" / "profile", folder)
    shutil.rmtree(folder / "src")
    entry = entries.locate("profile/equitysi/binance-spot")
    assert entry is not None and entries.built_in(entry, repo) == "binance_spot"
    result = check_entry.check_one(entry, repo, repo / "scratch", static=False)
    assert (
        "built in: the core's profile binance_spot (no profile.yaml in the entry)." in result.notes
    )
    assert not any(line.startswith(("MAN-", "CON-")) for line in result.failed)
    for place in ("1.0.0", "src"):
        (folder / place).mkdir()
        (folder / place / "profile.yaml").write_text("market_id: binance_spot\n")
        assert entries.built_in(entry, repo) is None, place
        shutil.rmtree(folder / place)
