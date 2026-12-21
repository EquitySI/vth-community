"""The generator and the validator of the catalog (``scripts/build_catalog.py``,
``scripts/validate_catalog.py``) on small git repositories built in a temporary folder.

Each test of the first part starts from a clean ``main`` in the version 2 layout (a page and a
dataset package of ``kimnt93``, a dataset package of ``equitysi``, and the catalog the generator
wrote) and breaks one rule. The second part starts from ``main`` in the version 1 layout with its
version 1 catalog, moves the entries on a branch and checks the compatibility check and the
conversion after the merge.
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


def readme(
    kind: str,
    title: str,
    versions: tuple[str, ...],
    *,
    alt: str = "A screen of the entry",
    body: str = "",
    cover: str = "assets/cover.png",
) -> str:
    """A ``README.md`` listing with a cover and two screenshots."""
    notes = "".join(f'  "{v}": "A version."\n' for v in versions)
    return (
        "---\n"
        f"kind: {kind}\n"
        f'title: "{title}"\n'
        f'summary: "{title}: an entry of the tests."\n'
        "tags: [vth-community, demo]\n"
        "license: MIT\n"
        "support_url: https://github.com/EquitySI/vth-community/issues\n"
        f'cover: {{file: {cover}, alt: "The cover of the entry"}}\n'
        "screenshots:\n"
        f'  - {{file: assets/shot-1.png, alt: "{alt}"}}\n'
        f'  - {{file: assets/shot-2.png, alt: "{alt}"}}\n'
        f"changelog:\n{notes}"
        "---\n\n"
        f"{body or title + ', described.'}\n"
    )


def entry_files(kind: str, title: str, versions: tuple[str, ...]) -> dict[str, bytes | str]:
    return {
        "README.md": readme(kind, title, versions),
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

    def lines(self) -> dict[str, dict]:
        return {line["id"]: line for line in self.catalog()["entries"]}

    def build(self, *args: str) -> int:
        return build_catalog.main(["--repo", str(self.path), *args])

    def validate(self, *args: str) -> int:
        return validate_catalog.main(["--repo", str(self.path), "--main", "main", *args])

    def pr(self, author: str, *args: str) -> int:
        return self.validate("--base", "main", "--author", author, *args)

    def merge(self, branch: str = "pr") -> str:
        """Merge ``branch`` into ``main`` with a merge commit, as a pull request is merged."""
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", f"Merge {branch}", branch)
        return self.git("rev-parse", "HEAD")


PAGE = "page/kimnt93/demo"
PACKAGE = "dataset/kimnt93/feed"
OFFICIAL = "dataset/equitysi/tape"


def new_repo(tmp_path: Path) -> Repo:
    made = Repo(tmp_path / "repo")
    made.path.mkdir()
    made.git("init", "-q", "-b", "main")
    made.write({".github/MAINTAINERS": "# maintainers\nboss\n"})
    return made


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    """A clean ``main``: the entries, then the catalog the generator wrote, then a branch."""
    made = new_repo(tmp_path)
    made.write(entry_files("page", "Demo chart", ("1.0.0",)), PAGE)
    made.write({"1.0.0/vth-plugin.json": plugin_manifest("demo", "1.0.0")}, PAGE)
    made.write({"1.0.0/index.html": "<!doctype html><p>demo</p>\n"}, PAGE)
    made.write(entry_files("dataset", "Demo feed", ("0.1.0",)), PACKAGE)
    made.write({"0.1.0/pyproject.toml": pyproject("kimnt93.feed", "0.1.0")}, PACKAGE)
    made.write(entry_files("dataset", "Tape", ("0.1.0",)), OFFICIAL)
    made.write({"0.1.0/pyproject.toml": pyproject("equitysi.tape", "0.1.0")}, OFFICIAL)
    made.commit("entries")
    made.set_catalog({"schema": "vth.plugin.catalog.v2", "entries": []})
    assert made.build() == 0
    made.commit("catalog")
    made.git("checkout", "-q", "-b", "pr")
    return made


def new_version(repo: Repo, folder: str, number: str, kind: str, title: str) -> None:
    """A new version folder of the entry ``folder`` and its change log note."""
    versions = tuple(sorted({number, *_versions(repo, folder)}))
    repo.write({"README.md": readme(kind, title, versions)}, folder)
    if kind == "page":
        repo.write({f"{number}/vth-plugin.json": plugin_manifest("demo", number)}, folder)
        repo.write({f"{number}/index.html": "<!doctype html><p>demo</p>\n"}, folder)
    else:
        name = f"{folder.split('/')[1]}.{folder.split('/')[2]}"
        repo.write({f"{number}/pyproject.toml": pyproject(name, number)}, folder)


def _versions(repo: Repo, folder: str) -> list[str]:
    return [p.name for p in (repo.path / folder).iterdir() if p.name[0].isdigit()]


def test_a_clean_repository_is_valid(repo: Repo) -> None:
    assert repo.validate() == 0
    assert repo.build("--check") == 0
    assert repo.pr("kimnt93") == 0


def test_the_generator_writes_every_derived_field(repo: Repo) -> None:
    document = repo.catalog()
    assert document["schema"] == "vth.plugin.catalog.v2" and document["revision"] == 1
    lines = repo.lines()
    assert set(lines) == {"kimnt93/demo", "kimnt93.feed", "equitysi.tape"}
    page, package = lines["kimnt93/demo"], lines["kimnt93.feed"]
    assert (page["kind"], page["owner"], page["name"]) == ("page", "kimnt93", "demo")
    assert page["tier"] == "community" and lines["equitysi.tape"]["tier"] == "official"
    assert page["versions"] == [{"version": "1.0.0", "folder": f"{PAGE}/1.0.0", "yanked": False}]
    assert page["cover"]["path"] == f"{PAGE}/assets/cover.png"
    assert page["permissions"] == ["market.read"] and page["runtime"] == "iframe"
    assert (package["kind"], package["package"]) == ("dataset", "kimnt93.feed")
    assert package["hosts"] == ["https://api.demo.com"]
    first = repo.git("rev-list", "--max-parents=0", "HEAD")
    assert package["versions"] == [
        {"version": "0.1.0", "folder": f"{PACKAGE}/0.1.0", "commit": first, "yanked": False}
    ]


def test_a_released_version_without_a_line_fails_the_check(repo: Repo) -> None:
    new_version(repo, PAGE, "1.1.0", "page", "Demo chart")
    new_version(repo, PACKAGE, "0.2.0", "dataset", "Demo feed")
    release = repo.commit("release")
    assert repo.build("--check") == 1
    assert repo.build("--check", "--ref", "main") == 0
    assert repo.build() == 0
    lines = repo.lines()
    assert lines["kimnt93/demo"]["latest"] == "1.1.0"
    assert lines["kimnt93.feed"]["versions"][-1] == {
        "version": "0.2.0",
        "folder": f"{PACKAGE}/0.2.0",
        "commit": release,
        "yanked": False,
    }
    assert repo.catalog()["revision"] == 2
    assert repo.build("--check") == 0


def test_an_unchanged_tree_writes_nothing(repo: Repo) -> None:
    before = (repo.path / "index.json").read_text()
    assert repo.build() == 0
    assert (repo.path / "index.json").read_text() == before


def test_an_entry_without_a_readme_is_listed_bare_and_refused_by_the_gate(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("README.md", "assets"):
        repo.remove(f"{PACKAGE}/{name}")
    repo.commit("no listing")
    assert repo.build() == 0
    line = repo.lines()["kimnt93.feed"]
    assert "summary" not in line and "cover" not in line
    assert repo.build("--check") == 0
    assert repo.validate() == 1
    assert "README.md is missing" in capsys.readouterr().out


def _drop_cover(r: Repo) -> None:
    r.remove(f"{PAGE}/assets/cover.png")


def _wrong_size(r: Repo) -> None:
    r.write({"assets/cover.png": png(1281, 720)}, PAGE)


def _short_alt(r: Repo) -> None:
    r.write({"README.md": readme("page", "Demo chart", ("1.0.0",), alt="short")}, PAGE)


def _png_named_webp(r: Repo) -> None:
    r.remove(f"{PAGE}/assets/cover.png")
    r.write({"assets/cover.webp": png()}, PAGE)
    text = readme("page", "Demo chart", ("1.0.0",), cover="assets/cover.webp")
    r.write({"README.md": text}, PAGE)


def _html(r: Repo) -> None:
    text = readme("page", "Demo chart", ("1.0.0",), body="A <b>bold</b> chart.")
    r.write({"README.md": text}, PAGE)


def _no_changelog_note(r: Repo) -> None:
    r.write({"README.md": readme("page", "Demo chart", ("0.9.0",))}, PAGE)


def _reserved_owner(r: Repo) -> None:
    shutil.copytree(r.path / PAGE, r.path / "page/admin/demo")


def _placeholder(r: Repo) -> None:
    text = readme("page", "Demo chart", ("1.0.0",), body="vth-template-placeholder: describe it.")
    r.write({"README.md": text}, PAGE)


def _wrong_package_name(r: Repo) -> None:
    r.write({"0.1.0/pyproject.toml": pyproject("kimnt93.other", "0.1.0")}, PACKAGE)


def _wrong_package_version(r: Repo) -> None:
    r.write({"0.1.0/pyproject.toml": pyproject("kimnt93.feed", "0.1.1")}, PACKAGE)


def _empty_version_folder(r: Repo) -> None:
    r.write({"2.0.0/notes.txt": "nothing to install\n"}, PAGE)


def _stray_file(r: Repo) -> None:
    r.write({"page/kimnt93/notes.txt": "a file outside any entry\n"})


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (_drop_cover, "assets/cover.png is named by the listing but is missing"),
        (_wrong_size, "1280x720"),
        (_short_alt, "alt"),
        (_png_named_webp, "the content is png, not webp"),
        (_html, "no HTML tag"),
        (_no_changelog_note, "changelog has no note for 1.0.0"),
        (_reserved_owner, "owner 'admin' is reserved"),
        (_placeholder, "placeholder"),
        (_wrong_package_name, "[project].name must be the id kimnt93.feed"),
        (_wrong_package_version, "[project].version is '0.1.1'; the folder is 0.1.0"),
        (_empty_version_folder, f"{PAGE}/2.0.0: holds no vth-plugin.json"),
        (_stray_file, "outside any entry folder"),
    ],
)
def test_an_entry_that_breaks_the_template_fails(
    repo: Repo, change: Callable[[Repo], None], says: str, capsys: pytest.CaptureFixture[str]
) -> None:
    change(repo)
    assert repo.validate() == 1
    assert says in capsys.readouterr().out


def test_a_new_version_by_its_owner_passes(repo: Repo) -> None:
    new_version(repo, PAGE, "1.1.0", "page", "Demo chart")
    repo.commit()
    assert repo.pr("KimNT93") == 0


def test_a_pull_request_author_who_is_not_the_owner_fails(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    new_version(repo, PAGE, "1.1.0", "page", "Demo chart")
    repo.commit()
    assert repo.pr("mallory") == 1
    assert "belongs to the owner kimnt93" in capsys.readouterr().out


def test_a_path_of_a_foreign_owner_fails(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    shutil.copytree(repo.path / PAGE, repo.path / "page/someone/demo")
    repo.commit()
    assert repo.pr("kimnt93") == 1
    assert "belongs to the owner someone" in capsys.readouterr().out


def test_official_paths_need_a_maintainer(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.write({"README.md": readme("dataset", "Tape again", ("0.1.0",))}, OFFICIAL)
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
    line = next(x for x in document["entries"] if x["id"] == "kimnt93.feed")
    line["versions"][0]["commit"] = "0" * 40
    repo.set_catalog(document)
    repo.commit()
    assert repo.pr("kimnt93") == 1
    assert f"{PACKAGE} 0.1.0: commit was edited" in capsys.readouterr().out


@pytest.mark.parametrize("field", ["title", "summary", "revision"])
def test_a_pull_request_edits_no_generated_field(repo: Repo, field: str) -> None:
    document = repo.catalog()
    if field == "revision":
        document["revision"] = 7
    else:
        document["entries"][0][field] = "Another text"
    repo.set_catalog(document)
    repo.commit()
    assert repo.pr("kimnt93") == 1


def test_a_pull_request_adds_no_line(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    new_version(repo, PAGE, "1.1.0", "page", "Demo chart")
    document = repo.catalog()
    line = next(x for x in document["entries"] if x["id"] == "kimnt93/demo")
    line["versions"].append({"version": "1.1.0", "folder": f"{PAGE}/1.1.0", "yanked": False})
    line["latest"] = "1.1.0"
    repo.set_catalog(document)
    repo.commit()
    assert repo.pr("kimnt93") == 1
    assert "a line was added" in capsys.readouterr().out


def test_a_pull_request_may_yank_its_own_version(repo: Repo) -> None:
    new_version(repo, PAGE, "1.1.0", "page", "Demo chart")
    repo.commit()
    assert repo.build() == 0
    repo.commit("catalog")
    repo.git("checkout", "-q", "main")
    repo.git("merge", "-q", "--ff-only", "pr")
    repo.git("checkout", "-q", "-b", "yank")
    document = repo.catalog()
    line = next(x for x in document["entries"] if x["id"] == "kimnt93/demo")
    line["versions"][1]["yanked"] = True
    line["latest"] = "1.0.0"
    repo.set_catalog(document)
    repo.commit("yank")
    assert repo.pr("kimnt93") == 0
    assert repo.pr("mallory") == 1


def test_a_line_whose_every_version_is_yanked_keeps_its_latest_fields(repo: Repo) -> None:
    """With every version yanked, ``latest`` is the highest version and the line keeps the
    permissions of its manifest, so a pull request that yanks the only version passes the
    generator's check."""
    document = repo.catalog()
    line = next(x for x in document["entries"] if x["id"] == "kimnt93/demo")
    line["versions"][0]["yanked"] = True
    repo.set_catalog(document)
    repo.commit("yank")
    assert repo.pr("kimnt93") == 0
    assert repo.build("--check") == 0
    assert repo.build() == 0
    line = repo.lines()["kimnt93/demo"]
    assert line["latest"] == "1.0.0" and line["versions"][0]["yanked"] is True
    assert line["permissions"] == ["market.read"]


