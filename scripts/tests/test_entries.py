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


@pytest.mark.parametrize("type_", sorted(entries.TEMPLATES))
def test_new_entry_has_the_new_identity(repo: Path, type_: str) -> None:
    folder = new_entry.create(repo, type_, "alice-b", "my-thing")
    assert folder == repo / entries.entry_path(type_, "alice-b", "my-thing")
    owner, slug = entries.TEMPLATES[type_]
    for path in folder.rglob("*"):
        if path.is_file() and path.suffix != ".webp":
            text = path.read_text(encoding="utf-8")
            assert owner not in text, path
            assert slug not in text and slug.replace("-", "_") not in text, path
    depth = len(folder.relative_to(repo).parts)
    assert f"ROOT ?= {'/'.join(['..'] * depth)}\n" in (folder / "Makefile").read_text()
    if type_ in entries.PACKAGES:
        assert (folder / "src/vth/community_alice_b/my_thing/__init__.py").is_file()
        assert "alice-b.my-thing" in (folder / "pyproject.toml").read_text()
    assert (folder / f".agents/skills/{type_}-developer/SKILL.md").is_file()


@pytest.mark.parametrize(
    ("owner", "slug"), [("vth", "x"), ("Bad", "x"), ("kimnt93", "Bad_Slug"), ("kimnt93", "")]
)
def test_new_entry_refuses_a_bad_identity(repo: Path, owner: str, slug: str) -> None:
    with pytest.raises(new_entry.ConfigError):
        new_entry.create(repo, "data", owner, slug)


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
