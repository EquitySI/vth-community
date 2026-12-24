# vth-community

The community catalog of vth: market profiles, broker connectors, datasets, execution algorithms
and pages, one folder per entry, and `index.json`, the one catalog the core reads (Spec 41
sections 15 and 17). The repository is public; so is the core, `EquitySI/vth`.

## Layout

```text
index.json                              the catalog, written only by the catalog workflow on main
<kind>/<owner>/<name>/                  one entry of one of the five kinds
  README.md                             its listing: YAML front matter and a markdown description
  assets/                               the cover and screenshots the listing names (optional)
  src/                                  all its code
  tests/  docs/                         its tests and guides
profile/<owner>/<name>/                 a market profile                  src/profile.yaml
connector/<owner>/<name>/               a broker connector                pyproject.toml src/ tests/
dataset/<owner>/<name>/                 a data source, Python only        pyproject.toml src/ tests/
                                        or a dataset recipe               src/dataset.json
execution/<owner>/<name>/               an execution algorithm, Python    pyproject.toml src/ tests/
page/<owner>/<name>/                    a page in a frame or a worker     src/vth-plugin.json ...
_template/<kind>/                       the template of each kind: `make new` copies it
mk/entry.mk                             the commands of one entry; each entry's Makefile includes it
scripts/                                the generator, the checks, `make new` and `make build`
scripts/js-host/                        the jsdom mock host a page is loaded in, offline
CORE_REVISION                           the core commit every check runs on
AGENTS.md                               how an agent works in this repository
```

No folder is named after a version: a version is a release tag, which fixes what `src/` held on
that day. The entries the catalog already lists still have the former layout, one folder
`<version>/` per released version, until #40 and #41; the catalog takes a new entry with `src/`
after #40.

`<owner>` is the author's GitHub login, lower case. `equitysi` is the official owner: only the
maintainers (`.github/MAINTAINERS`) publish under it, and its entries show **Official**; every
other owner's entries show **Community**. `vth` and the other reserved names belong to nobody. A
package's id is `<owner>.<name>` and it imports as `vth.community_<owner>.<name>` (`-` turned
into `_`); a profile, dataset recipe or page is `<owner>/<name>`.

A profile of `profile/equitysi/` whose name is a profile the core ships (`binance-spot` for
`binance_spot`) has no `src/`: it is built in, its one version is the core's own.

### Examples

One example per kind, tied to no person, owned by `equitysi`. Read one before you start:

| Entry | Shows |
|---|---|
| `profile/equitysi/demo-profile` | a spot market profile in `profile.yaml` |
| `connector/equitysi/demo-connector` | a connector on the core's in-memory fake venue: it places no real order and reaches no host |
| `dataset/equitysi/demo-dataset` | a data source whose bars are computed on the machine |
| `execution/equitysi/demo-execution` | an algorithm: half of the parent at the start, the rest at the midpoint |
| `page/equitysi/demo-page` | a page that reads the host's datasets and draws a line |

### The legacy packages

