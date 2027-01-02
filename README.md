# vth-community

The community catalog of vth: market profiles, execution profiles, broker connectors, datasets,
execution algorithms, pages and chat harnesses, one folder per entry, and `index.json`, the one catalog
the core reads (Spec 41 sections 15 and 17). The repository is public; so is the core, `EquitySI/vth`.

## Layout

```text
index.json                           the catalog, written only by the catalog workflow on main
releases.json                        when each version was released, written by the same workflow
<kind>/<owner>/<name>/               one entry of one of the seven kinds
  README.md                          its page in vth: YAML front matter, text and pictures
  assets/                            the pictures
  src/                               all its code
  tests/  docs/                      its tests and guides
connector/<owner>/<name>/            a broker connector                  pyproject.toml src/ tests/
dataset/<owner>/<name>/              a data source, Python only          pyproject.toml src/ tests/
                                     or a dataset recipe                 src/dataset.json
execution/<owner>/<name>/            an execution algorithm, Python      pyproject.toml src/ tests/
page/<owner>/<name>/                 a page in a frame or a worker       src/vth-plugin.json src/index.html ...
profile/<owner>/<name>/              a market profile                    src/profile.yaml
execution-profile/<owner>/<name>/    an execution profile, one file      src/execution-profile.yaml
harness/<owner>/<name>/              a chat harness, Python              pyproject.toml src/ tests/
shared/<venue>/                      venue code that several packages hold a copy of
_template/<kind>/                    the template of each kind: `make new` copies it
mk/entry.mk                          the commands of one entry; each entry's Makefile includes it
scripts/                             the generator, the checks, `make new` and `make build`
scripts/js-host/                     the jsdom mock host a page is loaded in, offline
CORE_REVISION                        the core commit every check runs on
AGENTS.md                            how an agent works in this repository
```

No folder is named after a version: the version is a value in the manifest, and a release is a
commit on `main`.

`<owner>` is the author's GitHub login, lower case. `equitysi` is the official owner: only the
maintainers (`.github/MAINTAINERS`) publish under it, and its entries show **Official**; every
other owner's entries show **Community**. `vth` and the other reserved names belong to nobody. A
package's id is `<owner>.<name>` and it imports as `vth.community_<owner>.<name>` (`-` turned
into `_`); a market profile, execution profile, dataset recipe or page is `<owner>/<name>`. A name
does not repeat its owner: vth shows `<owner>/<name>`, and an official entry by its name alone. Two
owners may use the same name; one owner uses a name for one kind.

A profile of `profile/equitysi/` with no `src/`, whose name is a profile the core ships (`binance-spot`
for `binance_spot`), is built in: its one version is the core's own. `binance-perp`, `vn-futures-vn30`,
`vn-stock-hose`, `vn-stock-hnx` and `vn-stock-upcom` hold their own `src/profile.yaml`.

Four sources of `dataset/equitysi/` are the core's data sources as plugins and keep their source ids:
`binance-market-data` (`binance`), `dnse-market-data` (`dnse`), `yahoo-market-data` (`yahoo`) and
`tradingview-market-data` (`tradingview`).

### The kinds

The folder, the `TYPE` of the commands and the `kind` of a manifest are one word. vth shows the name
in the second column:

| `kind` | In vth | What it is |
|---|---|---|
| `profile` | Market profile | the lots, ticks, fees, calendar and limits of a market |
| `execution-profile` | Execution profile | how one order is worked: algorithm, timing, price, sizes and the age of the data; one file and no code |
| `connector` | Connector | how vth reads an account at a venue and sends its orders |
| `dataset` | Dataset | market data: a data source, or a recipe for one of the sources |
| `execution` | Execution algorithm | how a large order is cut into small ones |
| `page` | Page | a page of your own in the app |
| `harness` | Chat harness | the program of a coding agent, which you then chat with in vth |

A market profile and an execution profile are two kinds, and their names are written in full. A market
profile describes a market. An execution profile says how one order is worked; it names no market
profile.

### Examples

One example of each kind but the execution profile, which has none yet: tied to no person, owned by
`equitysi`. Read one before you start:

