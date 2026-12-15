---
name: data-developer
description: Build or change a vth community data entry (a data source) in this folder, from the template to a pull request that `make check` passes. Use when asked to write, fix or release this entry.
---

# data-developer

## Purpose

This entry is a data source: a Python class that downloads bars from one vendor for `vth data`. It lives in `data/<owner>.<slug>` of EquitySI/vth-community. `vth plugins
install` installs it after the repository's checks pass.

## When to use

- You are asked to build, change, fix or release this data entry.
- You are starting a new data entry with a C++ core: run `make new TYPE=data
  TEMPLATE=data-cpp OWNER=<login> SLUG=<slug>` at the repository root first. It copies
  `_template/data-cpp` and writes your identity.

## The contract

Files: pyproject.toml (`[tool.vth] kind = "source"`, `hosts`, `sends`, `credentials`, `adjusted`, one entry point in `vector_trading.sources`), src/vth/community_<owner_>/<slug_>/__init__.py, tests/test_contract.py, tests/fixtures/check.json.

- A `Source` subclass with `id` (lower-case letters, digits, hyphens; not a built-in id),
  `name`, `description`, `notes` and `markets`.
- `plan(request)` splits a `DownloadRequest` into `Chunk`s; `fetch(chunk, request)` returns the
  `Bar`s of one chunk. `Bar.end` is the END of the bar, in UTC, timezone-aware.
- The network is `self.http` only. It retries, spaces requests, checks cancel and refuses any
  host `[tool.vth] hosts` does not name.
- The core builds the polars frame (`datetime`, `symbol`, `open`, `high`, `low`, `close`,
  `volume`), sorts it and writes the dataset. A source never writes a file.
- `adjusted` says whether the prices are adjusted for splits and dividends.
- `tests/fixtures/check.json` holds the vendor's recorded answers that the contract step replays
  offline.

Every entry also has `entry.json` (`schema: "vth.entry.v1"`, a title, a summary of 140
characters at most, the `vth-community` tag, a license and alt texts), `DESCRIPTION.txt`,
`CHANGELOG.md`, `LICENSE` and three images in `assets/`. The images are a cover and two
screenshots, WebP, PNG or JPEG, 1280x720 each, cover at most 300 KB, each screenshot at most
400 KB.

## Native code (C++)

