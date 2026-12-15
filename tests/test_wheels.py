"""The prebuilt wheels of native packages (PLG-36): the rules (``scripts/wheels.py``), the
generator's ``wheels`` field, the validator, the workflow's steps (``scripts/build_wheels.py``) and
the core's install code reading the line (``vector_trading.services.plugin_wheel``).

Each test starts from a ``main`` that holds one native package, ``data/kimnt93.fast``, its catalog
line and its two wheels as the workflow commits them, then breaks one rule.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_wheels  # noqa: E402
import wheels  # noqa: E402
from vector_trading.errors import ConfigError  # noqa: E402
from vector_trading.extensions.catalog import parse_catalog  # noqa: E402
from vector_trading.services.plugin_wheel import Machine, select_wheel  # noqa: E402

from test_catalog import PACKAGE, Repo, entry_files, pyproject  # noqa: E402

NATIVE = "data/kimnt93.fast"
NAME = "kimnt93.fast"
TREE = "vth/community_kimnt93/fast"
LINUX = "manylinux_2_28_x86_64"
MAC = "macosx_11_0_arm64"


def native_pyproject(version: str) -> str:
    return pyproject(NAME, version) + 'native = true\nlanguages = ["rust"]\n'


def wheel(
    version: str = "0.1.0",
    *,
    dist: str = "kimnt93_fast",
    extra: dict[str, bytes] | None = None,
) -> bytes:
    """A wheel of ``dist`` ``version``: the package's tree, a compiled module, the dist-info; the
    same bytes on every call (a fixed timestamp)."""
    files = {
        f"{TREE}/__init__.py": b"from ._native import first_lots\n",
        f"{TREE}/_native.abi3.so": b"\x7fELF not really\n",
        f"{dist}-{version}.dist-info/METADATA": f"Name: {NAME}\nVersion: {version}\n".encode(),
        f"{dist}-{version}.dist-info/WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: false\n",
        f"{dist}-{version}.dist-info/RECORD": b"",
        **(extra or {}),
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for path, data in files.items():
            archive.writestr(zipfile.ZipInfo(path, date_time=(2026, 1, 1, 0, 0, 0)), data)
    return out.getvalue()


def wheel_file(version: str, platform: str, python: str = "cp311-abi3") -> str:
    return f"kimnt93_fast-{version}-{python}-{platform}.whl"


def wheel_path(version: str, platform: str, python: str = "cp311-abi3") -> str:
    return f"wheels/{NAME}/{version}/{wheel_file(version, platform, python)}"


def release(repo: Repo, version: str) -> None:
    """Bump the native package to ``version`` on ``main``, with a CHANGELOG section for it."""
    changelog = (repo.path / NATIVE / "CHANGELOG.md").read_text()
    head, rest = changelog.split("## ", 1)
    repo.write({"pyproject.toml": native_pyproject(version)}, NATIVE)
    repo.write({"CHANGELOG.md": f"{head}## {version}\n\nNew.\n\n## {rest}"}, NATIVE)
    commit_on_main(repo, f"release {version}")


def commit_on_main(repo: Repo, message: str) -> None:
    repo.git("checkout", "-q", "main")
    repo.commit(message)
    repo.git("checkout", "-q", "pr")
    repo.git("merge", "-q", "--ff-only", "main")


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    """``main``: two packages (one native), the catalog, the wheels the workflow placed and the
    catalog that lists them; then a branch ``pr``."""
    made = Repo(tmp_path / "repo")
    made.path.mkdir()
    made.git("init", "-q", "-b", "main")
    made.write({".github/MAINTAINERS": "# maintainers\nboss\n"})
    made.write(entry_files("source", "Demo feed", ("0.1.0",)), PACKAGE)
    made.write({"pyproject.toml": pyproject("kimnt93.feed", "0.1.0")}, PACKAGE)
    made.write(entry_files("source", "Fast feed", ("0.1.0",)), NATIVE)
    made.write({"pyproject.toml": native_pyproject("0.1.0")}, NATIVE)
    made.commit("entries")
    made.set_catalog({"schema": "vth.plugin.catalog.v1", "plugins": []})
    assert made.build() == 0
    made.commit("catalog")
    made.write({wheel_path("0.1.0", LINUX): wheel(), wheel_path("0.1.0", MAC): wheel()})
    made.commit("wheels")
    assert made.build() == 0
    made.commit("catalog with wheels")
    made.git("checkout", "-q", "-b", "pr")
    return made


def line(repo: Repo) -> dict:
    return {item["id"]: item for item in repo.catalog()["plugins"]}[NAME]


# ------------------------------------------------------------------------------ the rules


def test_a_wheel_of_the_package_passes() -> None:
    package = wheels.package_of(NAME)
    assert wheels.problems(wheel(), wheel_file("0.1.0", LINUX), name=NAME, version="0.1.0",
                           package=package) == []  # fmt: skip


def test_a_wheel_with_an_extra_top_level_folder_is_refused() -> None:
    data = wheel(extra={"tools/run.py": b"print('hello')\n"})
    found = wheels.problems(
        data, wheel_file("0.1.0", LINUX), name=NAME, version="0.1.0",
        package=wheels.package_of(NAME),
    )  # fmt: skip
    assert len(found) == 1 and "extra top-level folder or file tools" in found[0]


@pytest.mark.parametrize(
    ("data", "file", "says"),
    [
        (wheel(), wheel_file("0.1.0", LINUX, "cp312-cp312"), "is tagged cp312-cp312"),
        (wheel(), wheel_file("0.1.0", LINUX, "cp312-abi3"), "is tagged cp312-abi3"),
        (wheel(), "kimnt93_other-0.1.0-cp311-abi3-win_amd64.whl", "names kimnt93_other 0.1.0"),
        (wheel(), wheel_file("0.2.0", LINUX), "names kimnt93_fast 0.2.0"),
        (wheel(), "fast.whl", "not a wheel file name"),
        (wheel(extra={"vth/__init__.py": b""}), wheel_file("0.1.0", LINUX), "no __init__.py"),
        (b"x" * 15_000_001, wheel_file("0.1.0", LINUX), "over the limit of 15000000 bytes"),
    ],
)
def test_a_wheel_that_breaks_a_rule_is_refused(data: bytes, file: str, says: str) -> None:
    found = wheels.problems(
        data, file, name=NAME, version="0.1.0", package=wheels.package_of(NAME)
    )
    assert any(says in problem for problem in found), found


def test_a_pure_wheel_and_an_older_stable_abi_pass() -> None:
    for python in ("py3-none", "cp38-abi3", "cp310-abi3"):
        platform = "any" if python == "py3-none" else LINUX
        found = wheels.problems(
            wheel(), wheel_file("0.1.0", platform, python), name=NAME, version="0.1.0",
            package=wheels.package_of(NAME),
        )  # fmt: skip
        assert found == [], python


def test_the_listed_platform_is_the_one_most_machines_meet() -> None:
    name = wheels.parse_name(
        "x-1.0-cp311-abi3-manylinux_2_28_x86_64.manylinux_2_27_x86_64.whl"
    )
    assert name is not None and name.platform == "manylinux_2_27_x86_64"
    mac = wheels.parse_name("x-1.0-cp311-abi3-macosx_11_0_arm64.whl")
    assert mac is not None and mac.platform == MAC


# ------------------------------------------------------------------------------ the catalog


def test_the_generator_lists_the_wheels_of_the_tree(repo: Repo) -> None:
    listed = line(repo)["wheels"]
    data = wheel()
    assert listed == [
        {
            "file": wheel_path("0.1.0", platform),
            "platform": platform,
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
        }
        for platform in (MAC, LINUX)
    ]
    assert "wheels" not in {i["id"]: i for i in repo.catalog()["plugins"]}["kimnt93.feed"]
    assert repo.validate() == 0
    assert repo.build("--check") == 0
    assert repo.pr("kimnt93") == 0


def test_the_core_install_picks_the_machine_s_wheel_and_refuses_a_platform_with_none(
    repo: Repo,
) -> None:
    text = (repo.path / "index.json").read_text()
    entry = parse_catalog(text, source_id="t", revision="r").find(NAME)
    linux = select_wheel(entry, "0.1.0", Machine("linux", "x86_64", glibc=(2, 39)))
    assert linux.platform == LINUX
    mac = select_wheel(entry, "0.1.0", Machine("macos", "aarch64", macos=(14, 0)))
    assert mac.platform == MAC
    with pytest.raises(ConfigError) as refused:
        select_wheel(entry, "0.1.0", Machine("linux", "riscv64", glibc=(2, 39)))
    message = str(refused.value)
    assert message.startswith("no prebuilt wheel for linux_riscv64: ")
    assert f"has wheels for {MAC}, {LINUX}" in message
    assert "vth never builds native code on this machine; nothing was installed" in message
    with pytest.raises(ConfigError, match="no prebuilt wheel for linux_x86_64"):
        select_wheel(entry, "0.1.0", Machine("linux", "x86_64", glibc=(2, 17)))


def test_a_line_whose_wheel_differs_from_the_tree_fails(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo.path / wheel_path("0.1.0", MAC)).write_bytes(wheel(extra={f"{TREE}/x.py": b""}))
    commit_on_main(repo, "a changed wheel")
    assert repo.validate() == 1
    assert "differs from its sha256 and bytes" in capsys.readouterr().out
    assert repo.build("--check") == 1


@pytest.mark.parametrize(
    ("path", "data", "says"),
    [
        (wheel_path("0.1.0", "win_amd64"), wheel(extra={"evil/x.py": b""}), "extra top-level"),
        (wheel_path("0.1.0", "win_amd64", "cp312-cp312"), wheel(), "is tagged cp312-cp312"),
        (wheel_path("0.3.0", "win_amd64"), wheel("0.3.0"), "has no version 0.3.0"),
        ("wheels/kimnt93.feed/0.1.0/kimnt93_feed-0.1.0-py3-none-any.whl", wheel(), "not a native"),
        ("wheels/kimnt93.fast/notes.txt", b"hello", "is wheels/<id>/<version>/<file>.whl"),
        (wheel_path("0.1.0", LINUX, "cp310-abi3"), wheel(), "a second wheel"),
    ],
)
def test_the_validator_refuses_a_wheel_that_breaks_a_rule(
    repo: Repo, path: str, data: bytes, says: str, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.write({path: data})
    commit_on_main(repo, "a wheel")
    assert repo.validate() == 1
    assert says in capsys.readouterr().out


def test_the_repository_keeps_two_versions_of_wheels(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    for version in ("0.2.0", "0.3.0"):
        release(repo, version)
        assert repo.build() == 0
        repo.write({wheel_path(version, LINUX): wheel(version)})
        commit_on_main(repo, f"wheels {version}")
    assert repo.validate() == 1
    assert "holds the wheels of 3 versions; the repository keeps the newest 2" in (
        capsys.readouterr().out
    )
    assert build_wheels.prune(repo.path) == [f"wheels/{NAME}/0.1.0"]
    assert sorted(p.name for p in (repo.path / "wheels" / NAME).iterdir()) == ["0.2.0", "0.3.0"]
    commit_on_main(repo, "pruned")
    assert repo.build() == 0
    commit_on_main(repo, "catalog")
    assert [w["file"].split("/")[2] for w in line(repo)["wheels"]] == ["0.2.0", "0.3.0"]
    assert repo.validate() == 0


def test_a_pull_request_never_touches_wheels(
    repo: Repo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.remove(wheel_path("0.1.0", MAC))
    repo.commit("drop a wheel")
    assert repo.build() == 0
    repo.commit("its catalog")
    assert repo.pr("boss") == 1
    out = capsys.readouterr().out
    assert "wheels/ is written by the catalog workflow only" in out
    assert "wheels was edited; only the catalog workflow writes it" in out


def test_a_wheel_is_not_held_to_the_5_mb_file_limit(repo: Repo) -> None:
    big = wheel(extra={f"{TREE}/table.bin": bytes(range(256)) * 24_000})  # 6.1 MB, stored
    repo.write({wheel_path("0.1.0", "win_amd64"): big})
    commit_on_main(repo, "a big wheel")
    assert repo.build() == 0
    commit_on_main(repo, "catalog")
    assert repo.validate() == 0


# ------------------------------------------------------------------------------ the workflow




def test_the_plan_lists_a_released_native_version_without_wheels(repo: Repo) -> None:
    assert build_wheels.plan(repo.path, "HEAD") == []
    release(repo, "0.2.0")
    head = repo.git("rev-parse", "HEAD")
    assert build_wheels.plan(repo.path, "HEAD") == [
        {
            "id": NAME,
            "name": NAME,
            "path": NATIVE,
            "version": "0.2.0",
            "commit": head,
            "rust": True,
        }
    ]


def test_place_puts_the_planned_wheels_in_their_folder(repo: Repo, tmp_path: Path) -> None:
    release(repo, "0.2.0")
    dist = tmp_path / "dist"
    (dist / "a").mkdir(parents=True)
    (dist / "b").mkdir()
    (dist / "a" / wheel_file("0.2.0", LINUX)).write_bytes(wheel("0.2.0"))
    (dist / "b" / wheel_file("0.2.0", MAC)).write_bytes(wheel("0.2.0"))
    assert build_wheels.place(repo.path, "HEAD", dist) == []
    assert (repo.path / wheel_path("0.2.0", LINUX)).read_bytes() == wheel("0.2.0")
    commit_on_main(repo, "wheels")
    assert repo.build() == 0
    commit_on_main(repo, "catalog")
    assert {w["platform"] for w in line(repo)["wheels"] if "/0.2.0/" in w["file"]} == {LINUX, MAC}
    assert repo.validate() == 0
    assert build_wheels.plan(repo.path, "HEAD") == []


@pytest.mark.parametrize(
    ("file", "data", "says"),
    [
        (wheel_file("0.2.0", LINUX), wheel("0.2.0", extra={"x/y": b""}), "extra top-level"),
        (wheel_file("0.1.0", LINUX), wheel(), "the plan asked for no such wheel"),
        ("kimnt93_feed-0.1.0-py3-none-any.whl", wheel(), "the plan asked for no such wheel"),
    ],
)
def test_place_refuses_and_places_nothing(
    repo: Repo, tmp_path: Path, file: str, data: bytes, says: str
) -> None:
    release(repo, "0.2.0")
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / wheel_file("0.2.0", MAC)).write_bytes(wheel("0.2.0"))
    (dist / file).write_bytes(data)
    found = build_wheels.place(repo.path, "HEAD", dist)
    assert any(says in problem for problem in found), found
    assert not (repo.path / "wheels" / NAME / "0.2.0").exists()


def test_the_cli_prints_the_plan_as_json(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    release(repo, "0.2.0")
    assert build_wheels.main(["--repo", str(repo.path), "plan"]) == 0
    assert [i["version"] for i in json.loads(capsys.readouterr().out)] == ["0.2.0"]
    shutil.rmtree(repo.path / "wheels")
    assert build_wheels.main(["--repo", str(repo.path), "prune"]) == 0
