"""Check entries the way `vth plugins install` will judge them: `make check` runs this.

    python scripts/check_entry.py --type dataset --entry dataset/<owner>/<name>   # one entry
    python scripts/check_entry.py --changed origin/main                          # what a PR touches
    python scripts/check_entry.py --all                                          # every entry

For each entry it runs the core checker (`python -m vector_trading.extensions.check`: the listing,
the manifest, a released version that changed, the Python-only rule, the syntax, the contract,
hard-coded hosts and secrets), then, unless `--static`, the entry's own tests (pytest for a
package, `node --test` for a page) and, for a page, its `src/` in the mock host
(scripts/js-host/host.mjs, jsdom, offline; a worker has no page: the core checker runs it in its own
worker mock host). A template (`_template/<kind>`) is checked as the entry of its example identity,
where the placeholder rule does not apply; an entry made from it fails that rule until every
placeholder is replaced.

Then the core's logic check (`python -m vector_trading.extensions.logic`, Spec 43 section 5) judges
an entry of a kind that has rules (a connector, an execution algorithm, a market profile, a chat
harness): it must keep every rule of the kind. A broken rule fails the entry and is named; so does a
rule that is not proved, because the check could not run. A number of a profile that no rule covers
is told as "not claimed" and fails nothing. Only `--static`, which runs no code, prints "not proved"
and leaves the exit code to the other checks. Templates are not judged. A rule that a released entry
is known to break is a mark in `scripts/logic_known.json`, a file only the maintainers change: the
entry, its version, the rule, the link of the issue and the git tree hash of the entry's `src/`. It
counts for a broken rule only, never for one that is not proved, and only while that hash is the
same.

A private folder `_<name>` of an entry that is a copy of `shared/<name>` must equal it byte for byte
(`scripts/vendor.py`); a file that differs, is missing or is extra fails the entry and is named.

A version is a release: when `index.json` lists the version the manifest states, the code must equal
the listed commit, which is read from this clone (it needs the full history). With `--repository
DIR` the entry is the root of a plugin's own repository, `DIR`: its releases are the tags
`v<version>` there, and no catalog is read.

The legacy packages (vector_trading_connectors, equitysi.iceberg, vth_data_*) are judged by the core
checker like any entry; their tests run in their own gate (`make check-legacy`, which `make
check-all` runs).
What the core still finds in them and no change of theirs can fix is a named exception in
`KNOWN`, with its reason. An exception for a copy of `shared/` names the exact host, link or line
(`KNOWN_EXACT`), and one whose finding is gone fails the entry. Every entry is checked as git
publishes it: a copy of the files git tracks or would track (caches and `*.egg-info` are ignored
files).

Exit 0 when every check passed, 1 when one did not, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from entries import (
    KINDS,
    ROOT,
    Entry,
    built_in,
    every_entry,
    git,
    is_package,
    kind_of,
    locate,
    published,
    stage,
    version_of,
)
from vendor import SHARED, copies, copies_in

from vector_trading.errors import ConfigError
from vector_trading.extensions import check
from vector_trading.extensions.contracts import CATALOG_PATH, FORMER_KINDS
from vector_trading.extensions.logic.__main__ import KINDS as LOGIC_KINDS
from vector_trading.extensions.rules import Finding, rule
from vector_trading.services.js_plugins import SHIM_SOURCE

HOST: Final = ROOT / "scripts" / "js-host" / "host.mjs"
#: The rule id of a mock-host finding: the core's CON-PLUGIN, whose static part (the setStatus
#: calls in the code) the core checker runs; the mock host runs the page.
HOST_RULE: Final = "CON-PLUGIN"
#: The start of a finding about a copy of the shared code (scripts/vendor.py).
SHARED_RULE: Final = "SHARED"
#: Paths whose change re-checks every template: the templates are the checker's own fixtures.
CHECKER_PATHS: Final = ("_template/", "scripts/", "mk/", "CORE_REVISION", "Makefile")
#: The named exceptions: findings of the core checker that no change of the entry may fix now,
#: each a note, not a failure, with its reason. A line is (rule, file, start of the message, why);
#: a file is named from the entry's folder. They live here, in a file only the maintainers change,
#: never in an entry. Remove a line once the entry or the core rule is fixed: `make check` then
#: fails if the finding comes back.
#: The money-path package: its files change only with their own replay tests and a maintainer's
#: review (AGENTS.md), which this check does not replace.
_MONEY: Final = "a money-path package, changed only with its replay tests and a maintainer's review"
_OLD_CI: Final = (
    f"{_MONEY}; the old repository's own CI file, kept so its history reads through (README); "
    "GitHub runs only this repository's root workflows, and it reaches nothing at check time"
)
_TEST_VALUE: Final = f"{_MONEY}; a value of a test beside the code, never requested"


def _known_lines(why: str, *items: tuple[str, str, str]) -> tuple[tuple[str, str, str, str], ...]:
    return tuple((rule_id, path, start, why) for rule_id, path, start in items)


#: The legacy package with an id of its own (`entry.legacy` names the other six). Its suite reads
#: the installed package, which `make install-iceberg` makes, and the core refuses a copy of its
#: code that lies beside an installed one.
OWN_GATE: Final = ("execution/equitysi/iceberg",)

KNOWN: Final = {
    "connector/equitysi/connectors": (
        *_known_lines(
            _OLD_CI,
            ("HC-URL", ".github/workflows/check.yml", "names https://github.com,"),
        ),
        *_known_lines(
            _TEST_VALUE,
            (
                "HC-URL",
                "src/vector_trading_connectors/binance/test_binance.py",
                "names https://not-a-declared-host.invalid,",
            ),
            (
                "HC-URL",
                "src/vector_trading_connectors/dnse/test_dnse.py",
                "names https://not-a-declared-host.invalid,",
            ),
            (
                "HC-URL",
                "src/vector_trading_connectors/okx/test_okx.py",
                "names https://www.okx.com,",
            ),
            (
                "HC-URL",
                "src/vector_trading_connectors/bybit/test_bybit.py",
                "names api-demo.bybit.com,",
            ),
            (
                "HC-URL",
                "src/vector_trading_connectors/bybit/test_bybit.py",
                "names https://api-demo.bybit.com,",
            ),
            (
                "HC-URL",
                "src/vector_trading_connectors/bybit/test_bybit.py",
                "names https://api-testnet.bybit.com,",
            ),
            (
                "HC-URL",
                "src/vector_trading_connectors/bybit/test_bybit.py",
                "names https://api.bytick.com,",
            ),
            (
                "HC-URL",
                "src/vector_trading_connectors/bybit/test_bybit.py",
                "names https://api.bybit.com.example.invalid,",
            ),
            (
                "HC-URL",
                "src/vector_trading_connectors/bybit/test_bybit.py",
                "names https://example.invalid,",
            ),
        ),
        *_known_lines(
            f"{_MONEY}; the test's fake secret PLACEHOLDER-SECRET, not a credential",
            (
                "SEC-ASSIGN",
                "src/vector_trading_connectors/binance/test_binance.py",
                "a secret assigned a literal PLAC",
            ),
            (
                "SEC-ASSIGN",
                "src/vector_trading_connectors/dnse/test_dnse.py",
                "a secret assigned a literal PLAC",
            ),
            (
                "SEC-ASSIGN",
                "src/vector_trading_connectors/okx/test_okx.py",
                "a secret assigned a literal PLAC",
            ),
        ),
        (
            "SEC-URL",
            "src/vector_trading_connectors/binance/test_binance.py",
            "a secret in a URL query 7f18",
            f"{_MONEY}; the HMAC signature the test expects of the fake secret "
            "PLACEHOLDER-SECRET, not a credential",
        ),
        (
            "HC-URL",
            "src/vector_trading_connectors/bybit/live.py",
            "names https://www.bybit.com,",
            f"{_MONEY}; a link in a field's help text, where a person creates a key; the "
            "connector never requests it",
        ),
        (
            "HC-URL",
            "src/vector_trading_connectors/ssi/transport.py",
            "names https://guide.ssi.com.vn,",
            f"{_MONEY}; a link in an error message for the person to read; never requested",
        ),
        (
            "HC-URL",
            "src/vector_trading_connectors/ssi/transport.py",
            "names wss://fc-tradehub.ssi.com.vn,",
            f"{_MONEY}; SSI's documented stream, kept as a constant that no code uses (the "
            "connector polls)",
        ),
    ),
    "dataset/equitysi/dex": (
        (
            "CON-FRAME",
            "tests/fixtures/check.json",
            "there is no tests/fixtures/check.json",
            "the source serves only the last 180 days (GeckoTerminal's public limit) and the "
            "core's fixture takes fixed dates, so any fixture would stop working within 180 days; "
            "tests/test_dex.py (test_the_source_writes_the_dataset_format) runs the same frame "
            "check, check_source, on dates relative to now; the core fixture needs relative dates",
        ),
    ),
    "dataset/equitysi/vietnam-ssi": (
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


@dataclass(frozen=True)
class Exact:
    """One finding that is a named exception: the rule, the file, and the whole of ``what`` it is
    about, a host or a link as the finding names it, or for a ``SEC-*`` rule the line of the file.
    It covers one finding; a second one, another host or another line is a failure, and so is an
    exception whose finding is gone."""

    rule: str
    path: str
    what: str
    why: str

    def covers(self, found: Finding, folder: Path) -> bool:
        if (found.rule, found.path) != (self.rule, self.path):
            return False
        if self.rule.startswith("SEC-"):
            lines = (folder / found.path).read_text(encoding="utf-8").splitlines()
            return 0 < found.line <= len(lines) and lines[found.line - 1].strip() == self.what
        return found.message == f"names {self.what}, a host the manifest does not declare."


#: The four demo connectors (FINAL-5503): text that moved from the core with only its imports changed.
_MOVED: Final = "money-path code moved from the core, where only imports may change"
_HOST_TABLE: Final = (
    f"{_MOVED}; the venue's complete host table (Spec 34 C14), which the class reads to refuse the "
    "LIVE hosts: its base URL and the core's client both allow the demo host only"
)
_HELP_LINK: Final = f"{_MOVED}; a link or a host name in a text for the person; never requested"
_DOC_LINK: Final = f"{_MOVED}; a link to the venue's documentation; never requested"

_LIVE: Final = "src/vector_trading_connectors/"
_BEFORE: Final = f"tests/fixtures/connectors-0.1.2/{_LIVE}"
_DEMO_HOST: Final = (
    f"{_MOVED}; the venue's complete host table (Spec 34 C14): a live connector serves LIVE only, and "
    "the core's client allows its LIVE hosts only"
)
_SAVED: Final = (
    f"{_MOVED}; a saved request of the test-money connector, which only the tests of `shared/` read; "
    "never requested"
)
_RELEASED: Final = "a file of release 0.1.2, kept for the update test; never requested"


def _exact(
    package: str, *items: tuple[str, str, str, str], owner: str = "equitysi"
) -> tuple[Exact, ...]:
    home = f"src/vth/community_{owner}/{package}/"
    return tuple(Exact(rule_id, home + path, what, why) for rule_id, path, what, why in items)


KNOWN_EXACT: Final = {
    "connector/equitysi/binance-demo": _exact(
        "binance_demo",
        ("HC-URL", "_binance/wire.py", "api.binance.com", _HOST_TABLE),
        ("HC-URL", "_binance/wire.py", "api-gcp.binance.com", _HOST_TABLE),
        ("HC-URL", "_binance/wire.py", "api1.binance.com", _HOST_TABLE),
        ("HC-URL", "_binance/wire.py", "api2.binance.com", _HOST_TABLE),
        ("HC-URL", "_binance/wire.py", "api3.binance.com", _HOST_TABLE),
        ("HC-URL", "_binance/wire.py", "api4.binance.com", _HOST_TABLE),
        ("HC-URL", "_binance/wire.py", "https://demo.binance.com", _HELP_LINK),
        ("HC-URL", "_binance/wire.py", "https://testnet.binance.vision.", _HELP_LINK),
        (
            "SEC-URL",
            "_binance/base.py",
            'query = f"{query}&signature={sign(self._secret, query)}"',
            f"{_MOVED}; the code that puts the signature on a request, which holds no value",
        ),
    ),
    "connector/equitysi/bybit-sandbox": _exact(
        "bybit_sandbox",
        ("HC-URL", "_bybit/wire.py", "api.bybit.com", _HOST_TABLE),
        ("HC-URL", "__init__.py", "https://api-demo.bybit.com.", _HELP_LINK),
        ("HC-URL", "__init__.py", "https://www.bybit.com", _HELP_LINK),
        ("HC-URL", "__init__.py", "https://api.bybit.com", _HELP_LINK),
        *(
            ("HC-URL", f"_bybit/fixtures/{name}.json", "https://bybit-exchange.github.io", _DOC_LINK)
            for name in (
                "cancel_order", "errors", "executions", "instruments", "open_orders",
                "place_order", "tickers", "time", "wallet_balance",
            )
        ),
        (
            "SEC-ENTROPY",
            "_bybit/NOTES.md",
            "`bybit-sandbox-main-1796774400-BTCUSDT-1` (39) goes as `_main-1796774400-BTCUSDT-1` (26);",
            f"{_MOVED}; an example of an order id in the notes, not a credential",
        ),
    ),
    "connector/equitysi/dnse-sandbox": _exact(
        "dnse_sandbox",
        ("HC-URL", "_dnse/wire.py", "openapi.dnse.com.vn", _HOST_TABLE),
        (
            "SEC-ASSIGN",
            "_dnse/testing.py",
            'TOKEN = "TOKEN-PLACEHOLDER-NOT-A-SECRET"',
            f"{_MOVED}; the made-up token of the stand-in venue",
        ),
        (
            "SEC-ASSIGN",
            "_dnse/wire.py",
            'TRADING_TOKEN = "trading_token"  # noqa: S105 - a context name',
            f"{_MOVED}; the name of a kind of request, not a token",
        ),
    ),
    "connector/equitysi/okx-sandbox": _exact(
        "okx_sandbox",
        ("HC-URL", "_okx/wire.py", "https://www.okx.com", _DOC_LINK),
    ),
    # A plugin with a repository of its own, which holds a copy of `shared/dnse/` (FINAL-5521).
    "connector/kimnt93/dnse-lightspeed-api-v2": _exact(
        "dnse_lightspeed_api_v2",
        (
            "SEC-ASSIGN",
            "_dnse/testing.py",
            'TOKEN = "TOKEN-PLACEHOLDER-NOT-A-SECRET"',
            f"{_MOVED}; the made-up token of the stand-in venue",
        ),
        (
            "SEC-ASSIGN",
            "_dnse/wire.py",
            'TRADING_TOKEN = "trading_token"  # noqa: S105 - a context name',
            f"{_MOVED}; the name of a kind of request, not a token",
        ),
        owner="kimnt93",
    ),
    # The live connectors (FINAL-5504): the copies of `shared/` below `src/`, and the 0.1.2 release
    # that the update test starts from. `requests.json` names its host once for each saved request.
    "connector/equitysi/connectors": tuple(
        Exact(rule_id, path, what, why)
        for home, count, rule_id, name, what, why in (
            (_LIVE, 1, "HC-URL", "_binance/wire.py", "demo-api.binance.com", _DEMO_HOST),
            (_LIVE, 1, "HC-URL", "_binance/wire.py", "https://demo.binance.com", _HELP_LINK),
            (_LIVE, 1, "HC-URL", "_binance/wire.py", "https://testnet.binance.vision.", _HELP_LINK),
            (_LIVE, 95, "HC-URL", "_binance/fixtures/requests.json", "https://demo-api.binance.com", _SAVED),
            (_LIVE, 95, "HC-URL", "_binance/fixtures/requests.json", "https://testnet.binance.vision", _SAVED),
            (_LIVE, 1, "HC-URL", "_bybit/wire.py", "api-demo.bybit.com", _DEMO_HOST),
            (_LIVE, 77, "HC-URL", "_bybit/fixtures/requests.json", "https://api-demo.bybit.com", _SAVED),
            *(
                (_LIVE, 1, "HC-URL", f"_bybit/fixtures/{name}.json", "https://bybit-exchange.github.io", _DOC_LINK)
                for name in (
                    "cancel_order", "errors", "executions", "instruments", "open_orders",
                    "place_order", "tickers", "time", "wallet_balance",
                )
            ),
            (_LIVE, 1, "HC-URL", "_dnse/wire.py", "sb-openapi.dnse.com.vn", _DEMO_HOST),
            (_LIVE, 114, "HC-URL", "_dnse/fixtures/requests.json", "https://sb-openapi.dnse.com.vn", _SAVED),
            (_LIVE, 1, "HC-URL", "_okx/wire.py", "https://www.okx.com", _DOC_LINK),
            (
                _LIVE, 1, "SEC-URL", "_binance/base.py",
                'query = f"{query}&signature={sign(self._secret, query)}"',
                f"{_MOVED}; the code that puts the signature on a request, which holds no value",
            ),
            (
                _LIVE, 1, "SEC-ENTROPY", "_bybit/NOTES.md",
                "`bybit-sandbox-main-1796774400-BTCUSDT-1` (39) goes as `_main-1796774400-BTCUSDT-1` (26);",
                f"{_MOVED}; an example of an order id in the notes, not a credential",
            ),
            (
                _LIVE, 1, "SEC-ASSIGN", "_dnse/testing.py",
                'TOKEN = "TOKEN-PLACEHOLDER-NOT-A-SECRET"',
                f"{_MOVED}; the made-up token of the stand-in venue",
            ),
            (
                _LIVE, 1, "SEC-ASSIGN", "_dnse/wire.py",
                'TRADING_TOKEN = "trading_token"  # noqa: S105 - a context name',
                f"{_MOVED}; the name of a kind of request, not a token",
            ),
            (_BEFORE, 1, "HC-URL", "bybit/live.py", "https://www.bybit.com", _RELEASED),
            (_BEFORE, 1, "HC-URL", "ssi/transport.py", "wss://fc-tradehub.ssi.com.vn", _RELEASED),
            (_BEFORE, 1, "HC-URL", "ssi/transport.py", "https://guide.ssi.com.vn", _RELEASED),
        )
        for path in [home + name] * count
    ),
}  # fmt: skip
_TEST_TIMEOUT: Final = 600

#: The marks of the known broken rules (see ``Mark``).
LOGIC_KNOWN: Final = ROOT / "scripts" / "logic_known.json"
#: The logic check without its arguments; `-P` keeps the current folder off the import path.
LOGIC: Final = (sys.executable, "-P", "-m", "vector_trading.extensions.logic")
#: Seconds for the logic check of one entry, and for its clean-up once it was interrupted.
LOGIC_TIMEOUT: Final = 600
_LOGIC_GRACE: Final = 10
#: The last line of the logic check (Spec 43 section 5.4): the rules by their state.
_VERDICT: Final = re.compile(
    r"holds: (?P<holds>.+); broken: (?P<broken>.+); not proved: (?P<unproved>.+) \(.+\)"
)
#: A line about a number that no rule covers yet: neither broken nor unproved (section 5.7).
_NOT_CLAIMED: Final = re.compile(r"PKG-[A-Z]+-R\d+ \S+:\d+ not claimed: ")


@dataclass
class Result:
    entry: Entry
    failed: list[str]
    notes: list[str]
    #: The entry's kind has logic rules and its code was not run, so nothing is known of them.
    unproved: bool = False


@dataclass(frozen=True)
class Mark:
    """A rule that an entry is known to break: one object of ``scripts/logic_known.json``. It holds
    for the code whose git tree is ``tree`` and for no other."""

    entry: str
    version: str
    rule: str
    issue: str
    tree: str


#: What each field of a mark looks like.
_MARK: Final = {
    "entry": r"[a-z]+/[^/\s]+/[^/\s]+",
    "version": r"\d+\.\d+\.\d+",
    "rule": r"PKG-[A-Z]+-R\d+",
    "issue": r"https://github\.com/EquitySI/(vth|vth-community)/issues/\d+",
    "tree": r"[0-9a-f]{40}",
}


def read_marks(path: Path = LOGIC_KNOWN) -> tuple[Mark, ...]:
    """The marks in ``path``; a file that is missing or says anything else is an error."""
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"{path.name} cannot be read: {exc}") from exc
    if not isinstance(items, list):
        raise ConfigError(f"{path.name} must be a list of marks.")
    for item in items:
        if not isinstance(item, dict) or item.keys() != _MARK.keys():
            raise ConfigError(f"{path.name}: a mark has the fields {', '.join(_MARK)}: {item}")
        for name, form in _MARK.items():
            if not isinstance(item[name], str) or not re.fullmatch(form, item[name]):
                raise ConfigError(f"{path.name}: {name} {item[name]!r} does not match {form}")
    return tuple(Mark(**item) for item in items)


@dataclass(frozen=True)
class Clone:
    """The clone whose releases an entry is compared with, and the entry's folder in it; both
    ``None`` when there is none."""

    root: Path | None
    place: str | None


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


def _known_exact(found: Finding, folder: Path, left: list[Exact]) -> str | None:
    """Why ``found`` is an exact exception, which is taken off ``left``: it covers one finding."""
    for line in left:
        if line.covers(found, folder):
            left.remove(line)
            return line.why
    return None


def _core(
    entry: Entry, folder: Path, static: bool, result: Result, catalog: Path | None, clone: Clone
) -> bool:
    """The core checker over the copy ``folder``; whether the entry may run (its version is not
    yanked and the checker could read it)."""
    try:
        report = check.run(
            entry.kind, folder, static=static, catalog=catalog, repository=clone.root,
            place=clone.place,
        )  # fmt: skip
    except ConfigError as exc:
        result.failed.append(f"error: {exc}")
        return False
    exact = list(KNOWN_EXACT.get(entry.path, ()))
    for found in report.findings:
        why = _known_exact(found, folder, exact) or _known(entry, found)
        if why is not None:
            result.notes.append(f"known ({why}): {found.text()}")
        elif rule(found.rule).level == "fail":
            result.failed.append(found.text())
        else:
            result.notes.append(f"warning: {found.text()}")
    if not report.skipped:
        result.failed += [
            f"KNOWN {line.rule} {line.path} {line.what}: nothing is found there any more; remove "
            "the line from KNOWN_EXACT."
            for line in exact
        ]
    if report.skipped:
        result.notes.append(
            f"yanked, only the secret scan read it, not run: {', '.join(report.skipped)}."
        )
    elif report.not_compared is not None:
        result.notes.append(f"not compared with a release: {report.not_compared}.")
    return not report.skipped


def code_tree(folder: Path, scratch: Path) -> str:
    """The git tree hash of ``folder``: what ``git rev-parse <commit>:<path>`` prints once these
    files are committed. The objects go to a store of their own under ``scratch``."""
    with tempfile.TemporaryDirectory(prefix="tree-", dir=scratch) as store:
        git(scratch, "init", "-q", "--bare", store)
        here = (f"--git-dir={store}", f"--work-tree={folder}")
        git(folder, *here, "add", "--all", "--force", ".")
        return git(folder, *here, "write-tree").stdout.decode().strip()


def _logic_run(entry: Entry, folder: Path) -> tuple[int | None, str, str]:
    """The exit code (``None`` after ``LOGIC_TIMEOUT``) and the two outputs of the logic check. An
    interrupt, unlike a kill, lets it end the process that runs the entry's code."""
    with subprocess.Popen(
        [*LOGIC, "--type", entry.kind, "--entry", str(folder)],
        env=_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    ) as process:  # fmt: skip
        try:
            out, err = process.communicate(timeout=LOGIC_TIMEOUT)
            return process.returncode, out, err
        except subprocess.TimeoutExpired:
            process.send_signal(signal.SIGINT)
            try:
                process.communicate(timeout=_LOGIC_GRACE)
            except subprocess.TimeoutExpired:
                process.kill()
            return None, "", ""


