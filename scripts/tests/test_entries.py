"""The entry scripts: where entries are (``scripts/entries.py``), `make new`
(``scripts/new_entry.py``), `make check` (``scripts/check_entry.py``) and the plugin mock host
(``scripts/js-host/host.mjs``). The checks run with ``--static`` where the test is about the
script, not about the entry's own code.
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
            ignore=shutil.ignore_patterns("node_modules", "__pycache__"),
        )
    return tmp_path


def test_locate() -> None:
    assert entries.locate("data/kimnt93.foo/src/x.py") == entries.Entry(
        "data", "data/kimnt93.foo", "kimnt93", "foo"
    )
    assert entries.locate("plugins/kimnt93/chart/1.0.0/main.js") == entries.Entry(
        "plugin", "plugins/kimnt93/chart", "kimnt93", "chart"
    )
    assert entries.locate("_template/profile/1.0.0/profile.yaml") == entries.Entry(
        "profile", "_template/profile", "kimnt93", "demo-spot"
    )
    assert entries.locate("_template/execution-rust/native/lib.rs") == entries.Entry(
        "execution", "_template/execution-rust", "kimnt93", "demo-rust"
    )
    assert entries.locate("_template/data-cpp/CMakeLists.txt") == entries.Entry(
        "data", "_template/data-cpp", "kimnt93", "demo-cpp"
    )
    assert entries.locate("_template/plugin-vite/src/App.tsx") is None
    legacy = entries.locate("data/okx/pyproject.toml")
    assert legacy is not None and legacy.legacy and legacy.owner == "equitysi"
    assert entries.locate("README.md") is None
    assert entries.locate("plugins/kimnt93") is None


def test_rewrite_replaces_each_token_once() -> None:
    table = new_entry.tokens("data", "demo", "demo-feed-two")
    text = "kimnt93.demo-feed vth.community_kimnt93.demo_feed kimnt93-demo-feed demo-feed kimnt93"
    assert new_entry.rewrite(text, table) == (
        "demo.demo-feed-two vth.community_demo.demo_feed_two demo-demo-feed-two demo-feed-two demo"
    )


@pytest.mark.parametrize("template", sorted(entries.TEMPLATE_FOLDERS))
def test_new_entry_has_the_new_identity(repo: Path, template: str) -> None:
    type_, owner, slug = entries.TEMPLATE_FOLDERS[template]
    folder = new_entry.create(repo, type_, "alice-b", "my-thing", template)
    assert folder == repo / entries.entry_path(type_, "alice-b", "my-thing")
    for path in folder.rglob("*"):
        if path.is_file() and path.suffix != ".webp":
            text = path.read_text(encoding="utf-8")
            assert owner not in text, path
            assert slug not in text and slug.replace("-", "_") not in text, path
    if template not in entries.LOCAL_ONLY:
        depth = len(folder.relative_to(repo).parts)
        assert f"ROOT ?= {'/'.join(['..'] * depth)}\n" in (folder / "Makefile").read_text()
    if type_ in entries.PACKAGES:
        assert (folder / "src/vth/community_alice_b/my_thing/__init__.py").is_file()
        assert "alice-b.my-thing" in (folder / "pyproject.toml").read_text()
    # A native template shares its type's skill; each other plugin template has its own.
    skill = template if template in ("plugin-worker", "plugin-vite") else type_
    assert (folder / f".agents/skills/{skill}-developer/SKILL.md").is_file()


def test_a_local_only_template_is_no_catalog_entry() -> None:
    assert set(entries.LOCAL_ONLY) <= set(entries.TEMPLATE_FOLDERS)
    paths = {entry.path for entry in entries.every_entry(ROOT)}
    assert "_template/plugin-vite" not in paths
    assert "_template/plugin" in paths


def test_the_vite_template_names_the_new_plugin_in_its_project(repo: Path) -> None:
    folder = new_entry.create(repo, "plugin", "alice-b", "my-chart", "plugin-vite")
    assert json.loads((folder / "vth-plugin.json").read_text())["name"] == "my-chart"
    assert json.loads((folder / "package.json").read_text())["name"] == "my-chart"
    lock = json.loads((folder / "package-lock.json").read_text())
    assert lock["name"] == lock["packages"][""]["name"] == "my-chart"
    assert "alice-b/my-chart --path dist" in (folder / "README.md").read_text()
    assert not (folder / "node_modules").exists() and not (folder / "dist").exists()


@pytest.mark.parametrize(
    ("owner", "slug"), [("vth", "x"), ("Bad", "x"), ("kimnt93", "Bad_Slug"), ("kimnt93", "")]
)
def test_new_entry_refuses_a_bad_identity(repo: Path, owner: str, slug: str) -> None:
    with pytest.raises(new_entry.ConfigError):
        new_entry.create(repo, "data", owner, slug)


def test_new_entry_refuses_a_template_of_another_type(repo: Path) -> None:
    with pytest.raises(new_entry.ConfigError, match="not a template of type data"):
        new_entry.create(repo, "data", "kimnt93", "x", "execution-rust")


def test_a_native_template_names_the_new_package_in_its_build_files(repo: Path) -> None:
    rust = new_entry.create(repo, "execution", "alice-b", "my-thing", "execution-rust")
    module = 'module-name = "vth.community_alice_b.my_thing._native"'
    assert module in (rust / "pyproject.toml").read_text()
    assert 'name = "alice-b-my-thing"' in (rust / "Cargo.toml").read_text()
    cpp = new_entry.create(repo, "data", "alice-b", "my-feed", "data-cpp")
    cmake = (cpp / "CMakeLists.txt").read_text()
    assert "DESTINATION vth/community_alice_b/my_feed)" in cmake
    assert "project(alice_b_my_feed " in cmake


def test_a_native_package_whose_build_script_reaches_the_network_is_not_built(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import build_entry

    (repo / "_template/execution-rust/build.rs").write_text(
        'fn main() {\n    let _ = std::net::TcpStream::connect("example.org:80");\n}\n'
    )
    code = build_entry.main(
        ["--type", "execution", "--entry", "_template/execution-rust", "--repo", str(repo)]
    )
    out = capsys.readouterr().out
    assert code == 1
    assert "nothing was built: a static native rule fails" in out
    assert "HC-BUILDNET build.rs:2 " in out


def test_new_entry_refuses_an_existing_folder(repo: Path) -> None:
    new_entry.create(repo, "profile", "kimnt93", "spot")
    with pytest.raises(new_entry.ConfigError, match="already exists"):
        new_entry.create(repo, "profile", "kimnt93", "spot")


def test_template_passes_and_its_copy_fails_on_placeholders(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        check_entry.main(
            ["--type", "profile", "--entry", "_template/profile", "--static", "--repo", str(repo)]
        )
        == 0
    )
    new_entry.create(repo, "profile", "kimnt93", "spot")
    capsys.readouterr()
    code = check_entry.main(
        ["--type", "profile", "--entry", "profiles/kimnt93/spot", "--static", "--repo", str(repo)]
    )
    out = capsys.readouterr().out
    assert code == 1
    for name in (
        "DESCRIPTION.txt",
        "entry.json",
        "assets/cover.webp",
        "assets/shot-1.webp",
        "assets/shot-2.webp",
    ):
        assert f"ENT-PLACEHOLDER {name} " in out


def test_check_refuses_a_folder_that_is_no_entry(repo: Path) -> None:
    assert (
        check_entry.main(["--type", "data", "--entry", "mk", "--static", "--repo", str(repo)]) == 2
    )
    new_entry.create(repo, "profile", "kimnt93", "spot")
    assert (
        check_entry.main(
            ["--type", "data", "--entry", "profiles/kimnt93/spot", "--static", "--repo", str(repo)]
        )
        == 2
    )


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


def test_host_passes_the_template_plugin(tmp_path: Path) -> None:
    assert host(ROOT / "_template" / "plugin" / "1.0.0", tmp_path) == (0, [])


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
    version = tmp_path / "plug" / "1.0.0"
    shutil.copytree(ROOT / "_template" / "plugin" / "1.0.0", version)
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
    folder = root / "data" / "kimnt93.feed"
    (folder / "src").mkdir(parents=True)
    (folder / "src" / "code.py").write_text("x = 1\n")
    (folder / "src" / "feed.egg-info").mkdir()
    (folder / "src" / "feed.egg-info" / "PKG-INFO").write_text("Home-page: https://x.example\n")
    (folder / "README.md").write_text("A feed.\n")
    os.symlink("README.md", folder / "LINK.md")
    (root / ".gitignore").write_text("*.egg-info/\n")
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, env=env)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, env=env)
    entry = entries.locate("data/kimnt93.feed")
    assert entry is not None
    copy = entries.stage(entry, root, tmp_path / "scratch")
    found = sorted(p.relative_to(copy).as_posix() for p in copy.rglob("*") if not p.is_dir())
    assert found == ["LINK.md", "README.md", "src/code.py"]
    assert (copy / "LINK.md").is_symlink()


@pytest.mark.skipif(not JSDOM.is_dir(), reason="the mock host needs jsdom: make install-js")
@pytest.mark.parametrize("yanked", [True, False])
def test_a_yanked_version_is_not_checked_run_or_tested(repo: Path, yanked: bool) -> None:
    """A version folder ``index.json`` marks yanked is left out of the core checker, the mock host
    and the node tests; the same folder, not yanked, fails all three."""
    folder = new_entry.create(repo, "plugin", "kimnt93", "two-versions")
    shutil.copytree(folder / "1.0.0", folder / "1.0.1")
    manifest = folder / "1.0.1" / "vth-plugin.json"
    manifest.write_text(manifest.read_text().replace('"1.0.0"', '"1.0.1"'))
    suite = folder / "tests" / "main.test.js"
    suite.write_text(suite.read_text().replace('"1.0.0"', '"1.0.1"'))
    old = folder / "1.0.0"
    broken = '\nif (typeof window !== "undefined") vth.broker.accounts();\n'
    (old / "main.js").write_text((old / "main.js").read_text() + broken)
    (old / "tests").mkdir()
    (old / "tests" / "old.test.js").write_text(
        'require("node:test")("the old version", () => { throw new Error("old"); });\n'
    )
    versions = [
        {"version": v, "folder": f"plugins/kimnt93/two-versions/{v}", "yanked": y}
        for v, y in (("1.0.0", yanked), ("1.0.1", False))
    ]
    line = {"id": "kimnt93/two-versions", "owner": "kimnt93", "name": "two-versions"}
    (repo / "index.json").write_text(json.dumps({"plugins": [{**line, "versions": versions}]}))
    entry = entries.locate("plugins/kimnt93/two-versions")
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
    folder = repo / "profiles" / "equitysi" / "binance-spot"
    shutil.copytree(repo / "_template" / "profile", folder)
    shutil.rmtree(folder / "1.0.0")
    entry = entries.locate("profiles/equitysi/binance-spot")
    assert entry is not None and entries.built_in(entry, repo) == "binance_spot"
    result = check_entry.check_one(entry, repo, repo / "scratch", static=False)
    assert "built in: the core's profile binance_spot (no profile.yaml in the entry)." in result.notes
    assert not any(line.startswith(("MAN-", "CON-")) for line in result.failed)
    (folder / "1.0.0").mkdir()
    (folder / "1.0.0" / "profile.yaml").write_text("market_id: binance_spot\n")
    assert entries.built_in(entry, repo) is None
