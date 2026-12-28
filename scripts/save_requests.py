"""Check every request the demo connectors make against the saved ones (SPL-R1).

    python scripts/save_requests.py --check    # compare shared/<venue>/fixtures/requests.json

The saved files say what the core's own demo classes sent before the venue code left the core:
method, URL, headers and body of every request of one walk (`shared/kit/record.py`), and the digest
of the requests of 1,000 drawn orders. `--check` walks the classes of the demo connectors of this
repository (`CLASSES`) and compares. The clock and the nonces are fixed, the keys are made up, and
the venues are the recorded stand-ins of `shared/<venue>/testing.py`: nothing is sent, and nothing
of a venue is taken from the core.

The saved files are never written again: the classes that they were made from are gone.

Other classes are saved into a folder of their own:

    python scripts/save_requests.py --venue okx --class <module>:<Class> --out <folder>

writes `<folder>/<connector id>.json`, and compares it with `--check`; the class's own environment
is used.

Exit 0 when every file is written or equal, 1 when one differs, 2 when a class cannot be read or the
saved files would be written.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path
from typing import Any, Final

from entries import ROOT

sys.path.insert(0, str(ROOT))

from shared.kit.desk import DESKS  # noqa: E402
from shared.kit.record import SCHEMA, record  # noqa: E402

#: The demo connectors of each venue: the folder of the entry and `<module>:<class>` in its `src/`.
CLASSES: Final = {
    "binance": (
        ("binance-demo", "vth.community_equitysi.binance_demo.demo:BinanceDemo"),
        ("binance-demo", "vth.community_equitysi.binance_demo.sandbox:BinanceSandbox"),
    ),
    "bybit": (("bybit-sandbox", "vth.community_equitysi.bybit_sandbox:BybitSandbox"),),
    "dnse": (("dnse-sandbox", "vth.community_equitysi.dnse_sandbox:DnseSandbox"),),
    "okx": (("okx-sandbox", "vth.community_equitysi.okx_sandbox:OkxSandbox"),),
}


def load(name: str) -> type[Any]:
    module, _, attribute = name.partition(":")
    found: type[Any] = getattr(importlib.import_module(module), attribute)
    return found


def demos(venue: str) -> list[type[Any]]:
    """The demo classes of ``venue`` in this repository, as the saved walk has them."""
    from shared.kit.rules import as_it_was_saved

    found = []
    for entry, name in CLASSES[venue]:
        source = ROOT / "connector" / "equitysi" / entry / "src"
        if str(source) not in sys.path:
            sys.path.insert(0, str(source))
        found.append(as_it_was_saved(DESKS[venue], load(name)))
    return found


def saved(venue: str, classes: list[type[Any]]) -> str:
    """The text of one file: the walks of ``classes`` by connector id."""
    testing = importlib.import_module(f"shared.{venue}.testing")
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
        return {args.out / f"{cls.id}.json": saved(args.venue, [cls])}
    return {
        ROOT / "shared" / venue / "fixtures" / "requests.json": saved(venue, demos(venue))
        for venue in CLASSES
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
    if args.class_ is None and not args.check:
        parser.error("the saved files are never written again: use --check, or --class with --out.")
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
