"""Build an entry the way `vth plugins install` will: `make build` runs this.

    python scripts/build_entry.py --type data --entry data/<owner>.<slug>   # one entry
    python scripts/build_entry.py --all                                       # every entry

A package (execution, data, broker, the seven legacy packages included) is installed with
`pip install --no-deps --target <stage>`, the installer's own command; then the core's public
stage check (`vector_trading.services.plugin_stage.check_stage`, the installer's two checks)
judges the stage: it holds the package's one dist-info and its one import package and nothing
else, and a new Python process loads every entry point of the kind from it. A copy kind (plugin,
profile, dataset) has no artifact: every version's manifest must parse; a built-in profile's
profile is the core's, loaded by the core. Nothing is written to the repository.

A native package (`[tool.vth] native = true`: Rust or C++ behind the Python interface) is built
into a wheel, as the catalog workflow builds it for each platform (PLG-36):

1. the core checker's static native rules first (NAT-LOCK, NAT-DEPS, HC-BUILDNET, HC-NATIVE-NET):
   nothing is built while one fails, so a build script that reaches the network never runs;
2. the wheel, offline: Rust with `cargo fetch --locked` (crates.io, the lock's versions), then
   `maturin build --release --strip --locked --offline` (`[tool.maturin]`, pyo3 `abi3-py311`);
   C++ with `pip wheel --no-build-isolation --no-index` of scikit-build-core (CMake, the stable
   ABI), with CMake's downloads disconnected;
3. the wheel's name, tags, size and file list (scripts/wheels.py: the core's stage rule);
4. a clean virtual environment with nothing but the wheel: every compiled module of the wheel
   loads; then, with the core added to that environment, `import vth.community_<o>.<slug>`
   takes the compiled modules from the wheel and every entry point of the package loads;
5. the installer's stage check on the wheel unpacked with `pip install --no-deps --no-index
   --target` (what `vth plugins install` does with the prebuilt wheel).

Exit 0 when every build passed, 1 when one did not, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Final

import wheels

from build_catalog import ROOT
from check_entry import _one, cargo, native_static
from entries import PACKAGES, TOP, Entry, built_in, every_entry, stage
from vector_trading.errors import ConfigError
from vector_trading.extensions import check
from vector_trading.services.plugin_stage import check_stage

_PIP_TIMEOUT: Final = 900
_BUILD_TIMEOUT: Final = 1800
#: Loads every compiled module of the package from a wheel installed in a clean environment
#: (argv: the package's folder), by file, without importing the package (the core is absent).
_LOAD_NATIVE: Final = """
import importlib.machinery, importlib.util, pathlib, sys, sysconfig
root = pathlib.Path(sysconfig.get_paths()["platlib"]) / sys.argv[1]
suffixes = tuple(importlib.machinery.EXTENSION_SUFFIXES)
found = sorted(p for p in root.rglob("*") if p.name.endswith(suffixes))
if not found:
    sys.exit(f"no compiled module under {sys.argv[1]}")