| Entry | Shows |
|---|---|
| `profile/equitysi/demo-profile` | a spot market profile in `profile.yaml` |
| `connector/equitysi/demo-connector` | a connector on the core's in-memory fake venue: it places no real order and reaches no host |
| `dataset/equitysi/demo-dataset` | a data source whose bars are computed on the machine |
| `execution/equitysi/demo-execution` | an algorithm: half of the parent at the start, the rest at the midpoint |
| `page/equitysi/demo-page` | a page that reads the host's datasets and draws a line |
| `harness/equitysi/demo-harness` | a chat harness for a small script that repeats your message: no account, no network |

### The demo connectors and `shared/`

Four connectors of `equitysi` trade with test money. Each reaches its demo environment only:

| Entry | Connectors | Host |
|---|---|---|
| `connector/equitysi/binance-demo` | `binance-demo`, `binance-sandbox` | `demo-api.binance.com`, `testnet.binance.vision` |
| `connector/equitysi/okx-sandbox` | `okx-sandbox` | `openapi.okx.com`, each request marked `x-simulated-trading: 1` |
| `connector/equitysi/bybit-sandbox` | `bybit-sandbox` | `api-demo.bybit.com` |
| `connector/equitysi/dnse-sandbox` | `dnse-sandbox` | `sb-openapi.dnse.com.vn` |

What signs, sizes, sends, cancels and reads an order of a venue is in `shared/<venue>/`, once. A package
cannot import from another package, so it holds a copy: a folder `_<venue>` below its `src/`. The tests that
the four share are in `shared/kit/`, with a copy `tests/_kit` in each entry; no package contains it.

* Change `shared/`, never a copy, then run `make vendor` (`scripts/vendor.py`): it writes every copy again.
* `make check` compares each copy byte for byte and names a file that differs, is missing or is extra. A change
  of `shared/<name>/` checks every entry that holds a copy of it.
* `shared/<venue>/fixtures/requests.json` holds every request that the core's class made before the venue code
  left the core, with a made-up key and a fixed clock. It is never written again.
  `python scripts/save_requests.py --check` compares the requests of the four demo connectors of this repository
  with it, and so do each connector's own tests. Nothing of a venue is taken from the core.

### The legacy packages

Seven packages predate the namespace. They keep their distribution names, connector ids, source ids
and algorithm names, and are owned by `equitysi`:

| Entry | Distribution | Registers |
|---|---|---|
| `connector/equitysi/connectors` | `vector-trading-connectors` | connectors `binance`, `bybit`, `dnse`, `okx`, `ssi` |
| `execution/equitysi/iceberg` | `equitysi.iceberg` | algorithm `iceberg` |
| `dataset/equitysi/okx` | `vth-data-okx` | source `okx` |
| `dataset/equitysi/bybit` | `vth-data-bybit` | source `bybit` |
| `dataset/equitysi/hyperliquid` | `vth-data-hyperliquid` | source `hyperliquid` |
| `dataset/equitysi/dex` | `vth-data-dex` | source `dex` |
| `dataset/equitysi/vietnam-ssi` | `vth-data-vietnam-ssi` | source `vietnam` |

`execution/equitysi/iceberg` is the former `execution/exec` (`vector-trading-exec` 0.1.0)
re-released as the namespaced package `equitysi.iceberg` 0.2.0, with the same algorithm, name and
options; do not install both, they register the same name. Each package keeps its own `CHANGELOG.md`;
the first two also have an `AGENTS.md`: read it before you change them. The package page of a data
source is its `docs/PACKAGE.md`.

## Add an entry

1. Start it from its template, at the repository root:
   `make new TYPE=<profile|execution-profile|connector|dataset|execution|page|harness> OWNER=<login> SLUG=<name>`.
   It copies `_template/<kind>/` to `<kind>/<login>/<name>/` and writes your identity in the files
   and the package folder. Each template has a `README.md` (what the kind is and how to
   contribute), guides in `docs/` and an agent skill, `.agents/skills/<kind>-developer/SKILL.md`:
   the contract, the built-ins to prefer, the checks and the definition of done.