def _logic(
    entry: Entry, root: Path, scratch: Path, marks: tuple[Mark, ...], result: Result
) -> None:
    """The core's logic check over a copy of its own, since the core checker ran the entry's code
    in the other one. Only a run that says every rule holds, or whose broken rules all have a mark
    for this code, passes."""
    folder = stage(entry, root, scratch / "logic")
    version = version_of(entry, root)
    ours = [mark for mark in marks if (mark.entry, mark.version) == (entry.path, version)]
    tree = code_tree(folder / "src", scratch) if ours else None
    code, out, err = _logic_run(entry, folder)
    if code is None:
        result.failed.append(f"logic not proved: no result within {LOGIC_TIMEOUT} s.")
        return
    lines = out.replace(f"{folder}{os.sep}", "").splitlines()
    verdict = _VERDICT.fullmatch(lines[-1]) if lines else None
    if code not in (0, 1, 2) or verdict is None:
        said = (err or out).strip()[-500:]
        result.failed.append(f"logic not proved: the check stopped with exit {code}: {said}")
        return
    broken = [] if verdict["broken"] == "none" else verdict["broken"].split(", ")
    # A rule that one algorithm breaks and another leaves unproved is "broken" in the verdict only.
    unproved = verdict["unproved"] != "none" or any(" not proved: " in line for line in lines[:-1])
    ours = [mark for mark in ours if mark.rule in broken]
    known = {mark.rule: mark for mark in ours if mark.tree == tree}
    # Exit 0 with nothing broken, or exit 1 with nothing broken but what a mark names.
    passes = code == bool(broken) and not unproved and known.keys() >= {*broken}
    told = result.notes if passes else result.failed
    for line in lines[:-1]:
        mark = known.get(line.split(" ", 1)[0])
        if _NOT_CLAIMED.match(line):
            result.notes.append(line)
        elif mark is None or " not proved: " in line:
            told.append(line)
        else:
            result.notes.append(f"Broken (known: {mark.issue}): {line}")
    told.append(f"logic {lines[-1]}")
    for mark in ours:
        if mark.tree != tree:
            told.append(f"the mark {mark.issue} is for other code: tree {mark.tree}, not {tree}.")


