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
_template/<type>/                  a filled example of each type: `make new` copies it
_template/execution-rust/          a native package: Rust behind the Python interface (maturin)
_template/data-cpp/                a native package: C++ behind the Python interface (CMake)
_template/plugin-vite/             a JS plugin in Vite + React + TypeScript, local install only
wheels/<id>/<version>/             native packages' prebuilt wheels, written by the catalog workflow
mk/entry.mk                        the commands of one entry; each entry's Makefile includes it
scripts/                           the generator, the checks, `make new` and `make build`
scripts/js-host/                   the jsdom mock host a plugin is loaded in, offline
CORE_REVISION                      the core commit every check runs on
AGENTS.md                          how an agent works in this repository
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
`AGENTS.md` before you change it. Each also has its entry files (`entry.json`, `DESCRIPTION.txt`,
`CHANGELOG.md` and `assets/`), as every entry does.

## Add an entry

1. Start it from its template, at the repository root:
   `make new TYPE=<execution|data|broker|plugin|profile|dataset> OWNER=<login> SLUG=<slug>`. It
   copies `_template/<type>/` to `data|execution|broker/<login>.<slug>/` or
   `plugins|profiles|datasets/<login>/<slug>/` and writes your identity in the files and the
   package folder. Each template carries an agent skill,
   `.agents/skills/<type>-developer/SKILL.md`: the contract, the built-ins to prefer, the
   checks and the definition of done.
2. Write the code or the manifest, and the entry files every entry has (Spec 41 section 17):
   `entry.json` (title, summary, tags with `vth-community`, license, support URL, alt texts),
   `DESCRIPTION.txt` (plain text, 8000 characters at most), `CHANGELOG.md` (a `## <version>`
   section for every version), `assets/cover.webp` and 2 to 6 screenshots, each exactly 1280x720,
   WebP, PNG or JPEG (cover 300 KB, screenshot 400 KB at most; no SVG, no animation). The
   template's own images and texts are placeholders: `make check` fails on them (ENT-PLACEHOLDER)
   until each is your own.
3. `make check` in the entry's folder (or `make check TYPE=<type> ENTRY=<folder>` at the root)
   until it passes, then `make build`.
4. Open a pull request from a branch that touches only your path. Its author must be the owner
   of every path it changes. Do not edit `index.json`.
5. On merge, the catalog workflow adds your version's line to `index.json`.

### A native package (Rust or C++)

Start from `make new TYPE=execution TEMPLATE=execution-rust ...` or `make new TYPE=data
TEMPLATE=data-cpp ...` (`make install` first: maturin, scikit-build-core; cargo and cmake from
your system). The Python interface and its contract stay the same; `[tool.vth]` adds
`native = true` and `languages`. The checker builds and tests the native code offline (`cargo
check`, `cargo clippy -- -D warnings`, `cargo test`, or CMake and `ctest`), requires a committed
`Cargo.lock` with crates from crates.io only, and refuses a build script or CMake file that
reaches the network. `make build` builds the wheel (stable ABI, `cp311-abi3`), checks its file
list and imports it in a clean virtual environment.

The repository stores source only. After the merge the `catalog` workflow builds the wheels on
GitHub's runners from the merged commit (manylinux_2_28 x86_64 and aarch64, macOS arm64, Windows
x86_64), commits them under `wheels/<id>/<version>/` (15 MB each at most, the newest two versions
of each entry) and lists them in the line as `wheels: [{file, platform, sha256, bytes}]`.
`vth plugins install` fetches the wheel for the person's platform from
`raw.githubusercontent.com`, checks its size, SHA-256 and file list, and installs it with
`pip install --no-deps`; no toolchain or build script runs on the person's machine, and a
platform with no wheel is refused. A pull request never touches `wheels/`.

### A plugin in Vite, React and TypeScript (local install only)