2. Write the code and the manifest in `src/` (a package: `pyproject.toml` beside it; an execution
   profile: its one file, and no code), and
   `README.md`, the plugin's page in vth: front matter with `kind`, `title`, `summary` (140
   characters at most), `tags`, `license`, `support_url`, a `changelog` note for every version (the
   version quoted), and an optional `cover` and `screenshots` (`{file: assets/<name>.webp, alt:
   ...}`, 1280x720, WebP, PNG or JPEG); then markdown for the person who installs it, with your own
   pictures from `assets/` where they belong, no HTML and links only to `https://` URLs. The text
   and the picture of the template are placeholders: `make check` fails on them (ENT-PLACEHOLDER)
   until they are your own.
3. `make check` in the entry's folder (or `make check TYPE=<kind> ENTRY=<folder>` at the root)
   until it passes, then `make build`.
4. Open a pull request from a branch that touches only your path. Its author must be the owner
   of every path it changes. Do not edit `index.json`.
5. On merge, the catalog workflow adds your version's line to `index.json`.

A dataset and an execution algorithm are Python only: the core's PY-ONLY rule refuses compiled
code, and nothing is built for a platform.

A chat harness holds no program: the person installs it and signs in to it, and vth starts it. The
class in the entry only says with which words the program is started and what its output means, so it
starts no process, reads no file and opens no connection. Its `hosts` is empty, and its `sends` says
what the program sends, and to whom.

An execution profile holds no code, no host and no credential, so installing one runs nothing. Its one
file, `src/execution-profile.yaml`, is the manifest and the whole plugin. Every field is written, and
the file is refused, with the field named, when it is incomplete or contradicts itself.

## Catalog

