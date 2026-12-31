"""The generator and the validator of the catalog (``scripts/build_catalog.py``,
``scripts/validate_catalog.py``) on small git repositories built in a temporary folder.

Each test starts from a clean ``main`` (a page and a dataset package of ``kimnt93``, a dataset
package of ``equitysi``, and the catalog the generator wrote) and breaks one rule. The last part
starts from a ``main`` whose versions are folders, which the catalog names, and moves the code to
``src/`` on a branch. The five profiles that leave the core are installed on a scratch home too.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import zlib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import yaml
from vector_trading._core import TradingCalendar
from vector_trading.services import data, ohlcv, plugin_profiles, profiles
from vector_trading.services.settings import Settings, load_settings

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import build_catalog  # noqa: E402
import entries  # noqa: E402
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


def page_files(name: str, version: str, title: str = "Demo chart") -> dict[str, bytes | str]:
    return {
        **entry_files("page", title, (version,)),
        "src/vth-plugin.json": plugin_manifest(name, version),
        "src/index.html": "<!doctype html><p>demo</p>\n",
    }


def package_files(title: str, name: str, version: str) -> dict[str, bytes | str]:
    return {
        **entry_files("dataset", title, (version,)),
        "pyproject.toml": pyproject(name, version),
        "src/code.txt": f"the code of {version}\n",
    }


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

    def merge(self, how: str = "--no-ff", branch: str = "pr") -> str:
        """Bring ``branch`` to ``main`` as GitHub merges a pull request: with a merge commit, as
        one commit (``--squash``) or with its commits put on top (``rebase``)."""
        if how == "rebase":
            self.git("checkout", "-q", branch)
            self.git("rebase", "-q", "--force-rebase", "main")
            self.git("checkout", "-q", "main")
            self.git("merge", "-q", "--ff-only", branch)
        else:
            self.git("checkout", "-q", "main")
            self.git("merge", "-q", how, *(("-m", f"Merge {branch}") if how == "--no-ff" else ()),
                     branch)  # fmt: skip
            if how == "--squash":
                self.git("commit", "-q", "-m", f"Merge {branch}")
        return self.git("rev-parse", "HEAD")

    def release_on_main(self) -> None:
        """The branch ``pr`` merged and the catalog written, as the workflow does; then a new
        branch ``pr``."""
        self.merge()
        assert self.build() == 0
        self.commit("catalog")
        self.git("checkout", "-q", "-B", "pr")


PAGE = "page/kimnt93/demo"
PACKAGE = "dataset/kimnt93/feed"
OFFICIAL = "dataset/equitysi/tape"
BUILT_IN = "profile/equitysi/binance-spot"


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
    made.write(page_files("demo", "1.0.0"), PAGE)
    made.write(package_files("Demo feed", "kimnt93.feed", "0.1.0"), PACKAGE)
    made.write(package_files("Tape", "equitysi.tape", "0.1.0"), OFFICIAL)
    made.commit("entries")
    assert made.build() == 0
    made.commit("catalog")
    made.git("checkout", "-q", "-b", "pr")
    return made


def state(repo: Repo, folder: str, version: str) -> None:
    """Write ``version`` in the entry's manifest and its note in the change log, nothing else."""
    kind = folder.split("/")[0]
    title = "Demo chart" if kind == "page" else "Demo feed"
    log = (repo.path / folder / "README.md").read_text()
    notes = tuple(sorted({version, *re.findall(r'(?m)^  "([0-9.]+)":', log)}))
    repo.write({"README.md": readme(kind, title, notes)}, folder)
    if kind == "page":
        repo.write({"src/vth-plugin.json": plugin_manifest("demo", version)}, folder)
    else:
        name = f"{folder.split('/')[1]}.{folder.split('/')[2]}"
        repo.write({"pyproject.toml": pyproject(name, version)}, folder)


def release(repo: Repo, folder: str, version: str) -> None:
    """A new version of the entry: its manifest, its note and a change of its code."""
    state(repo, folder, version)
    repo.write({"src/code.txt": f"the code of {version}\n"}, folder)


def test_a_clean_repository_is_valid(repo: Repo) -> None:
    assert repo.validate() == 0
    assert repo.build("--check") == 0
    assert repo.pr("kimnt93") == 0


