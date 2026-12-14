# vth-community

The community catalog of vth: data sources, execution algorithms, brokers, JS plugins, market
profiles and dataset recipes, one folder per entry, and `index.json`, the one catalog the core
reads (Spec 41 sections 15 and 17). The repository is public; so is the core, `EquitySI/vth`.

## Layout

```text
index.json                         the catalog, written only by the catalog workflow on main
data/<owner>.<slug>/               a data source (kind source)          pyproject.toml src/ tests/
execution/<owner>.<slug>/          an execution algorithm               pyproject.toml src/ tests/
broker/<owner>.<slug>/             a broker connector (kind connector)  pyproject.toml src/ tests/
plugins/<owner>/<name>/<version>/  a JS plugin (kind js)                vth-plugin.json index.html ...
profiles/<owner>/<name>/<version>/ a market profile                     profile.yaml
datasets/<owner>/<name>/<version>/ a dataset recipe                     dataset.json
_template/<type>/                  a filled example of each type, to copy
scripts/                           build_catalog.py (the generator), validate_catalog.py (the checks)
```

`<owner>` is the author's GitHub login, lower case. `equitysi` is the official owner: only the
maintainers (`.github/MAINTAINERS`) publish under it, and its entries show **Official**; every
other owner's entries show **Community**. `vth` and the other reserved names belong to nobody. A
package's id is `<owner>.<slug>` and it imports as `vth.community_<owner>.<slug>` (`-` turned into
`_`); a plugin, profile or dataset is `<owner>/<name>`, and each of its versions is a folder that
never changes once released.

The seven packages that predate the namespace keep their folders, distribution names and
versions, and are owned by `equitysi`:

| Folder | Distribution | Kind | Id |
|---|---|---|---|
| `broker/connectors` | `vector-trading-connectors` (binance, bybit, dnse, okx, ssi) | `connector` | `equitysi.connectors` |
| `execution/exec` | `vector-trading-exec` (iceberg) | `execution` | `equitysi.exec` |
| `data/okx` | `vth-data-okx` (`okx`) | `source` | `equitysi.okx` |
| `data/bybit` | `vth-data-bybit` (`bybit`) | `source` | `equitysi.bybit` |
| `data/hyperliquid` | `vth-data-hyperliquid` (`hyperliquid`) | `source` | `equitysi.hyperliquid` |
| `data/dex` | `vth-data-dex` (`dex`) | `source` | `equitysi.dex` |
| `data/vietnam-ssi` | `vth-data-vietnam-ssi` (`vietnam`) | `source` | `equitysi.vietnam-ssi` |

Each keeps its own `README.md`, `AGENTS.md`, `CHANGELOG.md` and `pyproject.toml`; the `[tool.vth]`
table is the manifest `vth plugins install` shows (Spec 41 section 5). Read a folder's
`AGENTS.md` before you change it. Their entry files (cover, screenshots, description) come with
PLG-31; until then they are in `PENDING_ENTRIES` (`scripts/build_catalog.py`).

## Add an entry

1. Copy the template of your type into your own path: `_template/<type>/` to
   `data|execution|broker/<login>.<slug>/` or `plugins|profiles|datasets/<login>/<name>/`, and
   rename the example owner (`kimnt93`) and slug in the files and the package folder.
2. Write the code or the manifest, and the entry files every entry has (Spec 41 section 17):
   `entry.json` (title, summary, tags with `vth-community`, license, support URL, alt texts),
   `DESCRIPTION.txt` (plain text, 8000 characters at most), `CHANGELOG.md` (a `## <version>`
   section for every version), `assets/cover.webp` and 2 to 6 screenshots, each exactly 1280x720,
   WebP, PNG or JPEG (cover 300 KB, screenshot 400 KB at most; no SVG, no animation). The
   template's own images and texts are placeholders the checks refuse outside `_template/`.
3. Open a pull request from a branch that touches only your path. Its author must be the owner
   of every path it changes. Do not edit `index.json`.
4. On merge, the catalog workflow adds your version's line to `index.json`.

## Catalog

`index.json` (schema `vth.plugin.catalog.v1`) lists every entry: `id`, `owner`, `name`, `title`,
`kind`, `tier` (derived from the owner), `latest`, every version with its locator (a package's
`commit`, a copy kind's `folder`) and `yanked`, and the entry fields (`summary`, `tags`,
`license`, `support_url`, `cover` and `screenshots` with their sha256 and size, `hosts`,
`permissions`). It also has `revision` (one more at every write) and `generated_at`.

**Only the `catalog` workflow writes it.** On every push to `main` it runs
`python scripts/build_catalog.py`, which appends a line for each newly released version (a
package: the commit on `main` whose `pyproject.toml` first carries that version; a copy kind: the
new version folder), recomputes `latest`, refreshes the entry fields, adds one to `revision`,
sets `generated_at`, checks the result with the core's `parse_catalog` and commits it with the
built-in `GITHUB_TOKEN`. A pull request may change `index.json` only to flip `yanked`.

### Release a version

* A package: bump `[project].version` in its `pyproject.toml`, add the `## <version>` section to
  its `CHANGELOG.md`, merge. The release commit is the commit on `main` that carries the version.
* A plugin, profile or dataset: add a new `<version>/` folder (never edit a released one) and its
  changelog section, merge.

### Yank a bad version

Never delete or edit its line. In a pull request, set `"yanked": true` on it and, if it was
`latest`, set `latest` to the highest release that is not yanked. A yanked version is never
`latest`; it installs only when a person names it with `--version`.

## Checks

The checks import the core's own rules (`vector_trading.extensions`: the catalog parser, the id
rules, the entry template), so they exist once. Install the core first, from the public
repository at the pinned commit (no credential):

```bash
make install-core       # or VT_CORE_PATH=<a vth checkout> make install-core
make install            # the seven packages, for their own gates
make check              # the catalog checks, then every package's gate
make check-catalog      # the catalog checks only
```

`make check-catalog` runs:

* `python scripts/validate_catalog.py --base <BASE> [--author <AUTHOR>]`: `index.json` as the
  core parses it; each package version's commit exists, is reachable from `main` and holds the
  folder's `pyproject.toml` with that name, version and kind; every line has its folder; every
  entry folder has a valid owner and name (no reserved owner) and passes the entry template
  (except `PENDING_ENTRIES` without `entry.json`); no entry file still holds a template
  placeholder; no file is over 5 MB; and, since `BASE` (default `origin/main`), `index.json` only
  flips `yanked` and no released version folder changes. With `AUTHOR=<login>` (CI sets the pull
  request's author) every changed path must belong to the author: `<kind>/<owner>...` to that
  login, `equitysi` paths and every other path to a login of `.github/MAINTAINERS` as it is at
  the base;
* `python scripts/build_catalog.py --check --ref <BASE>`: every version released at `BASE` has
  its line and `index.json` is what the generator writes;
* `pytest tests`: the rules above on small git repositories built in a temporary folder.

Each exits 0 when valid and 1 when not, one line per problem. They run `git` read-only and open
no network connection.

CI (`.github/workflows/check.yml`) runs the catalog job and one job per package; every job
installs the core from the public `EquitySI/vth` at a pinned commit and needs no secret.

`pytest.ini` and `conftest.py` at the root let one `pytest` process run both legacy package suites
(`make test`). The `.github/workflows/` and `scripts/` folders inside `broker/connectors` and
`execution/exec` are the old repositories' own files, kept so the history reads straight through;
GitHub runs only the workflows at the root of this repository.