def _run_tests(command: list[str], folder: Path, result: Result) -> None:
    done = subprocess.run(
        command, cwd=folder, env=_env(), capture_output=True, text=True, timeout=_TEST_TIMEOUT
    )
    lines = (done.stdout + done.stderr).strip().splitlines()
    if done.returncode != 0:
        result.failed.append(
            f"TESTS {' '.join(command[-4:])} failed:\n    " + "\n    ".join(lines[-30:])
        )
    elif lines:
        summary = next((line for line in reversed(lines) if "pass" in line), lines[-1])
        result.notes.append(f"tests {summary.strip('=ℹ ')}")


def _worker(source: Path) -> bool:
    """Whether the manifest in a page's ``src/`` says `runtime: worker` (Spec 41 section 8.8)."""
    try:
        manifest = json.loads((source / "vth-plugin.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(manifest, dict) and manifest.get("runtime") == "worker"


def _host(entry: Entry, folder: Path, shim: Path, result: Result) -> None:
    """The page of ``folder`` in the mock host; not a worker, which has no page (the core checker's
    contract step ran it), nor a page without a manifest (the core checker reported it)."""
    if not (HOST.parent / "node_modules" / "jsdom").is_dir():
        result.failed.append("error: the mock host needs jsdom: run `make install-js` first.")
        return
    source = folder / "src"
    if not (source / "vth-plugin.json").is_file() or _worker(source):
        return
    done = subprocess.run(
        ["node", str(HOST), "--dir", str(source), "--shim", str(shim)],
        capture_output=True,
        text=True,
        timeout=_TEST_TIMEOUT,
        env=_env(),
    )
    if done.returncode not in (0, 1):
        result.failed.append(f"error: the mock host stopped: {done.stderr.strip()[-500:]}")
        return
    for line in done.stdout.splitlines():
        item = json.loads(line)
        finding = Finding(item["path"], int(item["line"]), HOST_RULE, item["message"])
        why = _known(entry, finding)
        if why is None:
            result.failed.append(finding.text())
        else:
            result.notes.append(f"known ({why}): {finding.text()}")


def _clone(entry: Entry, root: Path, repository: Path | None) -> Clone:
    """Where the releases of ``entry`` are: the plugin's own ``repository``, else ``root`` when it
    is the top of a git clone. A template is never released."""
    if repository is not None:
        return Clone(repository, "")
    if entry.template or published(root, entry.path) is None:
        return Clone(None, None)
    return Clone(root, entry.path)


def check_one(
    entry: Entry,
    root: Path,
    scratch: Path,
    static: bool,
    repository: Path | None = None,
    marks: tuple[Mark, ...] = (),
) -> Result:
    """Every check of one entry; it is checked in a copy under ``scratch``."""
    result = Result(entry, [], [])
    listed = repository is None and (root / CATALOG_PATH).is_file()
    catalog = root / CATALOG_PATH if listed else None
    folder = stage(entry, root, scratch)
    result.failed += [
        f"{SHARED_RULE} {line}; change {SHARED}/, then run `make vendor`."
        for copy in copies_in(folder, root, entry.path)
        for line in copy.differences()
    ]
    runs = _core(entry, folder, static, result, catalog, _clone(entry, root, repository))
    market = built_in(entry, root)
    if market is not None:
        result.notes.append(
            f"built in: the core's profile {market} (no profile.yaml in the entry)."
        )
    judged = entry.kind in LOGIC_KINDS and not entry.template
    if entry.template:
        result.notes.append("logic: templates are not judged.")
    elif not judged:
        article = "an" if entry.kind[0] in "aeiou" else "a"
        result.notes.append(f"logic: the core has no rules for {article} {entry.kind}.")
    if static or not runs:
        if judged:
            result.unproved = True
            why = "--static runs no code" if static else "the entry's code was not run"
            result.notes.append(f"logic not proved: {why}.")
        return result
    if judged:
        _logic(entry, root, scratch, marks, result)
    if entry.legacy is not None or entry.path in OWN_GATE:
        result.notes.append(
            "a legacy package: its own gate (`make check-legacy`, in `make check-all`) runs its "
            "lint, types and tests."
        )
    elif is_package(entry, root):
        if (folder / "tests").is_dir():
            command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
            _run_tests(command, folder, result)
    elif entry.kind == "page":
        if any(folder.rglob("*.test.js")):
            _run_tests(["node", "--test"], folder, result)
        shim = scratch / "vth-shim.js"
        shim.write_text(SHIM_SOURCE, encoding="utf-8")
        _host(entry, folder, shim, result)
    return result


def changed(root: Path, base: str) -> list[Entry]:
    """The entries a path changed since the merge base with ``base`` sits in (committed, staged,
    unstaged and untracked), those that hold a copy of a shared folder that changed, and every
    template when a checker path changed."""
    head = git(root, "merge-base", base, "HEAD").stdout.decode().strip()
    paths = git(root, "diff", "--name-only", "--no-renames", "-z", head).stdout.decode().split("\0")
    others = (
        git(root, "ls-files", "--others", "--exclude-standard", "-z").stdout.decode().split("\0")
    )
    found: dict[str, Entry] = {}
    templates = False
    shared: set[str] = set()
    for path in filter(None, [*paths, *others]):
        if path.startswith(f"{SHARED}/"):
            shared.add(path.split("/")[1])
        templates = templates or path.startswith(CHECKER_PATHS)
        entry = locate(path)
        if entry is not None and (root / entry.path).is_dir():
            found[entry.path] = entry
    for copy in copies(root) if shared else ():
        entry = locate(copy.place)
        if entry is not None and copy.source.name in shared:
            found[entry.path] = entry
    if templates:
        for entry in every_entry(root):
            if entry.template:
                found[entry.path] = entry
    return [found[k] for k in sorted(found)]


def one(root: Path, type_: str, path: str) -> Entry:
    """The entry of ``--entry path``, which must be of the kind ``type_`` (or a former name)."""
    folder = (root / path).resolve()
    if not folder.is_dir():
        raise ConfigError(f"--entry {path} is not a folder.")
    entry = locate(folder.relative_to(root).as_posix()) if folder.is_relative_to(root) else None
    if entry is None or (root / entry.path).resolve() != folder:
        raise ConfigError(
            f"--entry {path} is not an entry folder: <{'|'.join(KINDS)}>/<owner>/<name> or "
            "_template/<kind>."
        )
    if entry.kind != kind_of(type_):
        raise ConfigError(f"--entry {path} is a {entry.kind} entry, not {type_}.")
    return entry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--entry", help="One entry folder (with --type).")
    which.add_argument("--changed", metavar="BASE", help="Every entry changed since BASE.")
    which.add_argument("--all", action="store_true", help="Every entry and every template.")
    parser.add_argument("--type", choices=(*KINDS, *FORMER_KINDS), dest="type_")
    parser.add_argument("--static", action="store_true", help="Run no author code.")
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument(
        "--repository", type=Path, metavar="DIR",
        help="With --entry: the plugin's own repository, whose tags are its releases.",
    )  # fmt: skip
    args = parser.parse_args(argv)
    if args.repository is not None and args.entry is None:
        parser.error("--repository needs --entry.")
    root: Path = args.repo.resolve()
    try:
        marks = read_marks()
        if args.entry is not None:
            if args.type_ is None:
                raise ConfigError("--entry needs --type.")
            targets = [one(root, args.type_, args.entry)]
        elif args.changed is not None:
            targets = changed(root, args.changed)
        else:
            targets = every_entry(root)
    except ConfigError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    if shutil.which("node") is None and not args.static:
        sys.stderr.write("error: the page checks need node (22.22 or later) on PATH.\n")
        return 2
    failures = unproved = 0
    with tempfile.TemporaryDirectory(prefix="vth-community-check-") as scratch:
        for entry in targets:
            result = check_one(entry, root, Path(scratch), args.static, args.repository, marks)
            state = "FAIL" if result.failed else "ok"
            but = ", its logic not proved" if result.unproved else ""
            sys.stdout.write(f"{state:4} {entry.path} ({entry.kind}){but}\n")
            for line in [*result.failed, *result.notes]:
                sys.stdout.write(f"     {line}\n")
            failures += bool(result.failed)
            unproved += result.unproved
    if not targets:
        sys.stdout.write("No entry changed.\n")
    but = f", the logic of {unproved} not proved" if unproved else ""
    sys.stdout.write(f"{len(targets)} checked, {failures} failed{but}.\n")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