`make new TYPE=plugin TEMPLATE=plugin-vite OWNER=<login> SLUG=<name>` starts a Vite + React +
TypeScript project (`_template/plugin-vite`, its README and skill `plugin-vite-developer`):
`npm ci && npm run build && npm test`, then `vth plugins js-install <login>/<name> --path dist`
installs the build on your own machine. It is not a catalog entry: the core checker refuses the
React build (HC-URL on the XML namespace names and the error-decoder link React DOM carries as
text, HC-ORDER on React DOM's `cancel()` and `submit()` calls), so `make check` fails on it and it
is not published. The catalog checks leave the template
out (`LOCAL_ONLY` in `scripts/entries.py`); the `plugin-vite` job of the `check` workflow builds
and tests it.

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

The checks import the core's own rules (`vector_trading.extensions`: the checker, the catalog
parser, the id rules, the entry template), so they exist once. Install the core from the public
repository at the commit in `CORE_REVISION` (no credential), and jsdom for the plugin host:

```bash
make install                                  # the core and pytest, and jsdom (npm ci)
VT_CORE_PATH=<a vth checkout> make install-core
make check TYPE=data ENTRY=data/<login>.<slug> # one entry (STATIC=1: run none of its code)
make check                                    # the catalog, and every entry changed since BASE
make build TYPE=data ENTRY=data/<login>.<slug> # build it as `vth plugins install` does
make new TYPE=data OWNER=<login> SLUG=<slug>    # a new entry from its template
make install-legacy && make check-all         # everything, the legacy packages' gates included
```

`make check TYPE=<type> ENTRY=<folder>` (`scripts/check_entry.py`) runs, on one entry:

* the core checker, `python -m vector_trading.extensions.check` (entry, manifest, syntax,
  contract, hard-coded hosts and orders, secrets; each finding names its rule);
* the entry's own tests: `pytest` for a package, `node --test` for a plugin;
* for a plugin, every version in the mock host (`scripts/js-host/host.mjs`): jsdom, offline, the
  host's own shim and fixture answers. It fails when the page throws, does not call
  `vth.ui.setStatus` with a valid state within 2 s, calls a host method its permissions do not
  open, or uses fetch, WebSocket, XMLHttpRequest, EventSource, sendBeacon, `import()` or
  `window.open` to an origin `connect` does not list.

Every entry is checked as git publishes it: a copy of the files git tracks or would track, so
caches and `*.egg-info` are left out. A template is checked as the entry of its example identity,
where the placeholder rule does not apply. The seven legacy packages are judged by the core
checker like any entry; their lint, types and tests run in their own gates (`make check-legacy`).
A finding that no change of the entry may fix now (a released plugin version, the money-path
packages, a core rule that needs a change) is a named exception in `KNOWN` of
`scripts/check_entry.py`, with its reason; `make check` prints it as a note. Without `ENTRY`,
`make check` checks every entry a path changed since `BASE` touches (committed or not), and every
template when the checker changed. `make build` (`scripts/build_entry.py`) installs a package
with the installer's own command into a stage and judges it with the core's public stage check
(`vector_trading.services.plugin_stage.check_stage`: the stage rule, then every entry point
loaded in a new process), and parses every version of a copy kind.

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
* `pytest tests scripts/tests`: the rules above on small git repositories built in a temporary
  folder, and `make new`, `make check` and the mock host on copies of the templates.

Each exits 0 when valid and 1 when not, one line per problem. They run `git` read-only and open
no network connection.

CI (`.github/workflows/check.yml`) runs the checks job (`make check` with the pull request's
base and author, then `make check-entries build`) and one job per legacy package. Every job
installs the core from the public `EquitySI/vth` at a pinned commit
(`.github/actions/install-core` caches the build by `CORE_REVISION`) and needs no secret; every
workflow but `catalog` has `permissions: contents: read`.

`pytest.ini` and `conftest.py` at the root let one `pytest` process run both legacy package suites
(`make test`). The `.github/workflows/` and `scripts/` folders inside `broker/connectors` and
`execution/exec` are the old repositories' own files, kept so the history reads straight through;
GitHub runs only the workflows at the root of this repository.