Seven packages predate the namespace. They keep their distribution names, connector ids, source ids
and algorithm names, and are owned by `equitysi`; each is an entry that still has one version folder
(until #40 and #41):

| Entry | Distribution | Registers |
|---|---|---|
| `connector/equitysi/connectors/0.1.0` | `vector-trading-connectors` | connectors `binance`, `bybit`, `dnse`, `okx`, `ssi` |
| `execution/equitysi/iceberg/0.2.0` | `equitysi.iceberg` | algorithm `iceberg` |
| `dataset/equitysi/okx/0.1.0` | `vth-data-okx` | source `okx` |
| `dataset/equitysi/bybit/0.1.0` | `vth-data-bybit` | source `bybit` |
| `dataset/equitysi/hyperliquid/0.1.0` | `vth-data-hyperliquid` | source `hyperliquid` |
| `dataset/equitysi/dex/0.1.0` | `vth-data-dex` | source `dex` |
| `dataset/equitysi/vietnam-ssi/0.1.0` | `vth-data-vietnam-ssi` | source `vietnam` |

`execution/equitysi/iceberg` is the former `execution/exec` (`vector-trading-exec` 0.1.0)
re-released as the namespaced package `equitysi.iceberg` 0.2.0, with the same algorithm, name and
options; do not install both, they register the same name. Each package keeps its own
`README.md`, `AGENTS.md` and `CHANGELOG.md` in its version folder; read the folder's `AGENTS.md`
before you change it.

## Add an entry

1. Start it from its template, at the repository root:
   `make new TYPE=<profile|connector|dataset|execution|page> OWNER=<login> SLUG=<name>`. It
   copies `_template/<kind>/` to `<kind>/<login>/<name>/` and writes your identity in the files
   and the package folder. Each template has a `README.md` (what the kind is and how to
   contribute), guides in `docs/` and an agent skill, `.agents/skills/<kind>-developer/SKILL.md`:
   the contract, the built-ins to prefer, the checks and the definition of done.
2. Write the code and the manifest in `src/` (a package: `pyproject.toml` beside it), and the
   listing in `README.md`: front matter with `kind`, `title`, `summary` (140 characters at most),
   `tags`, `license`, `support_url`, a `changelog` note for every version (the version quoted), and
   an optional `cover` and `screenshots` (`{file: assets/<name>.webp, alt: ...}`, 1280x720, WebP,
   PNG or JPEG); then a markdown description with no HTML, images only from `assets/` and links only
   to `https://` URLs. The template's summary and description are placeholders: `make check` fails
   on them (ENT-PLACEHOLDER) until they are your own.
3. `make check` in the entry's folder (or `make check TYPE=<kind> ENTRY=<folder>` at the root)
   until it passes, then `make build`.
4. Open a pull request from a branch that touches only your path. Its author must be the owner
   of every path it changes. Do not edit `index.json`.
5. On merge, the catalog workflow adds your version's line to `index.json`.

A dataset and an execution algorithm are Python only: the core's PY-ONLY rule refuses compiled
code, and nothing is built for a platform.

## Catalog

`index.json` (schema `vth.plugin.catalog.v2`) has one line per entry: `id`, `kind`, `owner`,
`name`, `package` (a package's distribution name), `title`, `tier` (derived from the owner),
`runtime` (a page), `latest`, every version with its locator (`folder`, plus `commit` for a
package; `built_in` for a built-in profile) and `yanked`, and the listing (`summary`, `tags`,
`license`, `support_url`, `cover` and `screenshots` with their sha256 and size, `hosts`,
`permissions`). It also has `revision` (one more at every write) and `generated_at`.

**Only the `catalog` workflow writes it.** On every push to `main` it runs
`python scripts/build_catalog.py`, which appends a line for each newly released version folder (a
package: with the first commit on `main` whose version folder holds that version), recomputes
`latest`, refreshes the listing, adds one to `revision`, sets `generated_at`, checks the result
with the core's `parse_catalog` and commits it with the built-in `GITHUB_TOKEN`. A pull request
may change `index.json` only to flip `yanked`.

The catalog of the earlier layout (`vth.plugin.catalog.v1`) is converted by the first run after
the move: each line becomes its entry's line with the same versions and yank flags, a package
version at the commit where its version folder first holds it. Until then the compatibility
check (`make check-v1`, and `make check-catalog` while `index.json` is version 1) proves that
every version 1 line has its entry, that each moved version folder holds what it held, and that
the conversion parses. The line `equitysi.exec` has no version 2 line: `equitysi.iceberg`
replaces it (`REPLACED` in `scripts/build_catalog.py`).

### Release a version

Raise the version in the manifest (`[project].version`, or `version` in `src/vth-plugin.json`; a
profile and a recipe state none, so the newest `changelog` note is their version), change `src/`,
add the version's note to `changelog` in `README.md` (a profile: in `src/profile.yaml` too), merge.
No folder is copied. An entry that still has a version folder moves to `src/` with #40 and #41.

### Yank a bad version

Never delete or edit its line. In a pull request, set `"yanked": true` on it and, if it was
`latest`, set `latest` to the highest release that is not yanked. A yanked version is never
`latest` unless every version is yanked; it installs only when a person names it with
`--version`.

## Checks

The checks import the core's own rules (`vector_trading.extensions`: the checker, the catalog
parser, the id rules, the entry template), so they exist once. Install the core from the public
repository at the commit in `CORE_REVISION` (no credential), and jsdom for the page host:

```bash
make install                                         # the core and pytest, and jsdom (npm ci)
VT_CORE_PATH=<a vth checkout> make install-core
make check TYPE=dataset ENTRY=dataset/<login>/<name> # one entry (STATIC=1: run none of its code)
make check                                           # the catalog, and every entry changed since BASE
make build TYPE=dataset ENTRY=dataset/<login>/<name> # build it as `vth plugins install` does
make new TYPE=dataset OWNER=<login> SLUG=<name>      # a new entry from its template
make check-v1                                        # the version 1 catalog of BASE against this tree
make install-legacy && make check-all                # everything, the legacy packages' gates included
```

`make check TYPE=<kind> ENTRY=<folder>` (`scripts/check_entry.py`) runs, on one entry:

* the core checker, `python -m vector_trading.extensions.check` (entry, manifest, syntax,
  contract, hard-coded hosts and orders, secrets; each finding names its rule). The core at
  `CORE_REVISION` reads a page, profile or recipe from a folder named after its version, so the
  scratch copy, and only it, gets one with what `src/` holds, named by the newest `changelog` note
  (the bridge in `scripts/entries.py`, until #40). In a finding, `<version>/` is then `src/`;
* the entry's own tests: `pytest` for a package, `node --test` for a page;
* for a page, the page in the mock host (`scripts/js-host/host.mjs`): jsdom, offline, the
  host's own shim and fixture answers. It fails when the page throws, does not call
  `vth.ui.setStatus` with a valid state within 2 s, calls a host method its permissions do not
  open, or uses fetch, WebSocket, XMLHttpRequest, EventSource, sendBeacon, `import()` or
  `window.open` to an origin `connect` does not list. A worker page runs in the core's worker mock
  host instead.

Every entry is checked as git publishes it: a copy of the files git tracks or would track, so
caches and `*.egg-info` are left out. A template is checked as the entry of its example identity,
where the placeholder rule does not apply. The seven legacy packages are judged by the core
checker like any entry; their lint, types and tests run in their own gates (`make check-legacy`).
A finding that no change of the entry may fix now (a released page version, the money-path
packages, a core rule that needs a change) is a named exception in `KNOWN` of
`scripts/check_entry.py`, with its reason; `make check` prints it as a note. Without `ENTRY`,
`make check` checks every entry a path changed since `BASE` touches (committed or not), and every
template when the checker changed. `make build` (`scripts/build_entry.py`) installs every version
of a package from a copy of its folder with the installer's own command into a stage and judges
it with the core's public stage check (`vector_trading.services.plugin_stage.check_stage`: the
stage rule, then every entry point loaded in a new process), and parses every version of a copy
kind. It writes nothing into the repository.

`make check-catalog` runs:

* `python scripts/validate_catalog.py --base <BASE> [--author <AUTHOR>]`: `index.json` as the
  core parses it (a version 1 catalog through the compatibility check); each package version's
  commit exists, is reachable from `main` and holds the version folder's `pyproject.toml` with
  that name, version and kind; every line has its folder; every entry folder is
  `<kind>/<owner>/<name>` with a version folder (or a built-in profile), a valid owner and name
  (no reserved owner) and a `README.md` listing that passes the entry template; no entry file
  still holds a template placeholder; no file is over 5 MB; no two package names collide for pip;
  and, since `BASE` (default `origin/main`), `index.json` only flips `yanked` and no released
  version folder changes. With `AUTHOR=<login>` (CI sets the pull request's author) every changed
  path must belong to the author: `<kind>/<owner>/...` to that login, `equitysi` paths and every
  other path to a login of `.github/MAINTAINERS` as it is at the base;
* `python scripts/build_catalog.py --check --ref <BASE>`: every version released at `BASE` has
  its line and `index.json` is what the generator writes;
* `pytest tests scripts/tests`: the rules above on small git repositories built in a temporary
  folder (the version 1 catalog, its move and its conversion included), and `make new`,
  `make check`, `make build` and the mock host on copies of the templates.

Each exits 0 when valid and 1 when not, one line per problem. They run `git` read-only and open
no network connection.

CI (`.github/workflows/check.yml`) runs the checks job (`make check` with the pull request's
base and author, then `make check-entries build`) and one job per group of legacy packages
(connectors, iceberg, data). Every job installs the core from the public `EquitySI/vth` at
`CORE_REVISION` (`.github/actions/install-core` caches pip's build of it by that commit) and
needs no secret; every workflow but `catalog` has `permissions: contents: read`.

`pytest.ini` and `conftest.py` at the root let one `pytest` process run the legacy package
suites (`make test`). The `.github/workflows/` and `scripts/` folders inside
`connector/equitysi/connectors/0.1.0` are the old repository's own files, kept so the history
reads straight through; GitHub runs only the workflows at the root of this repository.