`index.json` (schema `vth.plugin.catalog.v4`) has one line per entry: `id`, `kind`, `owner`,
`name`, `package` (a package's distribution name), `title`, `tier` (derived from the owner),
`runtime` (a page), `latest`, every version with its `commit` (the first 27 also name the `folder`
they were released in; `built_in` for a built-in profile) and `yanked`, and the listing (`summary`,
`tags`, `license`, `support_url`, `cover` and `screenshots` with their sha256 and size, `hosts`,
`permissions`). It also has `revision` (one more at every write) and `generated_at`.

Version 4 is version 3 with the later kinds `harness` and `execution-profile`; the lines of the other
kinds have the same fields. The scripts read both and write version 4, so the first run of the workflow
after they came to `main` turns a version 3 file into version 4 and changes no line of it. Until then
`make check` passes on the version 3 file: no pull request writes the step. A vth that is too old for version 4 refuses the catalog and asks
for a newer vth; one that reads it leaves out a line of a kind it does not know. This repository may
hold no such line: the checks and the generator refuse it.

**Only the `catalog` workflow writes it.** On every push to `main` it runs
`python scripts/build_catalog.py`, which adds a line for each version a manifest states and the
catalog does not list (its commit is the last one on `main` that touched the entry), recomputes
`latest`, reads the listing at the commit of `latest`, adds one to `revision`, sets `generated_at`,
checks the result with the core's `parse_catalog` and commits it with the built-in `GITHUB_TOKEN`.
A pull request may change `index.json` only to flip `yanked`.

`releases.json` (schema `vth.plugin.releases.v1`) says when each version was released:
`{"released": {"<id>": {"<version>": "2026-12-14T13:36:40Z"}}}`, in UTC. The same run writes it
(`scripts/build_releases.py`), also when `index.json` is up to date; it is a file of its own because the
core refuses a catalog with a key it does not know. A version that is new in the run gets the
`generated_at` of `index.json`. One released before the file existed has the committer time of the first
commit on `main` whose `index.json` lists it, and one in the very first `index.json` that of its own
`commit`. The commit of a run is made a second or two after its `generated_at`, so for a new version the
check expects the time that was written in that commit, not the time of the commit. A built-in profile has
no time. A written time never changes, an entry that changed its id keeps its times (`former_names`), and
no pull request edits the file. The script needs the whole history: in a shallow clone, or when a commit is
missing, it stops, writes nothing and names `git fetch --unshallow`.

### Release a version

The version is written once, in the manifest: `[project].version`, or `version` in `vth-plugin.json`,
`profile.yaml`, `execution-profile.yaml` or `dataset.json`. To release, raise it, change `src/`, add
the version's note to `changelog` in `README.md`, and merge. The commit on `main` is the release. The
catalog workflow writes it to `index.json` and sets the tag `<kind>/<owner>/<name>/v<version>`.

A released version never changes: `make check` compares `src/` with the released commit; in the file
of an execution profile every byte counts, a comment included. Tests, docs, the README and pictures
may change at any time; people see a changed README with the next release.

The first 27 versions were released as folders named after the version. Their lines name that folder
and the commit `6ffaeb7`, so they install as before.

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
make install                                         # the core, pytest, jsdom (npm ci) and the market data
VT_CORE_PATH=<a vth checkout> make install-core      # that core instead; `make install-market-data` once beside it
make check TYPE=dataset ENTRY=dataset/<login>/<name> # one entry (STATIC=1: run none of its code)
make check                                           # the catalog, and every entry changed since BASE
make build TYPE=dataset ENTRY=dataset/<login>/<name> # build it as `vth plugins install` does
make new TYPE=dataset OWNER=<login> SLUG=<name>      # a new entry from its template
make vendor                                          # write the copies of shared/ again
make install-connectors && make check-connectors     # the gate of connector/equitysi/connectors, see below
make install-legacy && make check-all                # everything, the legacy packages' gates included
```

`make check-connectors`, and so `make check-legacy` and `make check-all`, needs a second checkout of the core:
release 0.1.2 of the live connectors, which the tests of the update start from, runs only on a core that
has the venue code. The environment variable `VTH_CORE_WITH_VENUES` names its folder, as a full path:

```bash
git clone https://github.com/EquitySI/vth <folder>
git -C <folder> checkout --detach 1921e319256af62cad7bb2dcc6cd33c4b274be5b
VTH_CORE_WITH_VENUES=<folder> make check-connectors
```

Nothing is built there. Without the variable, or with a checkout at another commit, the command stops and
prints these lines.

`make check TYPE=<kind> ENTRY=<folder>` (`scripts/check_entry.py`) runs, on one entry:

* the core checker, `python -m vector_trading.extensions.check` (entry, manifest, syntax, contract,
  hard-coded hosts and orders, secrets; each finding names its rule). It compares a released version
  with its commit in `index.json` (ENT-RELEASED) and refuses a folder named after a version
  (ENT-VERSION-FOLDER). With `--repository DIR` the script checks a plugin's own repository: the
  entry is its root and its releases are its tags;
* the core's logic check, `python -m vector_trading.extensions.logic`, for a kind that has rules
  (Spec 43 section 5). You write no proof:

  | Kind | Rules | What the core does |
  |---|---|---|
  | `connector` | PKG-CON-R1, PKG-CON-R2 | it runs every behaviour of its contract on the connector, with the package's own contract class and mock venue and without a network, and counts the writes of 1,000 submits. A suite may define only the members in the core's `CONTRACT_HOOKS`, such as `make_connector`; it overrides and skips no behaviour, and an order is sent at most once |
  | `execution` | PKG-EXE-R1 to R3 | the code answers 1,000 drawn orders in a process of its own, and the core judges the answers |
  | `harness` | PKG-HAR-R1 to R3 | the class answers the saved turns and drawn ones in a process of its own: the same words for the same turn, a reader that never raises and gives one answer or one reason, and nothing asked for that the manifest does not state |
  | `profile` | PKG-PRO-R1 | it compares lot, tick, minimums, fees and leverage with the ranges that its money rules are proved over; no code runs |

  A broken rule fails the entry and is named with what broke it; so does a rule that is not proved
  because the check could not run. A profile's number that no rule covers yet is shown as `not
  claimed` and fails nothing. The last line has the seed that repeats the run. `STATIC=1` runs no
  code, so it prints `not proved: --static runs no code` and says nothing about the rules;
* the entry's own tests: `pytest` for a package, `node --test` for a page;
* for a page, the page in the mock host (`scripts/js-host/host.mjs`): jsdom, offline, the
  host's own shim and fixture answers. It fails when the page throws, does not call
  `vth.ui.setStatus` with a valid state within 2 s, calls a host method its permissions do not
  open, or uses fetch, WebSocket, XMLHttpRequest, EventSource, sendBeacon, `import()` or
  `window.open` to an origin `connect` does not list. A worker page runs in the core's worker mock
  host instead.

Every entry is checked as git publishes it: a copy of the files git tracks or would track, so
caches and `*.egg-info` are left out. A template is checked as the entry of its example identity,
where the placeholder rule does not apply, and the logic check does not judge it. The seven legacy packages are judged by the core
checker like any entry; their lint, types and tests run in their own gates (`make check-legacy`).
A finding that no change of the entry may fix now (the money-path packages, a core rule that needs a
change) is a named exception in `KNOWN` of
`scripts/check_entry.py`, with its reason; `make check` prints it as a note. One for a copy of `shared/`
(`KNOWN_EXACT`) names the exact host, link or line and covers one finding: another one in the same file
fails, and so does an exception whose finding is gone. A logic rule that a
released entry is known to break is a mark of the maintainers in `scripts/logic_known.json`: `entry`,
`version`, `rule`, `issue` (its link) and `tree`, the git tree hash of the entry's code
(`git rev-parse <commit>:<entry>/src`). `make check` shows it with its link. It counts for a broken
rule only, never for one that is not proved, and only while the code has that hash, so a new or
changed entry is always judged in full. Without `ENTRY`,
`make check` checks every entry a path changed since `BASE` touches (committed or not), and every
template when the checker changed. `make build` (`scripts/build_entry.py`) installs a package from a
copy of its folder with the installer's own command into a stage and judges it with the core's
public stage check (`vector_trading.services.plugin_stage.check_stage`: the stage rule, then every
entry point loaded in a new process), and parses the manifest of a copy kind. It writes nothing into
the repository.

`make check-catalog` runs:

* `python scripts/vendor.py --check`: every copy of `shared/` equals its source;
* `python scripts/validate_catalog.py --base <BASE> [--author <AUTHOR>]`: `index.json` as the
  core parses it; each version's commit exists, is reachable from `main` and holds the manifest with
  that name, version and kind; every line has its entry; every entry is `<kind>/<owner>/<name>` with
  a valid owner and name (no reserved owner, no name that repeats its owner) and a `README.md` that
  passes the entry template; a stated version that is not listed is higher than every listed one; the
  catalog as it would be after the merge parses (one owner uses a name for one kind, no former name
  another plugin has); no entry file still holds a template placeholder; no file is over 5 MB; no two
  package names collide for pip; `releases.json` names only versions that `index.json` lists; and, since
  `BASE` (default `origin/main`), `index.json` only flips `yanked` and `releases.json` does not change. With
  `AUTHOR=<login>` (CI sets the pull request's author) every changed path must belong to the author:
  `<kind>/<owner>/...` to that login, `equitysi` paths and every other path to a login
  of `.github/MAINTAINERS` as it is at the base;
* `python scripts/build_catalog.py --check --ref <BASE>`: every version released at `BASE` has
  its line and `index.json` and `releases.json` are what the generator writes;
* `pytest tests scripts/tests`: the rules above on small git repositories built in a temporary
  folder, and `make new`, `make check`, `make build` and the mock host on copies of the templates.

Each exits 0 when valid and 1 when not, one line per problem. They run `git` read-only and open
no network connection.

CI (`.github/workflows/check.yml`) runs the checks job (`make check` with the pull request's
base and author, then `make check-entries build`) and one job per group of legacy packages
(connectors, iceberg, data). Every job installs the core from the public `EquitySI/vth` at
`CORE_REVISION` (`.github/actions/install-core` caches pip's build of it by that commit) and
needs no secret; every workflow but `catalog` has `permissions: contents: read`.

`pytest.ini` and `conftest.py` at the root let one `pytest` process run the legacy package
suites (`make test`). The `.github/workflows/` folder inside
`connector/equitysi/connectors` is the old repository's own, kept so the history
reads straight through; GitHub runs only the workflows at the root of this repository.