This template puts a C++ core behind the same Python interface: CMakeLists.txt and native/ (the C++ code, its `ctest` test and the module on Python's stable ABI).
`[tool.vth]` says `native = true` and `languages`. The Python package keeps the contract; the
compiled module `_native` sits next to it, and a Python stand-in of the same function lets the
checker's contract step and the tests run from the source folder, where nothing is built. The
tests hold the two to the same answers.

- `make build` builds the wheel with scikit-build-core offline, on Python's stable ABI (`cp311-abi3`), checks
  its file list against the stage rule (only `vth/community_<owner_>/<slug_>/` and the
  dist-info), loads the compiled module in a clean virtual environment, then imports the package
  and loads its entry point from the wheel.
- After the merge the catalog workflow builds the wheels for Linux (x86_64, aarch64), macOS arm64
  and Windows x86_64 from the merged commit, commits them under `wheels/<id>/<version>/` and lists
  them in the catalog line. `vth plugins install` installs the wheel for the person's platform
  and never builds C++ on their machine; a platform with no wheel is refused.
- Every dependency comes from crates.io with its `Cargo.lock` committed (NAT-LOCK, NAT-DEPS), or
  is vendored C++ source in the entry: no git dependency, no other registry, no download.
- A build script or CMake file reaches no network (HC-BUILDNET); native code opens no socket
  unless the entry is a data source or broker whose `hosts` names them (HC-NATIVE-NET).
- The checker builds and tests it (NAT-BUILD): a plain CMake configure and build and `ctest` (the Python module builds only under scikit-build-core).

## Start

1. Read this file, the repository's `AGENTS.md` and the template's code comments.
2. `make new TYPE=data TEMPLATE=data-cpp OWNER=<login> SLUG=<slug>`. The owner is your GitHub login in lower
   case. A pull request may only touch folders of its author's login.
3. `make check TYPE=data ENTRY=data/<owner>.<slug>` fails on the placeholder rule (ENT-PLACEHOLDER). That is
   expected until step 4 of Build it.

## Build it

1. Change the example behaviour to yours, smallest step first, and keep `make check` green after
   each step.
2. Replace every value that names the example (the vendor, host or market) with yours.
3. Write the tests for what you added.
4. Replace every placeholder: `DESCRIPTION.txt`, the `summary` in `entry.json`, and
   `assets/cover.webp`, `assets/shot-1.webp` and `assets/shot-2.webp` with real 1280x720 images
   of your entry. Write alt texts that say what each image shows.
5. Bump `[project].version` in pyproject.toml and add a CHANGELOG.md line for every change; the catalog workflow adds the version's line from the merge commit.

## Prefer built-ins

- The core ships `binance`, `yahoo`, `dnse`, `tradingview` and `synthetic`
  (`vth data sources`). A source with the same id or hosts is warned (W-BUILTIN-SOURCE). Use the
  built-in source, and open an issue on EquitySI/vth if it lacks a market.
- A dataset entry (`datasets/<owner>/<name>`) that names a built-in source is often all you need:
  it needs no code.
- Use `self.http`, `self.check(request)` and the core's `Bar`, `Chunk` and `Market`. Do not add
  a dependency: `dependencies = []`, and the core's environment has httpx and polars.

## Checks

`make check TYPE=data ENTRY=<folder>` (or `make check` in the entry folder) runs:

- the core checker, `python -m vector_trading.extensions.check`: entry, manifest, syntax,
  contract, hard-coded hosts and orders, secrets;
- pytest: `tests/test_contract.py` runs `check_source` and one load over `tests/fixtures/check.json`, offline; record the vendor's real answers there.

Its rules are listed with their fixtures in the core (`vector_trading/extensions/rules.py`). Each
finding names its rule, file and line. Fix the cause; there is no ignore comment.

## Commands

| Command | Does |
|---|---|
| `make new TYPE=data TEMPLATE=data-cpp OWNER=<login> SLUG=<slug>` | the entry from its template (repository root) |
| `make check` | every check of this entry (entry folder) |
| `make check-static` | the checks that run none of its code |
| `make build` | the wheel, installed and loaded as `vth plugins install` does |
| `make check` (repository root) | the catalog and every entry your branch changed |

## Do not

- Do not open a socket, call httpx or requests directly, or contact a host `hosts` does not name
  (HC-NET, HC-URL).
- Do not write files, cache, or read environment variables. A credential is a named
  `credentials` entry that the core supplies.
- Do not put a key or token in the code, the tests or the fixtures (SEC-*).
- Do not edit `index.json`: the catalog workflow writes it after the merge.
- Do not touch another owner's folder, `_template/`, `scripts/` or `.github/` in an entry's pull
  request.
- Do not add a secret, a token or a credential anywhere. CI needs none.
- Do not commit a build folder (`target/`, `build/`) or a wheel: the workflow builds the wheels.

## Definition of done

- `make check TYPE=data ENTRY=<folder>` exits 0 with no placeholder left.
- `make build TYPE=data ENTRY=<folder>` exits 0.
- Every behaviour you added has a test, and the CHANGELOG.md has its line.
- `git status` shows only files in your entry's folder.

## PR

- One entry per pull request, from a branch of your fork, opened by the owner's login.
- Title: `feat(data/<owner>.<slug>): <what it adds>`. The body says what it does, which hosts it
  reaches and what it sends there, and pastes the `make check` summary.
- CI (`.github/workflows/check.yml`) runs the same `make check` with no secret. A maintainer
  reviews and merges; the catalog line appears after the merge.
