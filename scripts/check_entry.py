"""Check entries the way `vth plugins install` will judge them: `make check` runs this.

    python scripts/check_entry.py --type data --entry data/<owner>.<slug>   # one entry
    python scripts/check_entry.py --changed origin/main                       # what a PR touches
    python scripts/check_entry.py --all                                       # every entry

For each entry it runs the core checker (`python -m vector_trading.extensions.check`: the entry
template, the manifest, the syntax, the contract, hard-coded hosts and secrets), then, unless
`--static`, the entry's own tests (pytest for a package, `node --test` for a plugin) and, for a
plugin, every version in the mock host (scripts/js-host/host.mjs, jsdom, offline; a worker version
has no page: the core checker runs it in its own worker mock host). A template
(`_template/<type>`) is checked as the entry of its example identity, where the placeholder rule
does not apply; an entry made from it fails that rule until every placeholder is replaced.

The seven legacy packages (vector_trading_connectors, vector_trading_exec, vth_data_*) are judged
by the core checker like any entry; their tests run in their own gate (`make -C <folder> check`,
which `make check-all` and CI run). What the core still finds in them and no change of theirs can
fix is a named exception in `KNOWN`, with its reason. Every entry is checked as git publishes it:
a copy of the files git tracks or would track (caches and `*.egg-info` are ignored files).

A native package (a `Cargo.toml` in the entry) has its crates fetched first, `cargo fetch
--locked` (crates.io, the versions of `Cargo.lock`), because the core checker builds it with
`--offline`; nothing is fetched while a static native rule (NAT-LOCK, NAT-DEPS, HC-BUILDNET,
HC-NATIVE-NET) fails, and `--static` fetches nothing.

Exit 0 when nothing failed, 1 when something did, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from build_catalog import BUILT_IN_VERSION, PENDING_ENTRIES, ROOT, git
from entries import PACKAGES, TOP, Entry, built_in, every_entry, locate, stage
from vector_trading.errors import ConfigError
from vector_trading.extensions import check
from vector_trading.extensions import entry as entries
from vector_trading.extensions.check_syntax import yanked_folders
from vector_trading.extensions.contracts import CATALOG_PATH
from vector_trading.extensions.rules import Finding, rule
from vector_trading.services.js_plugins import SHIM_SOURCE

HOST: Final = ROOT / "scripts" / "js-host" / "host.mjs"
#: The rule id of a mock-host finding: the core's CON-PLUGIN, whose static part (the setStatus
#: calls in the code) the core checker runs; the mock host runs the page.
HOST_RULE: Final = "CON-PLUGIN"
#: The steps of the core checker a built-in profile runs: it has no version folder, so no
#: manifest, syntax or contract of its own (the core's profile is checked in `_built_in`).
BUILT_IN_STEPS: Final = ("entry", "hardcode", "secret")
#: The week the core checker builds a profile's trading calendar for (check_contract).
CALENDAR_WEEK: Final = ("2026-01-05", "2026-01-11")
#: Paths whose change re-checks every template: the templates are the checker's own fixtures.
CHECKER_PATHS: Final = ("_template/", "scripts/", "mk/", "CORE_REVISION", "Makefile")
#: The named exceptions: findings of the core checker that no change of the entry may fix now,
#: each a note, not a failure, with its reason. A line is (rule, file, start of the message, why).
#: They live here, in a file only the maintainers change, never in an entry. Remove a line once
#: the entry or the core rule is fixed: `make check` then fails if the finding comes back.
_YAHOO: Final = "yahoo-chart 1.0.0 is released and never changes; 1.0.1 fixes it"
#: The two money-path packages: their files change only with their own replay tests and a
#: maintainer's review (AGENTS.md), which this check does not replace.
_MONEY: Final = "a money-path package, changed only with its replay tests and a maintainer's review"
_OLD_CI: Final = (
    f"{_MONEY}; the old repository's own CI file, kept so its history reads through (README); "
    "GitHub runs only this repository's root workflows, and it reaches nothing at check time"
)
_TEST_VALUE: Final = f"{_MONEY}; a value of a test beside the code, never requested"


def _known_lines(why: str, *items: tuple[str, str, str]) -> tuple[tuple[str, str, str, str], ...]:
    return tuple((rule_id, path, start, why) for rule_id, path, start in items)


KNOWN: Final = {
    "plugins/equitysi/yahoo-chart": (
        (
            HOST_RULE,
            "1.0.0/index.html",
            "never called vth.ui.setStatus",
            f"{_YAHOO}; it sets its status once a symbol is open, not on load",
        ),
        ("HC-ORDER", "1.0.0/main.js", "calls cancel()", f"{_YAHOO}; cancel is clearTimeout"),
        ("HC-ORDER", "1.0.0/main.js", "calls submit()", f"{_YAHOO}; submit opens a symbol"),
        (
            "SEC-ENTROPY",
            "1.0.0/tests/decoder.test.js",
            "a high-entropy string CgdC",
            f"{_YAHOO}; the string is a protobuf tick, not a secret",
        ),
    ),
    "broker/connectors": (
        *_known_lines(
            _OLD_CI,
            ("HC-URL", ".github/workflows/check.yml", "names https://github.com,"),
            ("HC-URL", "scripts/check_head.sh", "names https://github"),
        ),
        *_known_lines(
            _TEST_VALUE,
            ("HC-URL", "vector_trading_connectors/binance/test_binance.py",
             "names https://not-a-declared-host.invalid,"),
            ("HC-URL", "vector_trading_connectors/dnse/test_dnse.py",
             "names https://not-a-declared-host.invalid,"),
            ("HC-URL", "vector_trading_connectors/okx/test_okx.py", "names https://www.okx.com,"),
            ("HC-URL", "vector_trading_connectors/ssi/testing.py",
             "names https://sandbox.fence.invalid,"),
            ("HC-URL", "vector_trading_connectors/bybit/test_bybit.py", "names api-demo.bybit.com,"),
            ("HC-URL", "vector_trading_connectors/bybit/test_bybit.py",
             "names https://api-demo.bybit.com,"),
            ("HC-URL", "vector_trading_connectors/bybit/test_bybit.py",
             "names https://api-testnet.bybit.com,"),
            ("HC-URL", "vector_trading_connectors/bybit/test_bybit.py",
             "names https://api.bytick.com,"),
            ("HC-URL", "vector_trading_connectors/bybit/test_bybit.py",
             "names https://api.bybit.com.example.invalid,"),
            ("HC-URL", "vector_trading_connectors/bybit/test_bybit.py",
             "names https://example.invalid,"),
        ),
        *_known_lines(
            f"{_MONEY}; the test's fake secret PLACEHOLDER-SECRET, not a credential",
            ("SEC-ASSIGN", "vector_trading_connectors/binance/test_binance.py",
             "a secret assigned a literal PLAC"),
            ("SEC-ASSIGN", "vector_trading_connectors/dnse/test_dnse.py",
             "a secret assigned a literal PLAC"),
            ("SEC-ASSIGN", "vector_trading_connectors/okx/test_okx.py",
             "a secret assigned a literal PLAC"),
        ),
        (
            "SEC-URL",
            "vector_trading_connectors/binance/test_binance.py",
            "a secret in a URL query 7f18",
            f"{_MONEY}; the HMAC signature the test expects of the fake secret "
            "PLACEHOLDER-SECRET, not a credential",
        ),
        (
            "HC-URL",
            "vector_trading_connectors/bybit/live.py",
            "names https://www.bybit.com,",
            f"{_MONEY}; a link in a field's help text, where a person creates a key; the "
            "connector never requests it",
        ),
        (
            "HC-URL",
            "vector_trading_connectors/ssi/transport.py",
            "names https://guide.ssi.com.vn,",
            f"{_MONEY}; a link in an error message for the person to read; never requested",
        ),
        (
            "HC-URL",
            "vector_trading_connectors/ssi/transport.py",
            "names wss://fc-tradehub.ssi.com.vn,",
            f"{_MONEY}; SSI's documented stream, kept as a constant that no code uses (the "
            "connector polls)",
        ),
    ),
    "execution/exec": (
        *_known_lines(
            _OLD_CI,
            ("HC-URL", ".github/workflows/check.yml", "names https://github.com,"),
            ("HC-URL", "scripts/check_head.sh", "names https://github"),
        ),
    ),
    "data/dex": (
        (
            "CON-FRAME",
            "tests/fixtures/check.json",
            "there is no tests/fixtures/check.json",
            "the source serves only the last 180 days (GeckoTerminal's public limit) and the core's "
            "fixture takes fixed dates, so any fixture would stop working within 180 days; "
            "tests/test_dex.py (test_the_source_writes_the_dataset_format) runs the same frame "
            "check, check_source, on dates relative to now; the core fixture needs relative dates",
        ),
    ),
    "data/vietnam-ssi": (
        (
            "MAN-ADJUSTED",
            "pyproject.toml",
            "[tool.vth] adjusted = true or false",
            "whether SSI iboard's chart history is adjusted for splits and dividends is not "
            "established, and declaring it either way unchecked would mislead; a maintainer "
            "checks it against the vendor and declares it (the contract step runs after that)",
        ),
    ),
}
#: Tests of a released version that reach outside the entry, into the repository it was
#: released from: (the files not run, the test names skipped, why). The rest of its tests run.
KNOWN_TESTS: Final = {
    "plugins/equitysi/yahoo-chart": (
        ("1.0.0/tests/manifest.test.js",),
        ("the plugin and its README say the stream is unofficial",),
        f"{_YAHOO}; these read vth-plugins' validate-manifest.js, validate-catalog.js and "
        "plugins/README.md, which did not move (the core checker's manifest step checks it)",
    ),
}
_TEST_TIMEOUT: Final = 600
#: The static rules of the core checker a native package passes before cargo fetches a crate or
#: anything is built (scripts/build_entry.py).
NATIVE_RULES: Final = ("NAT-LOCK", "NAT-DEPS", "HC-BUILDNET", "HC-NATIVE-NET")
_FETCH_TIMEOUT: Final = 900


@dataclass
class Result:
    entry: Entry
    failed: list[str]
    notes: list[str]


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for name in ("VT_HOME", "VT_ALPHAS_DIR", "VT_CONNECTORS"):
        env.pop(name, None)
    return env


def _known(entry: Entry, found: Finding) -> str | None:
    for rule_id, path, start, why in KNOWN.get(entry.path, ()):
        if (found.rule, found.path) == (rule_id, path) and found.message.startswith(start):
            return why
    return None


def _built_in(entry: Entry, folder: Path, market: str, static: bool, result: Result) -> None:
    """A built-in profile: the entry template with its one version and no ``profile.yaml``, and,
    unless ``static``, the core's own profile of that ``market_id`` through the core's loader and
    trading calendar (what the core checker's CON-PROFILE runs on a ``profile.yaml``)."""
    files = {
        p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()
    }
    try:
        entries.check_entry("profile", files, (BUILT_IN_VERSION,), built_in=True, base=entry.path)
    except ConfigError as exc:
        result.failed.append(Finding("entry.json", 0, "ENT-FILE", str(exc)).text())
    if static:
        return
    from vector_trading import _core
    from vector_trading.services.profiles import BUILTIN_DIR, parse_profile

    path = BUILTIN_DIR / f"{market}.yaml"
    try:
        profile = parse_profile(path.read_text(encoding="utf-8"))
        days = _core.TradingCalendar(profile).trading_days(*CALENDAR_WEEK)
    except Exception as exc:  # the core's loader names every problem in its message
        result.failed.append(f"CON-PROFILE built_in {market}: {type(exc).__name__}: {exc}"[:500])
        return
    if not days:
        week = " to ".join(CALENDAR_WEEK)
        result.failed.append(f"CON-PROFILE built_in {market}: has no trading day from {week}.")
        return
    result.notes.append(f"built in: the core's profile {market} (no profile.yaml in the entry).")


@contextmanager
def _importable(entry: Entry, folder: Path) -> Iterator[None]:
    """The core's contract step imports a package from ``<entry>/src``. Two legacy packages
    (broker/connectors, execution/exec) keep the flat layout of their old repositories, with the
    package at the folder's root, as pip installs it; moving their code is a change of the money
    path. For them the staged folder's root is importable while the core checker runs, as an
    install makes it, so the same rules judge the same code."""
    if not entry.legacy or (folder / "src").is_dir():
        yield
        return
    saved = list(sys.path)
    sys.path.insert(0, str(folder))
    try:
        yield
    finally:
        sys.path[:] = saved
        for name, module in list(sys.modules.items()):
            path = getattr(module, "__file__", None) or ""
            if path.startswith(str(folder) + os.sep):
                del sys.modules[name]


def _core(
    entry: Entry,
    folder: Path,
    static: bool,
    result: Result,
    steps: tuple[str | None, ...] = (None,),
    catalog: Path | None = None,
) -> None:
    try:
        with _importable(entry, folder):
            reports = [
                check.run(entry.type, folder, static=static, only=step, catalog=catalog)
                for step in steps
            ]
    except ConfigError as exc:
        result.failed.append(f"error: {exc}")
        return
    report = check.Report(tuple(f for r in reports for f in r.findings))
    separator = "." if entry.type in PACKAGES else "/"
    pending = f"{entry.owner}{separator}{entry.name}" in PENDING_ENTRIES
    for found in report.findings:
        why = _known(entry, found)
        if pending and found.rule == "ENT-FILE":
            result.notes.append(f"pending (PLG-31): {found.text()}")
        elif why is not None:
            result.notes.append(f"known ({why}): {found.text()}")
        elif rule(found.rule).level == "fail":
            result.failed.append(found.text())
        else:
            result.notes.append(f"warning: {found.text()}")


def _yanked(entry: Entry, folder: Path, catalog: Path | None) -> tuple[str, ...]:
    """The version folders of ``entry`` the catalog marks yanked (none when there is no catalog,
    or it cannot be read: the core checker reports that)."""
    if catalog is None:
        return ()
    try:
        return yanked_folders(entry.type, folder, (), catalog)
    except ConfigError:
        return ()


def _tests(entry: Entry, folder: Path, result: Result, yanked: tuple[str, ...] = ()) -> None:
    """The entry's own tests: pytest in `tests/` of a package; node's runner over every
    `*.test.js` of a plugin (`tests/` or a version's own `<version>/tests/`), but those of a
    yanked version."""
    if entry.type in PACKAGES and (folder / "tests").is_dir():
        command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    elif entry.type == "plugin" and any(folder.rglob("*.test.js")):
        command = ["node", "--test"]
        files: tuple[str, ...] = ()
        if entry.path in KNOWN_TESTS:
            files, names, why = KNOWN_TESTS[entry.path]
            for name in names:
                command.append(f"--test-skip-pattern=^{re.escape(name)}$")
            result.notes.append(f"known ({why}): not run: {', '.join([*files, *names])}")
        tests = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*.test.js"))
        kept = [p for p in tests if p not in files and p.split("/", 1)[0] not in yanked]
        if not kept:
            return
        if len(kept) < len(tests):
            command += kept
    else:
        return
    done = subprocess.run(
        command, cwd=folder, env=_env(), capture_output=True, text=True, timeout=_TEST_TIMEOUT
    )
    if done.returncode != 0:
        tail = (done.stdout + done.stderr).strip().splitlines()[-30:]
        result.failed.append(f"TESTS {' '.join(command[-4:])} failed:\n    " + "\n    ".join(tail))


def _worker(version: Path) -> bool:
    """Whether the manifest of a version folder says `runtime: worker` (Spec 41 section 8.8)."""
    try:
        manifest = json.loads((version / "vth-plugin.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(manifest, dict) and manifest.get("runtime") == "worker"


def _host(
    entry: Entry, folder: Path, shim: Path, result: Result, yanked: tuple[str, ...] = ()
) -> None:
    if not (HOST.parent / "node_modules" / "jsdom").is_dir():
        result.failed.append("error: the mock host needs jsdom: run `make install-js` first.")
        return
    versions = sorted(
        p for p in folder.iterdir() if (p / "vth-plugin.json").is_file() and p.name not in yanked
    )
    for version in versions:
        if _worker(version):
            continue  # no page: the core checker's contract step ran it in its worker mock host
        done = subprocess.run(
            ["node", str(HOST), "--dir", str(version), "--shim", str(shim)],
            capture_output=True,
            text=True,
            timeout=_TEST_TIMEOUT,
            env=_env(),
        )
        if done.returncode not in (0, 1):
            result.failed.append(f"error: the mock host stopped: {done.stderr.strip()[-500:]}")
            continue
        for line in done.stdout.splitlines():
            item = json.loads(line)
            found = Finding(item["path"], int(item["line"]), HOST_RULE, item["message"])
            why = _known(entry, found)
            if why is None:
                result.failed.append(found.text())
            else:
                result.notes.append(f"known ({why}): {found.text()}")


def cargo() -> str | None:
    """The cargo program: on PATH, else in ``$CARGO_HOME/bin`` (rustup's place)."""
    found = shutil.which("cargo")
    if found is None:
        home = Path(os.environ.get("CARGO_HOME") or Path.home() / ".cargo") / "bin" / "cargo"
        found = str(home) if home.is_file() else None
    return found


def native_static(entry: Entry, folder: Path) -> list[str]:
    """The failures of the core checker's static native rules in ``folder``."""
    found: list[str] = []
    for step in ("manifest", "hardcode"):
        try:
            report = check.run(entry.type, folder, static=True, only=step)
        except ConfigError as exc:
            return [str(exc)]
        found += [f.text() for f in report.failed if f.rule in NATIVE_RULES]
    return found


def _fetch_crates(entry: Entry, folder: Path, result: Result) -> None:
    """``cargo fetch --locked`` in every folder of ``folder`` with a ``Cargo.lock`` (the core
    checker builds offline); nothing when a static native rule fails (the core reports it) or
    cargo is missing (the core's NAT-BUILD says so)."""
    locks = sorted(p.parent for p in folder.rglob("Cargo.lock"))
    exe = cargo()
    if not locks or exe is None or native_static(entry, folder):
        return
    for where in locks:
        done = subprocess.run(
            [exe, "fetch", "--locked"], cwd=where, env=_env(), capture_output=True, text=True,
            stdin=subprocess.DEVNULL, timeout=_FETCH_TIMEOUT, check=False,
        )  # fmt: skip
        if done.returncode != 0:
            tail = (done.stdout + done.stderr).strip().splitlines()[-10:]
            where_text = where.relative_to(folder).as_posix()
            result.failed.append(
                f"cargo fetch --locked in {where_text} failed:\n    " + "\n    ".join(tail)
            )


def check_one(entry: Entry, root: Path, scratch: Path, static: bool) -> Result:
    """Every check of one entry; a template is checked in a copy under ``scratch``."""
    result = Result(entry, [], [])
    folder = stage(entry, root, scratch)
    catalog = root / CATALOG_PATH if (root / CATALOG_PATH).is_file() else None
    market = built_in(entry, root)
    if market is not None:
        _core(entry, folder, static, result, BUILT_IN_STEPS, catalog)
        _built_in(entry, folder, market, static, result)
        return result
    if not static:
        _fetch_crates(entry, folder, result)
    _core(entry, folder, static, result, catalog=catalog)
    yanked = _yanked(entry, folder, catalog)
    if yanked:
        result.notes.append(f"yanked, not run: {', '.join(yanked)}.")
    if static:
        return result
    if entry.legacy:
        result.notes.append(
            f"a legacy package: its own gate (`make -C {entry.path} check`, in `make check-all` "
            "and CI) runs its lint, types and tests."
        )
        return result
    _tests(entry, folder, result, yanked)
    if entry.type == "plugin":
        shim = scratch / "vth-shim.js"
        shim.write_text(SHIM_SOURCE, encoding="utf-8")
        _host(entry, folder, shim, result, yanked)
    return result


def changed(root: Path, base: str) -> list[Entry]:
    """The entries a path changed since the merge base with ``base`` sits in (committed, staged,
    unstaged and untracked), and every template when a checker path changed."""
    head = git(root, "merge-base", base, "HEAD").stdout.decode().strip()
    paths = git(root, "diff", "--name-only", "--no-renames", "-z", head).stdout.decode().split("\0")
    others = (
        git(root, "ls-files", "--others", "--exclude-standard", "-z").stdout.decode().split("\0")
    )
    found: dict[str, Entry] = {}
    templates = False
    for path in filter(None, [*paths, *others]):
        templates = templates or path.startswith(CHECKER_PATHS)
        entry = locate(path)
        if entry is not None and (root / entry.path).is_dir():
            found[entry.path] = entry
    if templates:
        for entry in every_entry(root):
            if entry.template:
                found[entry.path] = entry
    return [found[k] for k in sorted(found)]


def _one(root: Path, type_: str, path: str) -> Entry:
    folder = (root / path).resolve()
    if not folder.is_dir():
        raise ConfigError(f"--entry {path} is not a folder.")
    entry = locate(folder.relative_to(root).as_posix()) if folder.is_relative_to(root) else None
    if entry is None or (root / entry.path).resolve() != folder:
        raise ConfigError(
            f"--entry {path} is not an entry folder: <{'|'.join(TOP.values())}>/... "
            "or _template/<type>."
        )
    if entry.type != type_:
        raise ConfigError(f"--entry {path} is a {entry.type} entry, not {type_}.")
    return entry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--entry", help="One entry folder (with --type).")
    which.add_argument("--changed", metavar="BASE", help="Every entry changed since BASE.")
    which.add_argument("--all", action="store_true", help="Every entry and every template.")
    parser.add_argument("--type", choices=tuple(TOP), dest="type_")
    parser.add_argument("--static", action="store_true", help="Run no author code.")
    parser.add_argument("--repo", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    root: Path = args.repo.resolve()
    try:
        if args.entry is not None:
            if args.type_ is None:
                raise ConfigError("--entry needs --type.")
            targets = [_one(root, args.type_, args.entry)]
        elif args.changed is not None:
            targets = changed(root, args.changed)
        else:
            targets = every_entry(root)
    except ConfigError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    if shutil.which("node") is None and not args.static:
        sys.stderr.write("error: the plugin checks need node (22.22 or later) on PATH.\n")
        return 2
    failures = 0
    with tempfile.TemporaryDirectory(prefix="vth-community-check-") as scratch:
        for entry in targets:
            result = check_one(entry, root, Path(scratch), args.static)
            state = "FAIL" if result.failed else "ok"
            sys.stdout.write(f"{state:4} {entry.path} ({entry.type})\n")
            for line in [*result.failed, *result.notes]:
                sys.stdout.write(f"     {line}\n")
            failures += bool(result.failed)
    if not targets:
        sys.stdout.write("No entry changed.\n")
    sys.stdout.write(f"{len(targets)} checked, {failures} failed.\n")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
