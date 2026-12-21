"""The generator and the validator of the catalog (``scripts/build_catalog.py``,
``scripts/validate_catalog.py``) on small git repositories built in a temporary folder.

Each test starts from a clean ``main`` (one plugin and one package of ``kimnt93``, one package of
``equitysi``, and the catalog the generator wrote) and breaks one rule.
"""

from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
import zlib
from collections.abc import Callable
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import build_catalog  # noqa: E402
import validate_catalog  # noqa: E402

GIT_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
}


def png(width: int = 1280, height: int = 720) -> bytes:
    """A PNG whose header says ``width`` x ``height`` (the checks read headers only)."""

    def chunk(name: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(name + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IEND", b"")


def entry_json(kind: str, title: str, shots: int = 2, alt: str = "A screen of the entry") -> str:
    document = {
        "schema": "vth.entry.v1",
        "kind": kind,
        "title": title,
        "summary": f"{title}: an entry of the tests.",
        "tags": ["vth-community", "demo"],
        "license": "MIT",
        "support_url": "https://github.com/EquitySI/vth-community/issues",
        "cover": {"file": "assets/cover.png", "alt": "The cover of the entry"},
        "screenshots": [{"file": f"assets/shot-{n}.png", "alt": alt} for n in range(1, shots + 1)],
    }
    return json.dumps(document, indent=2) + "\n"


def entry_files(kind: str, title: str, versions: tuple[str, ...]) -> dict[str, bytes | str]:
    changelog = "# Changelog\n\n" + "".join(f"## {v}\n\nA version.\n\n" for v in versions)
    return {
        "entry.json": entry_json(kind, title),
        "DESCRIPTION.txt": f"{title}, described.\n",
        "CHANGELOG.md": changelog,
        "assets/cover.png": png(),
        "assets/shot-1.png": png(),
        "assets/shot-2.png": png(),
    }


def plugin_manifest(name: str, version: str) -> str:
    return json.dumps(
        {
            "schema": "vth.plugin.v1",
            "name": name,
            "title": "Demo chart",
            "version": version,
            "entry": "index.html",
            "icon": "chart",
            "host_api": 1,
            "permissions": ["market.read"],
            "connect": [],
            "sends": "Nothing.",
        }
    )


def pyproject(name: str, version: str, kind: str = "source") -> str:
    return (
        f'[project]\nname = "{name}"\nversion = "{version}"\n\n'
        f'[tool.vth]\nkind = "{kind}"\ncontract_revision = 1\nhosts = ["api.demo.com"]\n'
        'sends = "The symbols."\n'
    )


class Repo:
    """A git repository on a branch, with helpers to write, commit and run the two scripts."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def git(self, *args: str) -> str:
        done = subprocess.run(
            ["git", "-C", str(self.path), *args],
            capture_output=True,
            text=True,
            env={**os.environ, **GIT_ENV},
            check=True,
        )
        return done.stdout.strip()

    def write(self, files: dict[str, bytes | str], prefix: str = "") -> None:
        for rel, content in files.items():
            target = self.path / prefix / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            data = content.encode() if isinstance(content, str) else content
            target.write_bytes(data)

    def remove(self, rel: str) -> None:
        target = self.path / rel
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()

    def commit(self, message: str = "change") -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def catalog(self) -> dict:
        return json.loads((self.path / "index.json").read_text())

    def set_catalog(self, document: dict) -> None:
        (self.path / "index.json").write_text(json.dumps(document, indent=2) + "\n")

    def build(self, *args: str) -> int:
        return build_catalog.main(["--repo", str(self.path), *args])

    def validate(self, *args: str) -> int:
        return validate_catalog.main(["--repo", str(self.path), "--main", "main", *args])

    def pr(self, author: str, *args: str) -> int:
        return self.validate("--base", "main", "--author", author, *args)


PLUGIN = "plugins/kimnt93/demo"
PACKAGE = "data/kimnt93.feed"
OFFICIAL = "data/equitysi.tape"


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    """A clean ``main``: the entries, then the catalog the generator wrote, then a branch."""
    made = Repo(tmp_path / "repo")
    made.path.mkdir()
    made.git("init", "-q", "-b", "main")
    made.write({".github/MAINTAINERS": "# maintainers\nboss\n"})
    made.write(entry_files("js", "Demo chart", ("1.0.0",)), PLUGIN)
    made.write({"1.0.0/vth-plugin.json": plugin_manifest("demo", "1.0.0")}, PLUGIN)
    made.write({"1.0.0/index.html": "<!doctype html><p>demo</p>\n"}, PLUGIN)
    made.write(entry_files("source", "Demo feed", ("0.1.0",)), PACKAGE)
    made.write({"pyproject.toml": pyproject("kimnt93.feed", "0.1.0")}, PACKAGE)
    made.write(entry_files("source", "Tape", ("0.1.0",)), OFFICIAL)
    made.write({"pyproject.toml": pyproject("equitysi.tape", "0.1.0")}, OFFICIAL)
    made.commit("entries")
    made.set_catalog({"schema": "vth.plugin.catalog.v1", "plugins": []})
    assert made.build() == 0
    made.commit("catalog")
    made.git("checkout", "-q", "-b", "pr")
    return made


def test_a_clean_repository_is_valid(repo: Repo) -> None:
    assert repo.validate() == 0
    assert repo.build("--check") == 0
    assert repo.pr("kimnt93") == 0


def test_the_generator_writes_every_derived_field(repo: Repo) -> None:
    lines = {line["id"]: line for line in repo.catalog()["plugins"]}
    assert set(lines) == {"kimnt93/demo", "kimnt93.feed", "equitysi.tape"}
    plugin, package = lines["kimnt93/demo"], lines["kimnt93.feed"]
    assert plugin["tier"] == "community" and lines["equitysi.tape"]["tier"] == "official"
    assert plugin["versions"] == [
        {"version": "1.0.0", "folder": f"{PLUGIN}/1.0.0", "yanked": False}
    ]
    assert plugin["cover"]["path"] == f"{PLUGIN}/assets/cover.png"
    assert plugin["permissions"] == ["market.read"]
    assert package["slug"] == "feed" and package["folder"] == PACKAGE
    assert package["hosts"] == ["https://api.demo.com"]
    first = repo.git("rev-list", "--max-parents=0", "HEAD")
    assert package["versions"][0]["commit"] == first
    assert repo.catalog()["revision"] == 1


def test_a_released_version_without_a_line_fails_the_check(repo: Repo) -> None:
    repo.write({"1.1.0/vth-plugin.json": plugin_manifest("demo", "1.1.0")}, PLUGIN)
    repo.write({"CHANGELOG.md": "# Changelog\n\n## 1.1.0\n\nNew.\n\n## 1.0.0\n\nA version.\n"},
               PLUGIN)  # fmt: skip
    repo.write({"pyproject.toml": pyproject("kimnt93.feed", "0.2.0")}, PACKAGE)
    repo.write({"CHANGELOG.md": "# Changelog\n\n## 0.2.0\n\nNew.\n\n## 0.1.0\n\nOld.\n"}, PACKAGE)
    release = repo.commit("release")
    assert repo.build("--check") == 1
    assert repo.build("--check", "--ref", "main") == 0
    assert repo.build() == 0
    lines = {line["id"]: line for line in repo.catalog()["plugins"]}
    assert lines["kimnt93/demo"]["latest"] == "1.1.0"
    assert lines["kimnt93.feed"]["versions"][-1] == {
        "version": "0.2.0",
        "commit": release,
        "yanked": False,
    }
    assert repo.catalog()["revision"] == 2
    assert repo.build("--check") == 0


def test_an_unchanged_tree_writes_nothing(repo: Repo) -> None:
    before = (repo.path / "index.json").read_text()
    assert repo.build() == 0
    assert (repo.path / "index.json").read_text() == before


def test_an_entry_without_entry_files_is_listed_bare_and_refused_by_the_gate(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("entry.json", "DESCRIPTION.txt", "CHANGELOG.md", "assets"):
        repo.remove(f"{PACKAGE}/{name}")
    repo.commit("no entry files")
    assert repo.build() == 0
    line = {item["id"]: item for item in repo.catalog()["plugins"]}["kimnt93.feed"]
    assert "summary" not in line and "cover" not in line
    assert repo.build("--check") == 0
    assert repo.validate() == 1
    assert "entry.json is missing" in capsys.readouterr().out


def _drop_cover(r: Repo) -> None:
    r.remove(f"{PLUGIN}/assets/cover.png")


def _wrong_size(r: Repo) -> None:
    r.write({"assets/cover.png": png(1281, 720)}, PLUGIN)


def _svg(r: Repo) -> None:
    r.remove(f"{PLUGIN}/assets/cover.png")
    r.write({"assets/cover.svg": '<svg xmlns="http://www.w3.org/2000/svg"/>'}, PLUGIN)
    text = (r.path / PLUGIN / "entry.json").read_text().replace("cover.png", "cover.svg")
    r.write({"entry.json": text}, PLUGIN)


def _one_screenshot(r: Repo) -> None:
    r.remove(f"{PLUGIN}/assets/shot-2.png")
    r.write({"entry.json": entry_json("js", "Demo chart", shots=1)}, PLUGIN)


def _short_alt(r: Repo) -> None:
    r.write({"entry.json": entry_json("js", "Demo chart", alt="short")}, PLUGIN)


def _png_named_webp(r: Repo) -> None:
    r.remove(f"{PLUGIN}/assets/cover.png")
    r.write({"assets/cover.webp": png()}, PLUGIN)
    text = (r.path / PLUGIN / "entry.json").read_text().replace("cover.png", "cover.webp")
    r.write({"entry.json": text}, PLUGIN)


def _reserved_owner(r: Repo) -> None:
    shutil.copytree(r.path / PLUGIN, r.path / "plugins/admin/demo")


def _placeholder(r: Repo) -> None:
    r.write({"DESCRIPTION.txt": "vth-template-placeholder: describe it.\n"}, PLUGIN)


def _bad_package_folder(r: Repo) -> None:
    shutil.copytree(r.path / PACKAGE, r.path / "data/feed")


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (_drop_cover, "cover.png is named by entry.json but is missing"),
        (_wrong_size, "must be exactly 1280x720"),
        (_svg, "SVG"),
        (_one_screenshot, "screenshots must be a list of 2 to 6"),
        (_short_alt, "alt must be plain text of 10 to 140"),
        (_png_named_webp, "the content is png, not webp"),
        (_reserved_owner, "owner 'admin' is reserved"),
        (_placeholder, "placeholder"),
        (_bad_package_folder, "data/<owner>.<slug>"),
    ],
)
def test_an_entry_that_breaks_the_template_fails(
    repo: Repo, change: Callable[[Repo], None], says: str, capsys: pytest.CaptureFixture[str]
) -> None:
    change(repo)
    assert repo.validate() == 1
    assert says in capsys.readouterr().out


def test_a_new_version_by_its_owner_passes(repo: Repo) -> None:
    repo.write({"1.1.0/vth-plugin.json": plugin_manifest("demo", "1.1.0")}, PLUGIN)
    repo.write({"CHANGELOG.md": "# Changelog\n\n## 1.1.0\n\nNew.\n\n## 1.0.0\n\nOld.\n"}, PLUGIN)
    repo.commit()
    assert repo.pr("KimNT93") == 0


def test_a_pull_request_author_who_is_not_the_owner_fails(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.write({"1.1.0/vth-plugin.json": plugin_manifest("demo", "1.1.0")}, PLUGIN)
    repo.commit()
    assert repo.pr("mallory") == 1
    assert "belongs to the owner kimnt93" in capsys.readouterr().out


def test_a_path_of_a_foreign_owner_fails(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    shutil.copytree(repo.path / PLUGIN, repo.path / "plugins/someone/demo")
    repo.commit()
    assert repo.pr("kimnt93") == 1
    assert "belongs to the owner someone" in capsys.readouterr().out


def test_official_paths_need_a_maintainer(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.write({"DESCRIPTION.txt": "Tape, described again.\n"}, OFFICIAL)
    repo.write({"Makefile": "all:\n"})
    repo.commit()
    assert repo.pr("kimnt93") == 1
    assert "belongs to the maintainers" in capsys.readouterr().out
    assert repo.pr("boss") == 0


def test_a_pull_request_cannot_make_its_author_a_maintainer(repo: Repo) -> None:
    repo.write({".github/MAINTAINERS": "boss\nkimnt93\n", "scripts/x.py": "x = 1\n"})
    repo.commit()
    assert repo.pr("kimnt93") == 1


def test_an_edited_released_line_fails(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    document = repo.catalog()
    line = next(x for x in document["plugins"] if x["id"] == "kimnt93.feed")
    line["versions"][0]["commit"] = "0" * 40
    repo.set_catalog(document)
    repo.commit()
    assert repo.pr("kimnt93") == 1
    out = capsys.readouterr().out
    assert "kimnt93.feed 0.1.0: commit was edited" in out


@pytest.mark.parametrize("field", ["title", "summary", "revision"])
def test_a_pull_request_edits_no_generated_field(repo: Repo, field: str) -> None:
    document = repo.catalog()
    if field == "revision":
        document["revision"] = 7
    else:
        document["plugins"][0][field] = "Another text"
    repo.set_catalog(document)
    repo.commit()
    assert repo.pr("kimnt93") == 1


def test_a_pull_request_adds_no_line(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.write({"1.1.0/vth-plugin.json": plugin_manifest("demo", "1.1.0")}, PLUGIN)
    document = repo.catalog()
    line = next(x for x in document["plugins"] if x["id"] == "kimnt93/demo")
    line["versions"].append({"version": "1.1.0", "folder": f"{PLUGIN}/1.1.0", "yanked": False})
    line["latest"] = "1.1.0"
    repo.set_catalog(document)
    repo.write({"CHANGELOG.md": "# Changelog\n\n## 1.1.0\n\nNew.\n\n## 1.0.0\n\nOld.\n"}, PLUGIN)
    repo.commit()
    assert repo.pr("kimnt93") == 1
    assert "a line was added" in capsys.readouterr().out


def test_a_pull_request_may_yank_its_own_version(repo: Repo) -> None:
    repo.write({"1.1.0/vth-plugin.json": plugin_manifest("demo", "1.1.0")}, PLUGIN)
    repo.write({"CHANGELOG.md": "# Changelog\n\n## 1.1.0\n\nNew.\n\n## 1.0.0\n\nOld.\n"}, PLUGIN)
    repo.commit()
    assert repo.build() == 0
    repo.commit("catalog")
    repo.git("checkout", "-q", "main")
    repo.git("merge", "-q", "--ff-only", "pr")
    repo.git("checkout", "-q", "-b", "yank")
    document = repo.catalog()
    line = next(x for x in document["plugins"] if x["id"] == "kimnt93/demo")
    line["versions"][1]["yanked"] = True
    line["latest"] = "1.0.0"
    repo.set_catalog(document)
    repo.commit("yank")
    assert repo.pr("kimnt93") == 0
    assert repo.pr("mallory") == 1


def test_a_line_whose_every_version_is_yanked_keeps_its_latest_fields(repo: Repo) -> None:
    """With no version that is not yanked, the generator keeps the line's latest and reads the
    permissions and hosts of that latest's manifest, so a pull request that yanks the only
    version passes the generator's check."""
    document = repo.catalog()
    line = next(x for x in document["plugins"] if x["id"] == "kimnt93/demo")
    line["versions"][0]["yanked"] = True
    repo.set_catalog(document)
    repo.commit("yank")
    assert repo.pr("kimnt93") == 0
    assert repo.build("--check") == 0
    assert repo.build() == 0
    line = next(x for x in repo.catalog()["plugins"] if x["id"] == "kimnt93/demo")
    assert line["latest"] == "1.0.0" and line["versions"][0]["yanked"] is True
    assert line["permissions"] == ["market.read"]


def test_a_released_version_folder_never_changes(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.write({"1.0.0/index.html": "<!doctype html><p>changed</p>\n"}, PLUGIN)
    repo.commit()
    assert repo.pr("kimnt93") == 1
    assert "is released and never changes" in capsys.readouterr().out


def test_the_entry_folders_beside_the_versions_may_change(repo: Repo) -> None:
    """Only a ``<major.minor.patch>`` folder is released: the entry's ``assets/`` and ``tests/``
    change with a new version."""
    repo.git("checkout", "-q", "main")
    repo.write({"tests/main.test.js": "// the tests of every version\n"}, PLUGIN)
    repo.commit("tests")
    repo.git("checkout", "-q", "-B", "pr")
    repo.write({"assets/shot-1.png": png() + b"\0"}, PLUGIN)
    repo.write({"tests/main.test.js": "// the tests of every version, changed\n"}, PLUGIN)
    repo.commit()
    assert repo.pr("kimnt93") == 0


def test_a_line_whose_folder_is_gone_fails(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.remove(PACKAGE)
    repo.commit()
    assert repo.validate() == 1
    assert "has no pyproject.toml" in capsys.readouterr().out


def test_a_commit_not_on_main_fails(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.write({"pyproject.toml": pyproject("kimnt93.feed", "0.2.0")}, PACKAGE)
    side = repo.commit("side")
    document = repo.catalog()
    line = next(x for x in document["plugins"] if x["id"] == "kimnt93.feed")
    line["versions"].append({"version": "0.2.0", "commit": side, "yanked": False})
    line["latest"] = "0.2.0"
    repo.set_catalog(document)
    assert repo.validate() == 1
    assert "is not reachable from main" in capsys.readouterr().out


BUILT_IN = "profiles/equitysi/binance-spot"


def test_a_built_in_profile_has_one_built_in_version_and_no_folder(repo: Repo) -> None:
    profile = entry_files("profile", "Binance spot", ("1.0.0",))
    repo.write(profile, BUILT_IN)
    repo.commit("built-in profile")
    assert repo.build() == 0
    line = {x["id"]: x for x in repo.catalog()["plugins"]}["equitysi/binance-spot"]
    assert line["kind"] == "profile" and line["tier"] == "official"
    assert line["versions"] == [{"version": "1.0.0", "built_in": "binance_spot", "yanked": False}]
    assert line["latest"] == "1.0.0"
    repo.commit("catalog")
    assert repo.validate() == 0
    assert repo.build("--check") == 0


def test_a_built_in_profile_never_holds_a_profile_yaml(repo: Repo) -> None:
    repo.write(entry_files("profile", "Binance spot", ("1.0.0",)), BUILT_IN)
    repo.commit("built-in profile")
    assert repo.build() == 0
    repo.commit("catalog")
    repo.write({"profile.yaml": "market_id: binance_spot\n"}, BUILT_IN)
    assert repo.validate() == 1


def test_a_profile_entry_with_no_version_that_is_not_a_core_profile_has_no_line(
    repo: Repo,
) -> None:
    repo.write(entry_files("profile", "Not a profile", ("1.0.0",)), "profiles/equitysi/nowhere")
    repo.write(entry_files("profile", "Not official", ("1.0.0",)), "profiles/kimnt93/binance-spot")
    repo.commit("two profiles without versions")
    assert repo.build() == 0
    ids = {x["id"] for x in repo.catalog()["plugins"]}
    assert "equitysi/nowhere" not in ids and "kimnt93/binance-spot" not in ids


def test_a_built_in_line_must_name_the_entry_s_core_profile(repo: Repo) -> None:
    repo.write(entry_files("profile", "Binance spot", ("1.0.0",)), BUILT_IN)
    repo.commit("built-in profile")
    assert repo.build() == 0
    document = repo.catalog()
    for line in document["plugins"]:
        if line["id"] == "equitysi/binance-spot":
            line["versions"][0]["built_in"] = "binance_perp"
    repo.set_catalog(document)
    assert repo.validate() == 1


def test_a_plugin_line_lists_its_wss_origins(repo: Repo) -> None:
    manifest = json.loads(plugin_manifest("demo", "1.1.0"))
    manifest["connect"] = ["wss://stream.demo.example", "https://api.demo.example"]
    repo.write({"1.1.0/vth-plugin.json": json.dumps(manifest)}, PLUGIN)
    repo.write({"1.1.0/index.html": "<!doctype html><p>demo</p>\n"}, PLUGIN)
    changelog = "# Changelog\n\n## 1.1.0\n\nA version.\n\n## 1.0.0\n\nA version.\n"
    repo.write({"CHANGELOG.md": changelog}, PLUGIN)
    repo.commit("1.1.0")
    assert repo.build() == 0
    line = {x["id"]: x for x in repo.catalog()["plugins"]}["kimnt93/demo"]
    assert line["latest"] == "1.1.0"
    assert line["hosts"] == ["https://api.demo.example", "wss://stream.demo.example"]


# ------------------------------------------------------------------------------- runtime

WORKER = "plugins/kimnt93/glance"


def worker_manifest(name: str, version: str) -> str:
    manifest = json.loads(plugin_manifest(name, version))
    manifest.update(entry="main.js", runtime="worker", host_api=4, permissions=["system.read"])
    return json.dumps(manifest)


def _add_worker(repo: Repo) -> None:
    repo.write(entry_files("js", "Glance", ("1.0.0",)), WORKER)
    repo.write({"1.0.0/vth-plugin.json": worker_manifest("glance", "1.0.0")}, WORKER)
    repo.write({"1.0.0/main.js": 'vth.view.render({ t: "Text", props: { text: "up" } });\n'},
               WORKER)  # fmt: skip
    repo.commit("worker")


def test_every_js_line_states_its_runtime_and_no_other_line_has_one(repo: Repo) -> None:
    _add_worker(repo)
    assert repo.build() == 0
    lines = {x["id"]: x for x in repo.catalog()["plugins"]}
    assert lines["kimnt93/demo"]["runtime"] == "iframe"
    assert lines["kimnt93/glance"]["runtime"] == "worker"
    assert "runtime" not in lines["kimnt93.feed"] and "runtime" not in lines["equitysi.tape"]
    assert repo.build("--check") == 0


def test_the_runtime_is_the_latest_manifest_s(repo: Repo) -> None:
    repo.write({"1.1.0/vth-plugin.json": worker_manifest("demo", "1.1.0")}, PLUGIN)
    repo.write({"1.1.0/main.js": 'vth.view.render({ t: "Text", props: { text: "up" } });\n'},
               PLUGIN)  # fmt: skip
    repo.write({"CHANGELOG.md": "# Changelog\n\n## 1.1.0\n\nWorker.\n\n## 1.0.0\n\nA version.\n"},
               PLUGIN)  # fmt: skip
    repo.commit("1.1.0 is a worker")
    assert repo.build() == 0
    line = {x["id"]: x for x in repo.catalog()["plugins"]}["kimnt93/demo"]
    assert (line["latest"], line["runtime"]) == ("1.1.0", "worker")


def test_the_check_reads_a_line_without_runtime_as_an_iframe(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    _add_worker(repo)
    assert repo.build() == 0
    document = repo.catalog()
    for line in document["plugins"]:
        line.pop("runtime", None)
    repo.set_catalog(document)
    assert repo.build("--check") == 1
    out = capsys.readouterr().out
    assert "kimnt93/glance: runtime differ" in out
    assert "kimnt93/demo" not in out