@pytest.mark.parametrize(
    ("folder", "path"),
    [(PAGE, "1.0.0/index.html"), (PACKAGE, "0.1.0/pyproject.toml")],
)
def test_a_released_version_folder_never_changes(
    repo: Repo, folder: str, path: str, capsys: pytest.CaptureFixture[str]
) -> None:
    target = repo.path / folder / path
    target.write_text(target.read_text() + "\n# changed\n")
    repo.commit()
    assert repo.pr("kimnt93") == 1
    assert "is released and never changes" in capsys.readouterr().out


def test_the_entry_files_beside_the_versions_may_change(repo: Repo) -> None:
    """Only a ``<major.minor.patch>`` folder is released: the entry's ``README.md``,
    ``assets/`` and ``tests/`` change with a new version."""
    repo.git("checkout", "-q", "main")
    repo.write({"tests/main.test.js": "// the tests of every version\n"}, PAGE)
    repo.commit("tests")
    repo.git("checkout", "-q", "-B", "pr")
    repo.write({"assets/shot-1.png": png() + b"\0"}, PAGE)
    repo.write({"tests/main.test.js": "// the tests of every version, changed\n"}, PAGE)
    repo.write({"README.md": readme("page", "Demo chart", ("1.0.0",), body="Described again.")},
               PAGE)  # fmt: skip
    repo.commit()
    assert repo.pr("kimnt93") == 0