for path in found:
    name = path.name.split(".", 1)[0]
    loader = importlib.machinery.ExtensionFileLoader(name, str(path))
    spec = importlib.util.spec_from_file_location(name, path, loader=loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    print(path.relative_to(root).as_posix())
"""
#: Imports the package and loads every entry point of its distribution (argv: the package, the
#: distribution, the entry-point group), from a wheel installed in a clean environment that has
#: the core: every compiled module must come from that environment.
_LOAD_PACKAGE: Final = """
import importlib, importlib.machinery, importlib.metadata, pathlib, sys, sysconfig
package, dist, group = sys.argv[1:4]
site = pathlib.Path(sysconfig.get_paths()["platlib"]).resolve()
module = importlib.import_module(package)
here = pathlib.Path(module.__file__).resolve()
if not here.is_relative_to(site):
    sys.exit(f"{package} was imported from {here}, not from the clean environment")
root = here.parent
suffixes = tuple(importlib.machinery.EXTENSION_SUFFIXES)
for path in sorted(p for p in root.rglob("*") if p.name.endswith(suffixes)):
    parts = path.relative_to(root).with_name(path.name.split(".", 1)[0]).parts
    loaded = importlib.import_module(".".join((package, *parts)))
    if pathlib.Path(loaded.__file__).resolve() != path.resolve():
        sys.exit(f"{loaded.__name__} was imported from {loaded.__file__}, not from the wheel")
points = [e for e in importlib.metadata.distribution(dist).entry_points if e.group == group]
if not points:
    sys.exit(f"{dist} has no entry point in {group}")
for point in points:
    point.load()
    print(f"{point.name} = {point.value}")
"""


def build_package(folder: Path, scratch: Path) -> list[str]:
    """What stops the package in ``folder`` from installing, or nothing."""
    project = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
    name = str(project.get("project", {}).get("name", ""))
    kind = str(project.get("tool", {}).get("vth", {}).get("kind"))
    target = scratch / f"stage-{name}"
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-deps",
            "--no-input",
            "--disable-pip-version-check",
            "--target",
            str(target),
            str(folder),
        ],
        capture_output=True,
        text=True,
        timeout=_PIP_TIMEOUT,
    )
    if done.returncode != 0:
        return [
            "pip could not build it:\n    " + "\n    ".join(done.stderr.strip().splitlines()[-20:])
        ]
    try:
        report = check_stage(name, target, kind=kind)
    except ConfigError as exc:
        return [f"[tool.vth].{exc}"]
    return [] if report.ok else [f"the installer's stage check refuses it: {report.error}"]


def _run(argv: list[str], cwd: Path, env: dict[str, str] | None = None) -> str | None:
    """``None`` when the command passes, else its last lines."""
    try:
        done = subprocess.run(
            argv, cwd=cwd, env=env, capture_output=True, text=True, errors="replace",
            stdin=subprocess.DEVNULL, timeout=_BUILD_TIMEOUT, check=False,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        return f"`{Path(argv[0]).name} {argv[1]}` took longer than {_BUILD_TIMEOUT} s"
    except OSError as exc:
        return f"`{Path(argv[0]).name}` cannot start: {exc.strerror or type(exc).__name__}"
    if done.returncode == 0:
        return None
    tail = (done.stderr + done.stdout).strip().splitlines()[-20:]
    return f"`{Path(argv[0]).name} {argv[1]}` exited {done.returncode}:\n    " + "\n    ".join(tail)


def build_wheel(folder: Path, out: Path, scratch: Path) -> tuple[Path | None, list[str]]:
    """``(wheel, [])`` of the native package in ``folder``, built offline into ``out``; else
    ``(None, failures)``."""
    out.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if (folder / "Cargo.toml").is_file():
        cargo_exe, maturin = cargo(), shutil.which("maturin")
        if cargo_exe is None or maturin is None:
            return None, ["a Rust package needs cargo and maturin: run `make install` first."]
        env["PATH"] = os.pathsep.join([str(Path(cargo_exe).parent), env.get("PATH", "")])
        env["CARGO_TARGET_DIR"] = str(scratch / "target")
        failed = _run([cargo_exe, "fetch", "--locked"], folder, env)
        if failed is not None:
            return None, [failed]
        env["CARGO_NET_OFFLINE"] = "true"
        argv = [maturin, "build", "--release", "--strip", "--locked", "--offline", "--out",
                str(out), "--interpreter", sys.executable]  # fmt: skip
    elif (folder / "CMakeLists.txt").is_file():
        env["CMAKE_ARGS"] = "-DFETCHCONTENT_FULLY_DISCONNECTED=ON"
        argv = [sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation",
                "--no-index", "--no-input", "--disable-pip-version-check", "--wheel-dir",
                str(out), str(folder)]  # fmt: skip
    else:
        return None, ["a native package has a Cargo.toml (Rust) or a CMakeLists.txt (C++)."]
    failed = _run(argv, folder, env)
    if failed is not None:
        return None, [failed]
    built = sorted(out.glob("*.whl"))
    if len(built) != 1:
        return None, [f"the build made {len(built)} wheels, not one."]
    return built[0], []


def _clean_venv(scratch: Path, name: str) -> Path:
    """The Python of a new virtual environment with no package in it."""
    import venv

    folder = scratch / f"venv-{name}"
    venv.EnvBuilder(clear=True, with_pip=False).create(folder)
    for python in (folder / "bin" / "python", folder / "Scripts" / "python.exe"):
        if python.is_file():
            return python
    raise ConfigError(f"the virtual environment {folder} has no Python.")


def _site(python: Path) -> Path:
    done = subprocess.run(
        [str(python), "-I", "-c", "import sysconfig; print(sysconfig.get_paths()['platlib'])"],
        capture_output=True, text=True, check=True, timeout=60,
    )  # fmt: skip
    return Path(done.stdout.strip())


def try_wheel(wheel: Path, name: str, kind: str, package: str, scratch: Path) -> list[str]:
    """Steps 4 and 5 of the module docstring on a built ``wheel``: what fails, or nothing."""
    from vector_trading.extensions.contracts import GROUP_OF_KIND

    python = _clean_venv(scratch, name)
    pip = [sys.executable, "-m", "pip", "--python", str(python), "install", "--no-deps",
           "--no-index", "--no-input", "--disable-pip-version-check"]  # fmt: skip
    failed = _run([*pip, str(wheel)], scratch)
    if failed is not None:
        return [f"pip cannot install the wheel in a clean environment: {failed}"]
    tree = package.replace(".", "/")
    failed = _run([str(python), "-I", "-c", _LOAD_NATIVE, tree], scratch)
    if failed is not None:
        return [f"a compiled module of the wheel does not load in a clean environment: {failed}"]
    import vector_trading

    core_site = Path(vector_trading.__file__).resolve().parent.parent
    (_site(python) / "vth-community-build-core.pth").write_text(f"{core_site}\n", "utf-8")
    group = GROUP_OF_KIND[kind]
    failed = _run([str(python), "-I", "-c", _LOAD_PACKAGE, package, name, group], scratch)
    if failed is not None:
        return [f"the package does not import from its wheel: {failed}"]
    stage = scratch / f"stage-{name}"
    failed = _run([*pip[:3], *pip[5:], "--target", str(stage), str(wheel)], scratch)
    if failed is not None:
        return [f"pip cannot unpack the wheel into a stage: {failed}"]
    try:
        report = check_stage(name, stage, kind=kind)
    except ConfigError as exc:
        return [f"[tool.vth].{exc}"]
    return [] if report.ok else [f"the installer's stage check refuses it: {report.error}"]


def build_native(entry: Entry, folder: Path, scratch: Path) -> tuple[list[str], list[str]]:
    """``(failures, notes)`` of building the native package in ``folder`` (the module
    docstring's five steps)."""
    project = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
    name = str(project.get("project", {}).get("name", ""))
    version = str(project.get("project", {}).get("version", ""))
    kind = str(project.get("tool", {}).get("vth", {}).get("kind"))
    failed = native_static(entry, folder)
    if failed:
        return ["nothing was built: a static native rule fails", *failed], []
    built, failed = build_wheel(folder, scratch / f"wheel-{name}", scratch)
    if built is None:
        return failed, []
    package = wheels.package_of(f"{entry.owner}.{entry.name}")
    data = built.read_bytes()
    failed = wheels.problems(data, built.name, name=name, version=version, package=package)
    if not failed:
        failed = try_wheel(built, name, kind, package, scratch)
    note = f"wheel {built.name} ({len(data)} bytes): imports in a clean environment"
    return failed, [] if failed else [note]


def build_copy(entry: Entry, folder: Path, root: Path = ROOT) -> list[str]:
    """What stops a copy kind's versions from parsing, or nothing. A built-in profile's one
    version is the core's own profile, read by the core's loader."""
    market = built_in(entry, root)
    if market is not None:
        from vector_trading.services.profiles import BUILTIN_DIR, parse_profile

        try:
            parse_profile((BUILTIN_DIR / f"{market}.yaml").read_text(encoding="utf-8"))
        except Exception as exc:  # the core's loader names every problem in its message
            return [f"the core's built-in profile {market} does not load: {exc}"[:500]]
        return []
    try:
        report = check.run(entry.type, folder, static=True, only="manifest")
    except ConfigError as exc:
        return [str(exc)]
    return [found.text() for found in report.failed]


def _native(folder: Path) -> bool:
    path = folder / "pyproject.toml"
    return wheels.native(path.read_text(encoding="utf-8") if path.is_file() else None)


def build_one(entry: Entry, root: Path, scratch: Path) -> tuple[list[str], list[str]]:
    """``(failures, notes)`` of building one entry."""
    folder = stage(entry, root, scratch)
    if entry.type in PACKAGES and _native(folder):
        return build_native(entry, folder, scratch)
    if entry.type in PACKAGES:
        return build_package(folder, scratch), []
    return build_copy(entry, folder, root), []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--entry", help="One entry folder (with --type).")
    which.add_argument("--all", action="store_true", help="Every entry and every template.")
    parser.add_argument("--type", choices=tuple(TOP), dest="type_")
    parser.add_argument("--repo", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    root: Path = args.repo.resolve()
    try:
        if args.entry is not None:
            if args.type_ is None:
                raise ConfigError("--entry needs --type.")
            targets = [_one(root, args.type_, args.entry)]
        else:
            targets = every_entry(root)
    except ConfigError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    failures = 0
    with tempfile.TemporaryDirectory(prefix="vth-community-build-") as scratch:
        for entry in targets:
            failed, notes = build_one(entry, root, Path(scratch))
            sys.stdout.write(f"{'FAIL' if failed else 'ok':4} {entry.path} ({entry.type})\n")
            for line in [*failed, *notes]:
                sys.stdout.write(f"     {line}\n")
            failures += bool(failed)
    sys.stdout.write(f"{len(targets)} built, {failures} failed.\n")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
