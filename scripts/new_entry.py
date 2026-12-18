"""Start an entry from its template: `make new TYPE=<type> OWNER=<login> SLUG=<slug>` runs this.

    python scripts/new_entry.py --type data --owner kimnt93 --slug my-feed
    python scripts/new_entry.py --type execution --template execution-rust --owner kimnt93 --slug x

It copies `_template/<type>` (or `--template`: the native `execution-rust`, `data-cpp`, the worker
`plugin-worker`, or `plugin-vite`, a Vite + React + TypeScript project that installs locally only)
to the entry's folder (`data/kimnt93.my-feed`,
`plugins/kimnt93/my-chart`, ...) and writes the new identity everywhere the template's example
identity stood: the folder of the Python package, the distribution name, the entry point, the
manifest's name. Then `make check TYPE=<type> ENTRY=<folder>` fails on the placeholder rule until
DESCRIPTION.txt, the summary in entry.json and the three images are the entry's own.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from build_catalog import ROOT
from entries import (
    BUILD_FOLDERS,
    LOCAL_ONLY,
    PACKAGES,
    TEMPLATE_DIR,
    TEMPLATE_FOLDERS,
    TOP,
    entry_path,
)
from vector_trading.errors import ConfigError
from vector_trading.extensions import ids


def tokens(template: str, owner: str, slug: str) -> dict[str, str]:
    """Every spelling of the example identity of `_template/<template>` and the new one in its
    place."""
    _type, old_owner, old_slug = TEMPLATE_FOLDERS[template]

    def spellings(o: str, s: str) -> list[str]:
        o_, s_ = o.replace("-", "_"), s.replace("-", "_")
        return [
            f"community_{o_}.{s_}",
            f"community_{o_}/{s_}",
            f"{o}.{s}",
            f"{o}/{s}",
            f"{o}-{s}",
            f"{o_}_{s_}",
            s_,
            s,
            o,
        ]

    return dict(zip(spellings(old_owner, old_slug), spellings(owner, slug), strict=True))


def rewrite(text: str, table: dict[str, str]) -> str:
    """``text`` with every token of ``table`` replaced in one pass, the longest first, so a new
    value is never replaced again."""
    pattern = re.compile("|".join(re.escape(k) for k in sorted(table, key=len, reverse=True)))
    return pattern.sub(lambda m: table[m.group(0)], text)


def create(root: Path, type_: str, owner: str, slug: str, template: str | None = None) -> Path:
    """The new entry's folder, made from the template of ``type_`` (or ``template``, a folder of
    `_template/` of that type)."""
    template = template or type_
    if TEMPLATE_FOLDERS.get(template, ("",))[0] != type_:
        raise ConfigError(f"_template/{template} is not a template of type {type_}.")
    ids.check_owner(owner, maintainer=owner == ids.MAINTAINER_OWNER)
    if type_ in PACKAGES:
        ids.check_slug(slug)
        if ids.legacy_package(f"{owner}.{slug}") is not None:
            raise ConfigError(f"{owner}.{slug} is the name of a legacy package.")
    else:
        ids.check_js_name(slug)
    source = root / TEMPLATE_DIR / template
    target = root / entry_path(type_, owner, slug)
    if target.exists():
        raise ConfigError(f"{target.relative_to(root)} already exists.")
    table = tokens(template, owner, slug)
    _type, old_owner, old_slug = TEMPLATE_FOLDERS[template]
    old_module = f"src/vth/community_{old_owner.replace('-', '_')}/{old_slug.replace('-', '_')}"
    new_module = ids.import_path(owner, slug).replace(".", "/")
    depth = len(target.relative_to(root).parts)
    for path in sorted(source.rglob("*")):
        if path.is_dir() or set(BUILD_FOLDERS) & set(path.relative_to(source).parts):
            continue
        relative = path.relative_to(source).as_posix()
        if relative.startswith(f"{old_module}/"):
            relative = f"src/{new_module}/{relative[len(old_module) + 1 :]}"
        out = target / relative
        out.parent.mkdir(parents=True, exist_ok=True)
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            out.write_bytes(raw)
            continue
        text = rewrite(text, table)
        if relative == "Makefile":
            text = re.sub(r"(?m)^ROOT \?= .*$", "ROOT ?= " + "/".join([".."] * depth), text)
        out.write_text(text, encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--type", required=True, choices=tuple(TOP), dest="type_")
    parser.add_argument("--owner", required=True, help="Your GitHub login, lower case.")
    parser.add_argument("--slug", required=True, help="The package slug or the plugin name.")
    parser.add_argument(
        "--template",
        choices=tuple(TEMPLATE_FOLDERS),
        help="Another template of the type (execution-rust, data-cpp, plugin-worker, plugin-vite); "
        "default: the type's own.",
    )
    parser.add_argument("--repo", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    try:
        target = create(args.repo.resolve(), args.type_, args.owner, args.slug, args.template)
    except ConfigError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    folder = target.relative_to(args.repo.resolve()).as_posix()
    sys.stdout.write(f"Made {folder} from {TEMPLATE_DIR}/{args.template or args.type_}.\n")
    if args.template in LOCAL_ONLY:
        sys.stdout.write(
            f"Next: `npm ci && npm run build && npm test` in {folder}, then "
            f"`vth plugins js-install {args.owner}/{args.slug} --path dist` there. It installs "
            "on your machine only and is no catalog entry: see its README.md.\n"
        )
        return 0
    sys.stdout.write(
        f"Next: replace every placeholder (DESCRIPTION.txt, the summary in entry.json, "
        f"assets/*.webp), then `make check TYPE={args.type_} ENTRY={folder}`.\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