def test_a_line_whose_folder_is_gone_fails(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.remove(PACKAGE)
    repo.commit()
    assert repo.validate() == 1
    assert "has no pyproject.toml" in capsys.readouterr().out


def test_a_commit_not_on_main_fails(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    new_version(repo, PACKAGE, "0.2.0", "dataset", "Demo feed")
    side = repo.commit("side")
    document = repo.catalog()
    line = next(x for x in document["entries"] if x["id"] == "kimnt93.feed")
    line["versions"].append(
        {"version": "0.2.0", "folder": f"{PACKAGE}/0.2.0", "commit": side, "yanked": False}
    )
    line["latest"] = "0.2.0"
    repo.set_catalog(document)
    assert repo.validate() == 1
    assert "is not reachable from main" in capsys.readouterr().out


def test_pip_reads_no_two_packages_as_one(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.write(entry_files("dataset", "Feed again", ("0.1.0",)), "dataset/kimnt93/feed_")
    repo.write(
        {"0.1.0/pyproject.toml": pyproject("kimnt93.feed_", "0.1.0")}, "dataset/kimnt93/feed_"
    )
    assert repo.validate() == 1
    assert "feed_" in capsys.readouterr().out


BUILT_IN = "profile/equitysi/binance-spot"


def _readme_only(kind: str, title: str) -> dict[str, bytes | str]:
    files = entry_files(kind, title, ("1.0.0",))
    return files


def test_a_built_in_profile_has_one_built_in_version_and_no_folder(repo: Repo) -> None:
    repo.write(_readme_only("profile", "Binance spot"), BUILT_IN)
    repo.commit("built-in profile")
    assert repo.build() == 0
    line = repo.lines()["equitysi/binance-spot"]
    assert line["kind"] == "profile" and line["tier"] == "official"
    assert line["versions"] == [{"version": "1.0.0", "built_in": "binance_spot", "yanked": False}]
    assert line["latest"] == "1.0.0"
    repo.commit("catalog")
    assert repo.validate() == 0
    assert repo.build("--check") == 0


def test_a_built_in_profile_never_holds_a_profile_yaml(repo: Repo) -> None:
    repo.write(_readme_only("profile", "Binance spot"), BUILT_IN)
    repo.commit("built-in profile")
    assert repo.build() == 0
    repo.commit("catalog")
    repo.write({"profile.yaml": "market_id: binance_spot\n"}, BUILT_IN)
    assert repo.validate() == 1


def test_a_profile_entry_with_no_version_that_is_not_a_core_profile_has_no_line(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.write(_readme_only("profile", "Not a profile"), "profile/equitysi/nowhere")
    repo.write(_readme_only("profile", "Not official"), "profile/kimnt93/binance-spot")
    repo.commit("two profiles without versions")
    assert repo.build() == 0
    assert not {"equitysi/nowhere", "kimnt93/binance-spot"} & set(repo.lines())
    assert repo.validate() == 1
    assert "profile/equitysi/nowhere: no version folder" in capsys.readouterr().out


def test_a_built_in_line_must_name_the_entry_s_core_profile(repo: Repo) -> None:
    repo.write(_readme_only("profile", "Binance spot"), BUILT_IN)
    repo.commit("built-in profile")
    assert repo.build() == 0
    document = repo.catalog()
    for line in document["entries"]:
        if line["id"] == "equitysi/binance-spot":
            line["versions"][0]["built_in"] = "binance_perp"
    repo.set_catalog(document)
    assert repo.validate() == 1


def test_a_page_line_lists_its_wss_origins(repo: Repo) -> None:
    new_version(repo, PAGE, "1.1.0", "page", "Demo chart")
    manifest = json.loads(plugin_manifest("demo", "1.1.0"))
    manifest["connect"] = ["wss://stream.demo.example", "https://api.demo.example"]
    repo.write({"1.1.0/vth-plugin.json": json.dumps(manifest)}, PAGE)
    repo.commit("1.1.0")
    assert repo.build() == 0
    line = repo.lines()["kimnt93/demo"]
    assert line["latest"] == "1.1.0"
    assert line["hosts"] == ["https://api.demo.example", "wss://stream.demo.example"]


# ------------------------------------------------------------------------------- runtime

WORKER = "page/kimnt93/glance"


def worker_manifest(name: str, version: str) -> str:
    manifest = json.loads(plugin_manifest(name, version))
    manifest.update(entry="main.js", runtime="worker", host_api=4, permissions=["system.read"])
    return json.dumps(manifest)


def _add_worker(repo: Repo) -> None:
    repo.write(entry_files("page", "Glance", ("1.0.0",)), WORKER)
    repo.write({"1.0.0/vth-plugin.json": worker_manifest("glance", "1.0.0")}, WORKER)
    repo.write({"1.0.0/main.js": 'vth.view.render({ t: "Text", props: { text: "up" } });\n'},
               WORKER)  # fmt: skip
    repo.commit("worker")


def test_every_page_line_states_its_runtime_and_no_other_line_has_one(repo: Repo) -> None:
    _add_worker(repo)
    assert repo.build() == 0
    lines = repo.lines()
    assert lines["kimnt93/demo"]["runtime"] == "iframe"
    assert lines["kimnt93/glance"]["runtime"] == "worker"
    assert "runtime" not in lines["kimnt93.feed"] and "runtime" not in lines["equitysi.tape"]
    assert repo.build("--check") == 0


def test_the_runtime_is_the_latest_manifest_s(repo: Repo) -> None:
    repo.write({"README.md": readme("page", "Demo chart", ("1.0.0", "1.1.0"))}, PAGE)
    repo.write({"1.1.0/vth-plugin.json": worker_manifest("demo", "1.1.0")}, PAGE)
    repo.write({"1.1.0/main.js": 'vth.view.render({ t: "Text", props: { text: "up" } });\n'},
               PAGE)  # fmt: skip
    repo.commit("1.1.0 is a worker")
    assert repo.build() == 0
    line = repo.lines()["kimnt93/demo"]
    assert (line["latest"], line["runtime"]) == ("1.1.0", "worker")


def test_the_check_reads_a_changed_runtime_as_a_difference(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    _add_worker(repo)
    assert repo.build() == 0
    document = repo.catalog()
    for line in document["entries"]:
        line.pop("runtime", None)
    repo.set_catalog(document)
    assert repo.build("--check") == 1
    out = capsys.readouterr().out
    assert "page/kimnt93/glance: runtime differ" in out


# --------------------------------------------------------- the version 1 catalog and its move

V1_PAGE = "plugins/kimnt93/demo"
V1_PACKAGE = "data/kimnt93.feed"


def v1_entry_files(kind: str, title: str, versions: tuple[str, ...]) -> dict[str, bytes | str]:
    """The version 1 listing: ``entry.json``, ``DESCRIPTION.txt``, ``CHANGELOG.md``, images."""
    document = {
        "schema": "vth.entry.v1",
        "kind": kind,
        "title": title,
        "summary": f"{title}: an entry of the tests.",
        "tags": ["vth-community", "demo"],
        "license": "MIT",
        "support_url": "https://github.com/EquitySI/vth-community/issues",
        "cover": {"file": "assets/cover.png", "alt": "The cover of the entry"},
        "screenshots": [
            {"file": f"assets/shot-{n}.png", "alt": "A screen of the entry"} for n in (1, 2)
        ],
    }
    changelog = "# Changelog\n\n" + "".join(f"## {v}\n\nA version.\n\n" for v in versions)
    return {
        "entry.json": json.dumps(document, indent=2) + "\n",
        "DESCRIPTION.txt": f"{title}, described.\n",
        "CHANGELOG.md": changelog,
        "assets/cover.png": png(),
        "assets/shot-1.png": png(),
        "assets/shot-2.png": png(),
    }


def v1_catalog(commit: str, *, yanked: bool = False) -> dict:
    return {
        "schema": "vth.plugin.catalog.v1",
        "revision": 3,
        "generated_at": "2026-01-01T00:00:00Z",
        "plugins": [
            {
                "id": "kimnt93/demo",
                "owner": "kimnt93",
                "name": "demo",
                "title": "Demo chart",
                "kind": "js",
                "runtime": "iframe",
                "tier": "community",
                "latest": "1.0.0",
                "versions": [{"version": "1.0.0", "folder": f"{V1_PAGE}/1.0.0", "yanked": yanked}],
            },
            {
                "id": "kimnt93.feed",
                "owner": "kimnt93",
                "slug": "feed",
                "name": "kimnt93.feed",
                "title": "Demo feed",
                "kind": "source",
                "tier": "community",
                "folder": V1_PACKAGE,
                "latest": "0.1.0",
                "versions": [{"version": "0.1.0", "commit": commit, "yanked": False}],
            },
        ],
    }


@pytest.fixture
def v1(tmp_path: Path) -> Repo:
    """``main`` in the version 1 layout with its catalog, and the branch ``pr`` that moves both
    entries to the version 2 layout (the catalog is left as it is)."""
    made = new_repo(tmp_path)
    made.write(v1_entry_files("js", "Demo chart", ("1.0.0",)), V1_PAGE)
    made.write({"1.0.0/vth-plugin.json": plugin_manifest("demo", "1.0.0")}, V1_PAGE)
    made.write({"1.0.0/index.html": "<!doctype html><p>demo</p>\n"}, V1_PAGE)
    made.write(v1_entry_files("source", "Demo feed", ("0.1.0",)), V1_PACKAGE)
    made.write({"pyproject.toml": pyproject("kimnt93.feed", "0.1.0")}, V1_PACKAGE)
    released = made.commit("entries")
    made.set_catalog(v1_catalog(released))
    made.commit("catalog")
    made.git("checkout", "-q", "-b", "pr")
    (made.path / "page/kimnt93").mkdir(parents=True)
    (made.path / PACKAGE).mkdir(parents=True)
    made.git("mv", V1_PAGE, PAGE)
    for name in ("entry.json", "DESCRIPTION.txt", "CHANGELOG.md"):
        made.git("rm", "-q", "-f", f"{PAGE}/{name}")
    made.write({"README.md": readme("page", "Demo chart", ("1.0.0",))}, PAGE)
    made.git("mv", f"{V1_PACKAGE}/assets", f"{V1_PACKAGE}.assets")
    made.git("mv", V1_PACKAGE, f"{PACKAGE}/0.1.0")
    made.git("mv", f"{V1_PACKAGE}.assets", f"{PACKAGE}/assets")
    for name in ("entry.json", "DESCRIPTION.txt", "CHANGELOG.md"):
        made.git("rm", "-q", "-f", f"{PACKAGE}/0.1.0/{name}")
    made.write({"README.md": readme("dataset", "Demo feed", ("0.1.0",))}, PACKAGE)
    made.commit("move to the version 2 layout")
    return made


def test_a_moved_tree_passes_the_version_1_compatibility_check(v1: Repo) -> None:
    assert v1.validate() == 0
    assert v1.validate("--v1", "main") == 0
    assert v1.build("--check", "--ref", "main") == 0
    assert v1.build("--check") == 0
    assert v1.pr("kimnt93") == 0


def test_a_moved_copy_version_that_changed_fails(
    v1: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    v1.write({"1.0.0/index.html": "<!doctype html><p>changed</p>\n"}, PAGE)
    v1.commit()
    assert v1.validate() == 1
    assert (
        f"{PAGE}/1.0.0 does not hold what {V1_PAGE}/1.0.0 held at main" in capsys.readouterr().out
    )
    assert v1.pr("kimnt93") == 1
    assert "is released and never changes" in capsys.readouterr().out


def test_a_version_1_line_without_an_entry_folder_fails(
    v1: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    v1.remove(PACKAGE)
    v1.commit()
    assert v1.validate() == 1
    assert "kimnt93.feed: the version 1 line has no entry folder dataset/kimnt93/feed" in (
        capsys.readouterr().out
    )


def test_a_moved_package_must_keep_its_name_and_version(
    v1: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    v1.git("mv", f"{PACKAGE}/0.1.0", f"{PACKAGE}/0.1.1")
    v1.write({"0.1.1/pyproject.toml": pyproject("kimnt93.feed", "0.1.1")}, PACKAGE)
    v1.write({"README.md": readme("dataset", "Demo feed", ("0.1.1",))}, PACKAGE)
    v1.commit()
    assert v1.validate() == 1
    assert f"{PACKAGE}/0.1.0/pyproject.toml is missing" in capsys.readouterr().out


def test_a_replaced_line_needs_its_replacement(
    v1: Repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(build_catalog.REPLACED, "kimnt93.feed", ("dataset/kimnt93/gone", "why"))
    assert v1.validate() == 1
    assert "dataset/kimnt93/gone, which replaces it, is missing" in capsys.readouterr().out


def test_the_merge_converts_the_catalog_to_version_2(v1: Repo) -> None:
    merged = v1.merge()
    assert v1.validate() == 0  # the version 1 folders are gone from main: the move is checked
    assert v1.build() == 0
    document = v1.catalog()
    assert document["schema"] == "vth.plugin.catalog.v2" and document["revision"] == 4
    lines = v1.lines()
    assert set(lines) == {"kimnt93/demo", "kimnt93.feed"}
    assert lines["kimnt93/demo"]["versions"] == [
        {"version": "1.0.0", "folder": f"{PAGE}/1.0.0", "yanked": False}
    ]
    assert lines["kimnt93.feed"]["versions"] == [
        {"version": "0.1.0", "folder": f"{PACKAGE}/0.1.0", "commit": merged, "yanked": False}
    ]
    assert lines["kimnt93.feed"]["package"] == "kimnt93.feed"
    v1.commit("catalog")
    assert v1.validate() == 0
    assert v1.build("--check") == 0


def test_the_conversion_keeps_the_yank_flags(v1: Repo) -> None:
    v1.git("checkout", "-q", "main")
    document = v1.catalog()
    document["plugins"][0]["versions"][0]["yanked"] = True
    v1.set_catalog(document)
    v1.commit("yank")
    v1.git("checkout", "-q", "pr")
    v1.git("merge", "-q", "main")
    v1.merge()
    assert v1.build() == 0
    line = v1.lines()["kimnt93/demo"]
    assert line["versions"][0]["yanked"] is True and line["latest"] == "1.0.0"


def test_a_released_version_with_no_version_1_line_fails_the_check(
    v1: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    v1.git("checkout", "-q", "main")
    v1.write({"1.1.0/vth-plugin.json": plugin_manifest("demo", "1.1.0")}, V1_PAGE)
    v1.commit("a version the catalog does not list")
    assert v1.build("--check", "--ref", "main") == 1
    assert "page/kimnt93/demo 1.1.0: the released version has no line" in capsys.readouterr().out