def test_the_generator_writes_every_derived_field(repo: Repo) -> None:
    document = repo.catalog()
    assert document["schema"] == "vth.plugin.catalog.v4" and document["revision"] == 1
    lines = repo.lines()
    assert set(lines) == {"kimnt93/demo", "kimnt93.feed", "equitysi.tape"}
    page, package = lines["kimnt93/demo"], lines["kimnt93.feed"]
    first = repo.git("rev-list", "--max-parents=0", "HEAD")
    assert (page["kind"], page["owner"], page["name"]) == ("page", "kimnt93", "demo")
    assert page["tier"] == "community" and lines["equitysi.tape"]["tier"] == "official"
    assert page["versions"] == [{"version": "1.0.0", "commit": first, "yanked": False}]
    assert page["cover"]["path"] == f"{PAGE}/assets/cover.png"
    assert page["permissions"] == ["market.read"] and page["runtime"] == "iframe"
    assert "repository" not in page and "former_names" not in page
    assert (package["kind"], package["package"]) == ("dataset", "kimnt93.feed")
    assert package["hosts"] == ["https://api.demo.com"]
    assert package["versions"] == [{"version": "0.1.0", "commit": first, "yanked": False}]


def test_a_released_version_without_a_line_fails_the_check(repo: Repo) -> None:
    release(repo, PAGE, "1.1.0")
    release(repo, PACKAGE, "0.2.0")
    commit = repo.commit("release")
    assert repo.build("--check") == 1
    assert repo.build("--check", "--ref", "main") == 0
    assert repo.build() == 0
    lines = repo.lines()
    assert lines["kimnt93/demo"]["latest"] == "1.1.0"
    assert lines["kimnt93.feed"]["versions"][-1] == {
        "version": "0.2.0", "commit": commit, "yanked": False,
    }  # fmt: skip
    assert repo.catalog()["revision"] == 2
    assert repo.build("--check") == 0


@pytest.mark.parametrize("how", ["--no-ff", "--squash", "rebase"])
def test_the_commit_of_a_release_is_the_last_one_that_touched_the_entry(
    repo: Repo, how: str
) -> None:
    """The code first and its note second, then another entry: whatever the merge, the commit on
    ``main`` holds the code, the version and its note."""
    before = repo.git("rev-parse", "main")
    repo.write({"src/vth-plugin.json": plugin_manifest("demo", "1.1.0")}, PAGE)
    repo.commit("the code")
    state(repo, PAGE, "1.1.0")
    repo.commit("the note")
    repo.write({"tests/test_x.py": "# another entry\n"}, PACKAGE)
    repo.commit("another entry")
    head = repo.merge(how)
    assert repo.build() == 0
    commit = repo.lines()["kimnt93/demo"]["versions"][-1]["commit"]
    assert commit == (repo.git("rev-parse", "HEAD~1") if how == "rebase" else head)
    assert commit != before and '"1.1.0"' in repo.git("show", f"{commit}:{PAGE}/README.md")
    repo.commit("catalog")
    assert repo.build("--check") == 0 and repo.validate() == 0


def test_a_line_shows_the_readme_of_its_latest_release(repo: Repo) -> None:
    """A README changed after the release is shown with the next release; its version stays."""
    old = repo.lines()["kimnt93/demo"]
    repo.write({"README.md": readme("page", "New title", ("1.0.0",))}, PAGE)
    repo.commit("a better title")
    assert repo.build() == 0 and repo.lines()["kimnt93/demo"] == old
    release(repo, PAGE, "1.0.1")
    text = readme("page", "New title", ("1.0.0", "1.0.1"))
    repo.write({"README.md": text}, PAGE)
    repo.commit("release")
    assert repo.build() == 0
    line = repo.lines()["kimnt93/demo"]
    assert (line["title"], line["latest"]) == ("New title", "1.0.1")
    assert line["versions"][0] == old["versions"][0]


