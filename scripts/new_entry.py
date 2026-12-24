"""Start an entry from its template: `make new TYPE=<kind> OWNER=<login> SLUG=<name>` runs this.

    python scripts/new_entry.py --type dataset --owner kimnt93 --slug my-feed

It copies `_template/<kind>` to the entry's folder `<kind>/<owner>/<name>/` and writes the new
identity everywhere the template's example identity (`your-login`, `my-<kind>`) stood: the folder
of the Python package, the distribution name, the entry point, the manifest's name, the listing.
Then `make check TYPE=<kind> ENTRY=<folder>` fails on the placeholder rule until the listing in
README.md and its picture are the entry's own. A name that repeats the owner, or that the owner
uses for an entry of another kind, is refused.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from entries import (
    KINDS,
    PACKAGE_KINDS,
    ROOT,
    TEMPLATE_DIR,
    TEMPLATES,
    is_build_output,
    repeats_owner,
)
from vector_trading.errors import ConfigError
from vector_trading.extensions import ids


def spellings(owner: str, name: str) -> list[str]:
    """Every spelling of an identity a template uses, the longest forms first."""
    o_, n_ = owner.replace("-", "_"), name.replace("-", "_")
    return [
        f"community_{o_}.{n_}",
        f"community_{o_}/{n_}",
        f"community_{o_}",
        f"{owner}.{name}",
        f"{owner}/{name}",
        f"{owner}-{name}",
        f"{o_}_{n_}",
        n_,
        name,
        owner,
    ]


def tokens(kind: str, owner: str, name: str) -> dict[str, str]:
    """Every spelling of the example identity of `_template/<kind>` and the new one in its place."""
    old_owner, old_name = TEMPLATES[kind]
    return dict(zip(spellings(old_owner, old_name), spellings(owner, name), strict=True))


def rewrite(text: str, table: dict[str, str]) -> str:
    """``text`` with every token of ``table`` replaced in one pass, the longest first, so a new
    value is never replaced again."""
    pattern = re.compile("|".join(re.escape(k) for k in sorted(table, key=len, reverse=True)))
    return pattern.sub(lambda m: table[m.group(0)], text)


def _relative(relative: str, old_module: str, new_module: str) -> str:
    """The path of a template file in the new entry: the package folder renamed
    (``src/vth/community_your_login/my_connector/...``)."""
    if relative.startswith(f"{old_module}/"):
        return f"{new_module}/{relative[len(old_module) + 1 :]}"
    return relative


def create(root: Path, kind: str, owner: str, name: str) -> Path:
    """The new entry's folder, made from the template of ``kind``."""
    if kind not in KINDS:
        raise ConfigError(f"the kind must be one of {', '.join(KINDS)}; found {kind!r}.")
    ids.check_owner(owner, maintainer=owner == ids.MAINTAINER_OWNER)
    if kind in PACKAGE_KINDS:
        ids.check_slug(name)
        legacy = ids.legacy_package(f"{owner}.{name}") or next(
            (p for p in ids.LEGACY.values() if p.entry_folder == f"{kind}/{owner}/{name}"), None
        )
        if legacy is not None:
            raise ConfigError(
                f"{kind}/{owner}/{name} is the entry of the legacy package {legacy.name}."
            )
    else:
        ids.check_js_name(name)
    short = repeats_owner(owner, name)
    if short is not None:
        raise ConfigError(f"{name} repeats the owner; use {short}: vth shows {owner}/{short}.")
    for other in KINDS:
        if other != kind and (root / other / owner / name).exists():
            raise ConfigError(f"{owner}/{name} is a {other} already; one owner uses a name once.")
    source = root / TEMPLATE_DIR / kind
    if not source.is_dir():
        raise ConfigError(f"{TEMPLATE_DIR}/{kind} is missing.")
    target = root / kind / owner / name
    if target.exists():
        raise ConfigError(f"{target.relative_to(root)} already exists.")
    table = tokens(kind, owner, name)
    old_owner, old_name = TEMPLATES[kind]
    old_module = "src/" + ids.import_path(old_owner, old_name).replace(".", "/")
    new_module = "src/" + ids.import_path(owner, name).replace(".", "/")
    depth = len(target.relative_to(root).parts)
    for path in sorted(source.rglob("*")):
        if path.is_dir() or is_build_output(path.relative_to(source).parts):
            continue
        relative = _relative(path.relative_to(source).as_posix(), old_module, new_module)
        out = target / relative
        out.parent.mkdir(parents=True, exist_ok=True)
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            out.write_bytes(raw)
            continue
        text = rewrite(text, table)
        if path.name == "Makefile":
            up = depth + len(Path(relative).parts) - 1
            text = re.sub(r"(?m)^ROOT \?= .*$", "ROOT ?= " + "/".join([".."] * up), text)
        out.write_text(text, encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--type", required=True, choices=KINDS, dest="type_")
    parser.add_argument("--owner", required=True, help="Your GitHub login, lower case.")
    parser.add_argument("--slug", required=True, help="The entry's name.")
    parser.add_argument("--repo", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    root: Path = args.repo.resolve()
    try:
        target = create(root, args.type_, args.owner, args.slug)
    except ConfigError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    folder = target.relative_to(root).as_posix()
    sys.stdout.write(
        f"Made {folder} from {TEMPLATE_DIR}/{args.type_}.\n"
        "Next: write README.md for the person who installs it, put your own pictures in assets/, "
        f"then `make check TYPE={args.type_} ENTRY={folder}`.\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
