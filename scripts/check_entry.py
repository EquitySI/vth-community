"""Check entries the way `vth plugins install` will judge them: `make check` runs this.

    python scripts/check_entry.py --type data --entry data/<owner>.<slug>   # one entry
    python scripts/check_entry.py --changed origin/main                       # what a PR touches
    python scripts/check_entry.py --all                                       # every entry

For each entry it runs the core checker (`python -m vector_trading.extensions.check`: the entry
template, the manifest, the syntax, the contract, hard-coded hosts and secrets), then, unless
`--static`, the entry's own tests (pytest for a package, `node --test` for a plugin) and, for a
plugin, every version in the mock host (scripts/js-host/host.mjs, jsdom, offline). A template
(`_template/<type>`) is checked as the entry of its example identity, where the placeholder rule
does not apply; an entry made from it fails that rule until every placeholder is replaced.

The seven legacy packages (vth_connectors, vth_exec, vth_data_*) keep their own gate
(`make -C <folder> check`, `make check-all` runs it): the core checker does not judge them yet,
and this script says so. An entry in `PENDING_ENTRIES` may lack its entry files until PLG-31.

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
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from build_catalog import PENDING_ENTRIES, ROOT, git
from entries import PACKAGES, TOP, Entry, every_entry, locate, stage
from vector_trading.errors import ConfigError
from vector_trading.extensions import check
from vector_trading.extensions.rules import Finding, rule
from vector_trading.services.js_plugins import SHIM_SOURCE

HOST: Final = ROOT / "scripts" / "js-host" / "host.mjs"
#: The rule id of a mock-host finding (the core has no plugin render step yet).
HOST_RULE: Final = "CON-PLUGIN"
#: Paths whose change re-checks every template: the templates are the checker's own fixtures.
CHECKER_PATHS: Final = ("_template/", "scripts/", "mk/", "CORE_REVISION", "Makefile")
#: Findings a released version cannot fix, since its folder never changes: each is a note, not a
#: failure, and says why. A line is (rule, file, start of the message, why). Remove the lines of
#: an entry once its next version passes, and fix a false positive in the core's rule.
_YAHOO: Final = "yahoo-chart 1.0.0 is released (PLG-18 moved it unchanged)"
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


def _core(entry: Entry, folder: Path, static: bool, result: Result) -> None:
    try:
        report = check.run(entry.type, folder, static=static)
    except ConfigError as exc:
        result.failed.append(f"error: {exc}")
        return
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


def _tests(entry: Entry, folder: Path, result: Result) -> None:
    """The entry's own tests: pytest in `tests/` of a package; node's runner over every
    `*.test.js` of a plugin (`tests/` or a version's own `<version>/tests/`)."""
    if entry.type in PACKAGES and (folder / "tests").is_dir():
        command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    elif entry.type == "plugin" and any(folder.rglob("*.test.js")):
        command = ["node", "--test"]
        if entry.path in KNOWN_TESTS:
            files, names, why = KNOWN_TESTS[entry.path]
            for name in names:
                command.append(f"--test-skip-pattern=^{re.escape(name)}$")
            command += sorted(
                p.relative_to(folder).as_posix()
                for p in folder.rglob("*.test.js")
                if p.relative_to(folder).as_posix() not in files
            )
            result.notes.append(f"known ({why}): not run: {', '.join([*files, *names])}")
    else:
        return
    done = subprocess.run(
        command, cwd=folder, env=_env(), capture_output=True, text=True, timeout=_TEST_TIMEOUT
    )
    if done.returncode != 0:
        tail = (done.stdout + done.stderr).strip().splitlines()[-30:]
        result.failed.append(f"TESTS {' '.join(command[-4:])} failed:\n    " + "\n    ".join(tail))


def _host(entry: Entry, folder: Path, shim: Path, result: Result) -> None:
    if not (HOST.parent / "node_modules" / "jsdom").is_dir():
        result.failed.append("error: the mock host needs jsdom: run `make install-js` first.")
        return
    versions = sorted(p for p in folder.iterdir() if (p / "vth-plugin.json").is_file())
    for version in versions:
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


def check_one(entry: Entry, root: Path, scratch: Path, static: bool) -> Result:
    """Every check of one entry; a template is checked in a copy under ``scratch``."""
    result = Result(entry, [], [])
    if entry.legacy:
        result.notes.append(
            "a legacy package: its own gate (`make -C "
            f"{entry.path} check`) judges it; the core checker does not yet."
        )
        return result
    folder = stage(entry, root, scratch)
    _core(entry, folder, static, result)
    if static:
        return result
    _tests(entry, folder, result)
    if entry.type == "plugin":
        shim = scratch / "vth-shim.js"
        shim.write_text(SHIM_SOURCE, encoding="utf-8")
        _host(entry, folder, shim, result)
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