def test_the_repository_and_the_former_names_are_copied(repo: Repo) -> None:
    release(repo, PAGE, "1.1.0")
    text = readme("page", "Demo chart", ("1.0.0", "1.1.0")).replace(
        "license: MIT\n",
        "license: MIT\nrepository: https://github.com/kimnt93/demo\nformer_names: [old-demo]\n",
    )
    repo.write({"README.md": text}, PAGE)
    repo.commit("release")
    assert repo.validate() == 0
    assert repo.build() == 0
    line = repo.lines()["kimnt93/demo"]
    assert line["repository"] == "https://github.com/kimnt93/demo"
    assert line["former_names"] == ["old-demo"]


def test_tags_names_every_release_with_its_commit(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.write(entry_files("profile", "Binance spot", ("1.0.0",)), BUILT_IN)
    release(repo, PAGE, "1.1.0")
    commit = repo.commit("release")
    first = repo.git("rev-list", "--max-parents=0", "HEAD")
    assert repo.build() == 0
    capsys.readouterr()
    assert repo.build("--tags") == 0
    assert sorted(capsys.readouterr().out.splitlines()) == [
        f"{OFFICIAL}/v0.1.0 {first}",
        f"{PACKAGE}/v0.1.0 {first}",
        f"{PAGE}/v1.0.0 {first}",
        f"{PAGE}/v1.1.0 {commit}",
    ]


@pytest.mark.parametrize("schema", ["vth.plugin.catalog.v1", "vth.plugin.catalog.v2"])
def test_an_older_catalog_is_refused(
    repo: Repo, schema: str, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.set_catalog({**repo.catalog(), "schema": schema})
    assert repo.build() == 1 and repo.validate() == 1
    said = capsys.readouterr()
    assert f"{schema!r}, not vth.plugin.catalog.v3" in said.err
    assert "must be a vth.plugin.catalog.v3 or vth.plugin.catalog.v4 document" in said.out


def test_an_unchanged_tree_writes_nothing(repo: Repo) -> None:
    before = (repo.path / "index.json").read_text()
    assert repo.build() == 0
    assert (repo.path / "index.json").read_text() == before


def test_an_entry_without_a_readme_is_refused_by_the_gate(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("README.md", "assets"):
        repo.remove(f"{PACKAGE}/{name}")
    repo.write({"pyproject.toml": pyproject("kimnt93.feed", "0.2.0")}, PACKAGE)
    repo.commit("no listing")
    assert repo.validate() == 1
    assert "README.md is missing" in capsys.readouterr().out
    assert repo.build() == 0
    line = repo.lines()["kimnt93.feed"]
    assert "summary" not in line and "cover" not in line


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
    r.write({"pyproject.toml": pyproject("kimnt93.other", "0.2.0")}, PACKAGE)
    r.write({"README.md": readme("dataset", "Demo feed", ("0.2.0",))}, PACKAGE)


def _no_version(r: Repo) -> None:
    project = r.path / PACKAGE / "pyproject.toml"
    project.write_text(project.read_text().replace('version = "0.1.0"\n', ""))


def _version_folder(r: Repo) -> None:
    """A new entry whose code is in a folder named after its version."""
    r.write(entry_files("page", "Old form", ("1.0.0",)), "page/kimnt93/old-form")
    r.write({"1.0.0/vth-plugin.json": plugin_manifest("old-form", "1.0.0")},
            "page/kimnt93/old-form")  # fmt: skip


def _lower_version(r: Repo) -> None:
    release(r, PAGE, "0.9.0")


def _owner_prefix(r: Repo) -> None:
    r.write(page_files("kimnt93-chart", "1.0.0"), "page/kimnt93/kimnt93-chart")


def _name_of_two_kinds(r: Repo) -> None:
    r.write(package_files("Demo data", "kimnt93.demo", "0.1.0"), "dataset/kimnt93/demo")


def _former_name_of_another(r: Repo) -> None:
    release(r, PAGE, "1.1.0")
    text = readme("page", "Demo chart", ("1.1.0",))
    text = text.replace("license: MIT\n", "license: MIT\nformer_names: [feed]\n")
    r.write({"README.md": text}, PAGE)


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
        (_wrong_package_name, "in this tree names kimnt93.other 0.2.0, not kimnt93.feed 0.2.0"),
        (_no_version, f"{PACKAGE}/pyproject.toml is missing or states no version"),
        (_version_folder, "page/kimnt93/old-form/src/vth-plugin.json is missing"),
        (
            _lower_version,
            f"{PAGE}: version 0.9.0 is lower than the released 1.0.0. Raise it in "
            f"{PAGE}/src/vth-plugin.json.",
        ),
        (
            _owner_prefix,
            "page/kimnt93/kimnt93-chart: the name repeats the owner. Use chart: vth shows "
            "kimnt93/chart.",
        ),
        (
            _name_of_two_kinds,
            "page/kimnt93/demo: kimnt93/demo is a dataset already; one owner uses a name once.",
        ),
        (_former_name_of_another, "kimnt93 has the name or former name feed twice"),
        (_stray_file, "outside any entry folder"),
    ],
)
def test_an_entry_that_breaks_the_template_fails(
    repo: Repo, change: Callable[[Repo], None], says: str, capsys: pytest.CaptureFixture[str]
) -> None:
    change(repo)
    assert repo.validate() == 1
    assert says in capsys.readouterr().out


def test_two_owners_may_use_one_name(repo: Repo) -> None:
    repo.write(page_files("demo", "1.0.0"), "page/alice/demo")
    repo.write(package_files("Demo data", "bob.demo", "0.1.0"), "dataset/bob/demo")
    repo.commit("two more entries named demo")
    assert repo.validate() == 0
    assert repo.build() == 0
    assert {"kimnt93/demo", "alice/demo", "bob.demo"} <= set(repo.lines())


def test_a_new_version_by_its_owner_passes(repo: Repo) -> None:
    release(repo, PAGE, "1.1.0")
    repo.commit()
    assert repo.pr("KimNT93") == 0


def test_a_pull_request_author_who_is_not_the_owner_fails(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    release(repo, PAGE, "1.1.0")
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
    release(repo, PAGE, "1.1.0")
    repo.commit()
    assert repo.build() == 0
    repo.commit("the catalog is not the pull request's")
    assert repo.pr("kimnt93") == 1
    assert f"{PAGE} 1.1.0: a line was added" in capsys.readouterr().out


def test_a_pull_request_may_yank_its_own_version(repo: Repo) -> None:
    release(repo, PAGE, "1.1.0")
    repo.commit()
    repo.release_on_main()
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


def test_a_change_of_the_docs_and_tests_needs_no_version(repo: Repo) -> None:
    repo.write({"tests/main.test.js": "// a test\n", "assets/shot-1.png": png() + b"\0"}, PAGE)
    repo.write({"README.md": readme("page", "Demo chart", ("1.0.0",), body="Again.")}, PAGE)
    repo.commit()
    assert repo.pr("kimnt93") == 0


def test_a_yanked_release_keeps_its_line_when_its_code_is_gone(repo: Repo) -> None:
    """Only the newest version is in the tree; an older one is read at its commit."""
    release(repo, PAGE, "1.1.0")
    repo.commit()
    repo.release_on_main()
    document = repo.catalog()
    line = next(x for x in document["entries"] if x["id"] == "kimnt93/demo")
    line["versions"][0]["yanked"] = True
    repo.set_catalog(document)
    repo.commit("yank")
    assert repo.pr("kimnt93") == 0 and repo.build("--check") == 0
    assert repo.build() == 0 and repo.lines()["kimnt93/demo"] == line


def test_two_versions_never_share_a_commit_without_version_folders(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    release(repo, PAGE, "1.1.0")
    repo.commit()
    repo.release_on_main()
    document = repo.catalog()
    line = next(x for x in document["entries"] if x["id"] == "kimnt93/demo")
    line["versions"][0]["commit"] = line["versions"][1]["commit"]
    repo.set_catalog(document)
    assert repo.validate() == 1
    assert "commit" in capsys.readouterr().out


def test_a_release_whose_manifest_states_another_version_fails(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    first = repo.git("rev-list", "--max-parents=0", "HEAD")
    release(repo, PAGE, "1.1.0")
    repo.commit()
    repo.release_on_main()
    document = repo.catalog()
    line = next(x for x in document["entries"] if x["id"] == "kimnt93/demo")
    line["versions"] = [{**line["versions"][1], "commit": first}]
    repo.set_catalog(document)
    assert repo.validate() == 1
    assert f"at {first} names demo 1.0.0, not demo 1.1.0" in capsys.readouterr().out


def test_a_commit_that_does_not_exist_fails(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    document = repo.catalog()
    document["entries"][0]["versions"][0]["commit"] = "1" * 40
    repo.set_catalog(document)
    assert repo.validate() == 1
    assert f"the commit {'1' * 40} does not exist" in capsys.readouterr().out


def test_a_commit_not_on_main_fails(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    release(repo, PACKAGE, "0.2.0")
    side = repo.commit("side")
    document = repo.catalog()
    line = next(x for x in document["entries"] if x["id"] == "kimnt93.feed")
    line["versions"].append({"version": "0.2.0", "commit": side, "yanked": False})
    line["latest"] = "0.2.0"
    repo.set_catalog(document)
    assert repo.validate() == 1
    assert "is not reachable from main" in capsys.readouterr().out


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
    repo.write({"src/profile.yaml": "market_id: binance_spot\n"}, BUILT_IN)
    assert repo.validate() == 1


#: The five profiles that leave the core, and the hash each one keeps (FINAL-5512). The VN30 futures
#: have a new one since 1.2.0, which opens at 08:45 (FINAL-5532); 1.1.0 had a4455c67f4b5839f.
MOVED_PROFILES = {
    "binance-perp": "cd4266d0552ab0ed",
    "vn-futures-vn30": "4e6c73bfd9ba6e8c",
    "vn-stock-hnx": "f06ab408e29b2a73",
    "vn-stock-hose": "b36cbcfa051f01df",
    "vn-stock-upcom": "123031a78c5ac7db",
}


@pytest.fixture
def core_with_the_five(monkeypatch: pytest.MonkeyPatch) -> None:
    """A core that still ships the five profiles, as it was before they left it."""
    five = frozenset(name.replace("-", "_") for name in MOVED_PROFILES)
    shipped = entries.core_profiles() | five
    monkeypatch.setattr(entries, "core_profiles", lambda: shipped)


def _gets_its_own_file(repo: Repo, name: str) -> str:
    """The built-in profile ``name`` on ``main``, then its own ``profile.yaml`` on ``pr``."""
    folder, market = f"profile/equitysi/{name}", name.replace("-", "_")
    repo.git("checkout", "-q", "main")
    repo.write(_readme_only("profile", "A profile"), folder)
    repo.commit("built-in profile")
    assert repo.build() == 0
    repo.commit("catalog")
    repo.git("checkout", "-q", "-B", "pr")
    if name in MOVED_PROFILES:
        text = (ROOT / folder / "src/profile.yaml").read_text(encoding="utf-8")
        setup = yaml.safe_load(text)["profile"]
    else:
        text = profiles.profile_files(None)[market].path.read_text(encoding="utf-8")
        setup = yaml.safe_load(text)
    file = {"schema": "vth.profile.v2", "version": "1.1.0", "profile": setup}
    repo.write({"README.md": readme("profile", "A profile", ("1.0.0", "1.1.0")),
                "src/profile.yaml": yaml.safe_dump(file, sort_keys=False)}, folder)  # fmt: skip
    repo.commit("its own file")
    return f"equitysi/{name}"


@pytest.mark.usefixtures("core_with_the_five")
@pytest.mark.parametrize("name", sorted(MOVED_PROFILES))
def test_the_first_release_of_a_moved_profile_replaces_its_built_in_version(
    repo: Repo, name: str
) -> None:
    entry = _gets_its_own_file(repo, name)
    before = repo.lines()[entry]
    assert [v.get("built_in") for v in before["versions"]] == [name.replace("-", "_")]
    assert repo.pr("boss") == 0
    commit = repo.merge()
    assert repo.build() == 0
    after = repo.lines()[entry]
    released = repo.git("log", "-1", "--first-parent", "--format=%H", f"profile/{entry}")
    assert commit == released
    assert after["versions"] == [{"version": "1.1.0", "commit": released, "yanked": False}]
    assert after["latest"] == "1.1.0"
    same = set(before) - {"versions", "latest"}
    assert {key: after[key] for key in same} == {key: before[key] for key in same}
    repo.commit("catalog")
    assert repo.build("--check") == 0
    assert repo.validate() == 0


def test_another_built_in_profile_cannot_get_its_own_file(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    _gets_its_own_file(repo, "binance-spot")
    assert repo.pr("boss") == 1
    assert "profile/equitysi/binance-spot: the profile is built in" in capsys.readouterr().out


def _swap(name: str, *new: dict, owner: str = "equitysi") -> list[str]:
    """What ``catalog_edits`` finds when the built-in version of a line becomes ``new``."""
    line = {"id": f"{owner}/{name}", "kind": "profile", "owner": owner, "name": name}
    old = {"version": "1.0.0", "built_in": name.replace("-", "_"), "yanked": False}
    return validate_catalog.catalog_edits(
        {"entries": [{**line, "latest": "1.0.0", "versions": [old]}]},
        {"entries": [{**line, "latest": new[-1]["version"], "versions": list(new)}]},
    )


def test_the_built_in_version_gives_way_for_the_five_names_only() -> None:
    new = {"version": "1.1.0", "commit": "1" * 40, "yanked": False}
    for name in MOVED_PROFILES:
        assert _swap(name, new) == []
        assert _swap(name, new, owner="kimnt93")
        assert _swap(name, {**new, "version": "0.9.0"})
        assert _swap(name, {**new, "version": "1.0.0"})
        assert _swap(name, new, {**new, "version": "1.2.0"})
        assert _swap(name, {"version": "1.1.0", "built_in": "binance_spot", "yanked": False})
    assert _swap("binance-spot", new)


@pytest.mark.parametrize("name", sorted(MOVED_PROFILES))
def test_a_moved_profile_installs_and_keeps_its_hash(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    settings = load_settings({"VT_HOME": str(tmp_path / "vt")}).ensure()
    market = name.replace("-", "_")
    text = (ROOT / "profile/equitysi" / name / "src/profile.yaml").read_text(encoding="utf-8")
    version = "1.2.0" if name == "vn-futures-vn30" else "1.1.0"
    result = plugin_profiles.place_profile(
        f"equitysi/{name}", version, "0" * 40, text, src=True,
        source={"id": "community", "url": "https://github.com/EquitySI/vth-community"},
        settings=settings, dry_run=False, notice=lambda _line: None,
    )  # fmt: skip
    assert result["status"] == "changed"
    held = profiles.profile_files(settings)[market]
    assert not held.builtin and held.path == settings.profiles_dir / f"{market}.yaml"
    [row] = [r for r in profiles.list_profiles(settings) if r["id"] == market]
    assert row["profile_hash"] == MOVED_PROFILES[name]


# The VN30 futures open at 08:45 (FINAL-5532): the exchange's contract table, item 9.

VN30_FUTURES = ROOT / "profile/equitysi/vn-futures-vn30"
VIETNAM = ZoneInfo("Asia/Ho_Chi_Minh")


@pytest.fixture
def vn30_home(tmp_path: Path) -> Settings:
    """A home with the entry's profile, as an install writes it."""
    settings = load_settings({"VT_HOME": str(tmp_path / "vt")}).ensure()
    setup = yaml.safe_load((VN30_FUTURES / "src/profile.yaml").read_text(encoding="utf-8"))
    (settings.profiles_dir / "vn_futures_vn30.yaml").write_text(
        yaml.safe_dump(setup["profile"], sort_keys=False), encoding="utf-8"
    )
    return settings


def _minutes(settings: Settings, *starts: datetime) -> None:
    """A 1m bar of VN30F1M for each start, stored as a download of the DNSE plugin stores it: a bar
    is stamped with its end, and each one has other prices."""
    n = len(starts)
    ohlcv.ingest_columns(
        settings,
        {
            "datetime": [(start + timedelta(minutes=1)).astimezone(UTC) for start in starts],
            "symbol": ["VN30F1M"] * n,
            "open": [10_000.0 + i for i in range(n)],
            "high": [10_002.0 + i for i in range(n)],
            "low": [9_999.0 + i for i in range(n)],
            "close": [10_001.0 + i for i in range(n)],
            "volume": [10.0] * n,
        },
        source="dnse", market="futures", interval="1m",
    )  # fmt: skip


def _problems(settings: Settings, interval: str) -> list[dict[str, Any]]:
    """What `vth data validate` with the profile says of the stored bars."""
    frame, _ = ohlcv.panel_frame(settings, {"instruments": ["VN30F1M"], "interval": interval})
    return data.panel_problems(frame, profiles.get_profile(settings, "vn_futures_vn30"))


def test_the_vn30_futures_session_opens_at_0845_and_closes_as_before(vn30_home: Settings) -> None:
    """A bar that starts at 08:45 is in the session and one at 08:44 is not. The pause and the close
    at 14:45 are those of 1.1.0."""
    clock = ["08:44", "08:45", "08:59", "09:00", "11:29", "11:30", "12:59", "13:00", "14:44", "14:45"]
    day = datetime(2026, 11, 16, tzinfo=VIETNAM)
    starts = [day + timedelta(hours=int(c[:2]), minutes=int(c[3:])) for c in clock]
    _minutes(vn30_home, *starts)
    outside = [
        datetime.fromisoformat(p["datetime"]).astimezone(VIETNAM) - timedelta(minutes=1)
        for p in _problems(vn30_home, "1m")
        if p["rule"] == "outside_session"
    ]
    assert [f"{start:%H:%M}" for start in outside] == ["08:44", "11:30", "12:59", "14:45"]


def test_the_vn30_futures_minutes_from_0845_give_the_daily_bars_of_before(
    vn30_home: Settings,
) -> None:
    """Three whole days of minutes from 08:45: no warning, and each daily bar has its first minute at
    08:45 and ends at 14:45, as with 1.1.0. The third day has no later bar, so it is not over."""
    days = [datetime(2026, 11, day, tzinfo=VIETNAM) for day in (16, 17, 18)]
    clock = [*range(8 * 60 + 45, 11 * 60 + 30), *range(13 * 60, 14 * 60 + 45)]
    _minutes(vn30_home, *(day + timedelta(minutes=m) for day in days for m in clock))
    assert _problems(vn30_home, "1m") == []
    assert {p["rule"] for p in _problems(vn30_home, "1d")} <= {"short_history"}  # two bars
    frame, _ = ohlcv.panel_frame(vn30_home, {"instruments": ["VN30F1M"], "interval": "1d"})
    n = len(clock)
    assert frame.select("datetime", "open", "high", "low", "close", "volume").rows() == [
        (
            (day + timedelta(hours=14, minutes=45)).astimezone(UTC),
            10_000.0 + i * n, 10_001.0 + (i + 1) * n, 9_999.0 + i * n, 10_000.0 + (i + 1) * n, 10.0 * n,
        )
        for i, day in enumerate(days[:2])
    ]  # fmt: skip
    calendar = TradingCalendar(profiles.get_profile(vn30_home, "vn_futures_vn30"))
    assert calendar.bar_start("2026-11-16T07:45:00Z", "1d") == "2026-11-16T01:45:00Z"  # 08:45
    assert calendar.daily_bar_end("2026-11-16") == "2026-11-16T07:45:00Z"  # 14:45


def test_the_vn30_futures_readme_names_the_hash_and_the_source_of_the_time() -> None:
    text = (VN30_FUTURES / "README.md").read_text(encoding="utf-8")
    front, body = text.split("---\n", 2)[1:]
    version = yaml.safe_load((VN30_FUTURES / "src/profile.yaml").read_text("utf-8"))["version"]
    assert version == "1.2.0"
    assert list(yaml.safe_load(front)["changelog"]) == [version, "1.1.0", "1.0.0"]
    assert f"`{MOVED_PROFILES['vn-futures-vn30']}`" in body
    assert "https://hnx.vn/vi-vn/huong-dan/chi-tiet-thu-tuc-36-65.html" in body
    assert "https://hnx.vn/en-gb/chi-tiet-su-kien-60000956-0-hnx.html?_page=1" in body


def test_a_profile_entry_with_no_version_that_is_not_a_core_profile_has_no_line(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.write(_readme_only("profile", "Not a profile"), "profile/equitysi/nowhere")
    repo.write(_readme_only("profile", "Not official"), "profile/kimnt93/binance-spot")
    repo.commit("two profiles without versions")
    assert repo.build() == 0
    assert not {"equitysi/nowhere", "kimnt93/binance-spot"} & set(repo.lines())
    assert repo.validate() == 1
    assert "profile/equitysi/nowhere/src/profile.yaml is missing" in capsys.readouterr().out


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
    release(repo, PAGE, "1.1.0")
    manifest = json.loads(plugin_manifest("demo", "1.1.0"))
    manifest["connect"] = ["wss://stream.demo.example", "https://api.demo.example"]
    repo.write({"src/vth-plugin.json": json.dumps(manifest)}, PAGE)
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
    repo.write({"src/vth-plugin.json": worker_manifest("glance", "1.0.0")}, WORKER)
    repo.write({"src/main.js": 'vth.view.render({ t: "Text", props: { text: "up" } });\n'},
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
    repo.write({"src/vth-plugin.json": worker_manifest("demo", "1.1.0")}, PAGE)
    repo.write({"src/main.js": 'vth.view.render({ t: "Text", props: { text: "up" } });\n'},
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


# ------------------------------------------------------ releases that name a version folder


@pytest.fixture
def moved(tmp_path: Path) -> Repo:
    """``main`` with a folder for each version and the catalog that names it; on the branch ``pr``
    the code is moved to ``src/``."""
    made = new_repo(tmp_path)
    for version in ("1.0.0", "1.1.0"):
        made.write({"vth-plugin.json": plugin_manifest("demo", version),
                    "index.html": f"<!doctype html><p>{version}</p>\n"},
                   f"{PAGE}/{version}")  # fmt: skip
    made.write(entry_files("page", "Demo chart", ("1.0.0", "1.1.0")), PAGE)
    made.write({"pyproject.toml": pyproject("kimnt93.feed", "0.1.0"), "src/code.txt": "x\n"},
               f"{PACKAGE}/0.1.0")  # fmt: skip
    made.write(entry_files("dataset", "Demo feed", ("0.1.0",)), PACKAGE)
    commit = made.commit("entries")

    def version(folder: str, number: str, *, yanked: bool = False) -> dict:
        return {"version": number, "folder": f"{folder}/{number}", "commit": commit,
                "yanked": yanked}  # fmt: skip

    def line(kind: str, name: str, latest: str, versions: list[dict], **more: str) -> dict:
        shown = f"kimnt93.{name}" if "package" in more else f"kimnt93/{name}"
        return {"id": shown, "kind": kind, "owner": "kimnt93", "name": name, **more,
                "title": "x", "latest": latest, "versions": versions}  # fmt: skip

    page = [version(PAGE, "1.0.0", yanked=True), version(PAGE, "1.1.0")]
    document = {
        "schema": "vth.plugin.catalog.v3",
        "revision": 4,
        "generated_at": "2026-01-01T00:00:00Z",
        "entries": [
            line("page", "demo", "1.1.0", page, runtime="iframe"),
            line("dataset", "feed", "0.1.0", [version(PACKAGE, "0.1.0")], package="kimnt93.feed"),
        ],
    }
    made.set_catalog(document)
    assert made.build() == 0  # the listing of each line, as the generator writes it
    made.commit("catalog")
    made.git("checkout", "-q", "-b", "pr")
    made.git("rm", "-q", "-r", f"{PAGE}/1.0.0")
    made.git("mv", f"{PAGE}/1.1.0", f"{PAGE}/src")
    for name in ("pyproject.toml", "src"):
        made.git("mv", f"{PACKAGE}/0.1.0/{name}", f"{PACKAGE}/{name}")
    made.commit("the code moves to src/")
    return made


def test_the_move_to_src_passes_and_releases_nothing(moved: Repo) -> None:
    assert moved.validate() == 0
    assert moved.build("--check", "--ref", "main") == 0
    assert moved.build("--check") == 0
    assert moved.pr("kimnt93") == 0
    before = moved.catalog()
    moved.merge()
    assert moved.build() == 0 and moved.catalog() == before
