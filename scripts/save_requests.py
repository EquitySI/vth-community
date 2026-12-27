"""Save or check every request the core's demo connector classes make (SPL-R1).

    python scripts/save_requests.py            # write shared/<venue>/fixtures/requests.json
    python scripts/save_requests.py --check    # compare the saved files with the core's classes

Before the venue code left the core, this wrote what each of its classes sends: method, URL, headers
and body of every request of one walk (`shared/kit/record.py`), and the digest of the requests of
1,000 drawn orders. The clock and the nonces are fixed, the keys are made up, and the venues are the
recorded stand-ins of the core: nothing is sent. The test of each plugin compares its own requests
with the saved file.

A saved file is not made again from the plugins: it says what the core did. `--check` needs a core
that still has the classes; when the core at CORE_REVISION has them no more it says so and exits 2.

Other classes are saved into a folder of their own:

    python scripts/save_requests.py --venue okx --class <module>:<Class> --out <folder>

writes or checks `<folder>/<connector id>.json`; the class's own environment is used, and the
stand-in is `shared/<venue>/testing.py`.

Exit 0 when every file is written or equal, 1 when one differs, 2 when a class cannot be read.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, Final

from entries import ROOT

sys.path.insert(0, str(ROOT))

from shared.kit.desk import DESKS  # noqa: E402
from shared.kit.record import SCHEMA, record  # noqa: E402

VENUES: Final = "vector_trading.connectors.venues"
#: The core's demo classes by venue, each `<module>:<class>` below the core's venues.
CLASSES: Final = {
    "binance": ("binance.demo:BinanceDemo", "binance.sandbox:BinanceSandbox"),
    "bybit": ("bybit.sandbox:BybitSandbox",),
    "dnse": ("dnse.sandbox:DnseSandbox",),
    "okx": ("okx.sandbox:OkxSandbox",),
}


def load(name: str) -> type[Any]:
    module, _, attribute = name.partition(":")
    found: type[Any] = getattr(importlib.import_module(module), attribute)
    return found


def saved(venue: str, classes: list[type[Any]], testing: ModuleType) -> str:
    """The text of one file: the walks of ``classes`` by connector id."""
    walks = {
        cls.id: record(DESKS[venue], cls, testing, cls.capabilities.environments[0])
        for cls in classes
    }
    document = {"schema": SCHEMA, "venue": venue, "connectors": walks}
    return json.dumps(document, ensure_ascii=True, indent=1) + "\n"


def wanted(args: argparse.Namespace) -> dict[Path, str]:
    """Each file and the text it must have."""
    if args.class_ is not None:
        cls = load(args.class_)
        testing = importlib.import_module(f"shared.{args.venue}.testing")
        return {args.out / f"{cls.id}.json": saved(args.venue, [cls], testing)}
    return {
        ROOT / "shared" / venue / "fixtures" / "requests.json": saved(
            venue,
            [load(f"{VENUES}.{name}") for name in names],
            importlib.import_module(f"{VENUES}.{venue}.testing"),
        )
        for venue, names in CLASSES.items()
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="Compare only; write nothing.")
    parser.add_argument("--venue", choices=sorted(DESKS), help="The venue of --class.")
    parser.add_argument("--class", dest="class_", metavar="MODULE:CLASS")
    parser.add_argument("--out", type=Path, help="The folder of the file of --class.")
    args = parser.parse_args(argv)
    if len({args.venue is None, args.class_ is None, args.out is None}) != 1:
        parser.error("--venue, --class and --out go together.")
    try:
        files = wanted(args)
    except (ImportError, AttributeError) as exc:
        sys.stderr.write(f"error: the class to read is not there: {exc}\n")
        return 2
    failed = False
    for path, text in files.items():
        shown = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        if not args.check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        same = path.is_file() and path.read_text(encoding="utf-8") == text
        failed = failed or not same
        sys.stdout.write(f"{'ok  ' if same else 'FAIL'} {shown}\n")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
