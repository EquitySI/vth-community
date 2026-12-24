---
name: dataset-developer
description: Build or change a vth community dataset entry in this folder, from the template to a pull request that `make check` passes. Use when asked to write, fix or release this entry.
---

# dataset-developer

## Purpose

A dataset is market data for vth. This template is a data source: a Python package that downloads
bars from one vendor, which vth stores as a dataset on the user's machine. A dataset may instead be
a recipe (`dataset.json`) that names a built-in source and holds no code: see `docs/RECIPE.md`. It
lives in `dataset/<owner>/<name>/` of EquitySI/vth-community. `vth plugins install` installs it
after the repository's checks pass.

## When to use

- You are asked to build, change, fix or release this dataset entry.
- You are starting a new dataset: run `make new TYPE=dataset OWNER=<login> SLUG=<name>` at the
  repository root first. It copies `_template/dataset` and writes your identity.

## The contract

Files: `pyproject.toml` (`[tool.vth] kind = "source"`, `hosts`, `sends`, `credentials`,
`adjusted`, one entry point in `vector_trading.sources`),
`src/vth/community_<owner_>/<name_>/__init__.py`, `tests/test_contract.py`,
`tests/fixtures/check.json`.

- A `Source` subclass with `id` (lower-case letters, digits, hyphens; not a built-in id), `name`,
  `description`, `notes` and `markets`.
- `plan(request)` splits a `DownloadRequest` into `Chunk`s; `fetch(chunk, request)` returns the
  `Bar`s of one chunk. `Bar.end` is the END of the bar, in UTC, timezone-aware.
- The network is `self.http` only. It retries, spaces requests, checks cancel and refuses any host
  `[tool.vth] hosts` does not name.
- The core builds the polars frame (`datetime`, `symbol`, `open`, `high`, `low`, `close`, `volume`),
  sorts it and writes the dataset. A source never writes a file.
- `adjusted` says whether the prices are adjusted for splits and dividends.
- `tests/fixtures/check.json` holds the vendor's recorded answers that the contract step replays
  offline.
- Python only: no compiled code (the core's PY-ONLY rule).

The code is in `src/`, and no folder is named after a version: a version is a release tag.
Entries the catalog already lists keep the former version folder until
EquitySI/vth-community#40 and #41; the catalog takes a new entry with `src/` after #40.

Every entry also has `README.md`: YAML front matter (`kind`, `title`, a `summary` of 140
characters at most, `tags`, `license`, `support_url`, a `changelog` note for every version, and an
optional `cover` and `screenshots` in `assets/`, 1280x720) and a markdown description (no HTML,
images only from `assets/`, links only `https://`). `docs/CONTRIBUTING.md` has the layout and
`docs/SOURCE.md`, `docs/RECIPE.md` the details of this kind.

## Start

1. Read this file, the repository's `AGENTS.md`, `docs/` and the template's code comments.
2. `make new TYPE=dataset OWNER=<login> SLUG=<name>`. The owner is your GitHub login in lower case.
   A pull request may only touch folders of its author's login.
3. `make check TYPE=dataset ENTRY=dataset/<login>/<name>` fails on the placeholder rule
   (ENT-PLACEHOLDER). That is expected until step 4 of Build it.

## Build it

1. Change the example behaviour to yours, smallest step first, and keep `make check` green after
   each step.
2. Replace every value that names the example (the vendor, host or market) with yours.
3. Write the tests for what you added.
4. Replace every placeholder mark of the template (ENT-PLACEHOLDER names each file): the
   `summary` and the description in `README.md`.
5. For a new version, raise `[project].version` in `pyproject.toml`, change `src/`, and add the
   version's note to `changelog` in `README.md`. A version is a release tag; no folder is copied.
   The catalog workflow adds the version's line after the merge.

## Prefer built-ins

- The core ships `binance`, `yahoo`, `dnse`, `tradingview` and `synthetic` (`vth data sources`). A
  source with the same id or hosts is warned (W-BUILTIN-SOURCE). Use the built-in source, and open
  an issue on EquitySI/vth if it lacks a market.
- A recipe that names a built-in source is often all you need: it needs no code (`docs/RECIPE.md`).
- Use `self.http`, `self.check(request)` and the core's `Bar`, `Chunk` and `Market`. Do not add a
  dependency: `dependencies = []`, and the core's environment has httpx and polars.

## Checks

`make check TYPE=dataset ENTRY=<folder>` (or `make check` in the entry folder) runs:

- the core checker, `python -m vector_trading.extensions.check`: entry, manifest, syntax,
  contract, hard-coded hosts and orders, secrets;
- pytest: `tests/test_contract.py` runs the core's source contract against
  `tests/fixtures/check.json`, offline.

Its rules are listed with their fixtures in the core (`vector_trading/extensions/rules.py`). Each
finding names its rule, file and line. Fix the cause; there is no ignore comment.

## Commands

| Command | Does |
|---|---|
| `make new TYPE=dataset OWNER=<login> SLUG=<name>` | the entry from its template (repository root) |
| `make check` | every check of this entry (entry folder) |
| `make check-static` | the checks that run none of its code |
| `make build` | the entry built and loaded as `vth plugins install` does |
| `make check` (repository root) | the catalog and every entry your branch changed |

## Do not

- Do not open a socket, call httpx or requests directly, or contact a host `hosts` does not name
  (HC-NET, HC-URL).
- Do not write files, cache, or read environment variables. A credential is a named `credentials`
  entry that the core supplies.
- Do not put a key or token in the code, the tests or the fixtures (SEC-*).
- Do not ship data files: a dataset holds the code or the recipe, never the bars.
- Do not change `src/` of a released version without a new version, and do not make a folder named
  after a version.
- Do not edit `index.json`: the catalog workflow writes it after the merge.
- Do not touch another owner's folder, `_template/`, `scripts/` or `.github/` in an entry's pull
  request.
- Do not add a secret, a token or a credential anywhere. CI needs none.

## Definition of done

- `make check TYPE=dataset ENTRY=<folder>` exits 0 with no placeholder left.
- `make build TYPE=dataset ENTRY=<folder>` exits 0.
- Every behaviour you added has a test, and `README.md` has the version's `changelog` note.
- `git status` shows only files in your entry's folder.

## PR

- One entry per pull request, from a branch of your fork, opened by the owner's login.
- Title: `feat(dataset/<owner>/<name>): <what it adds>`. The body says what it does, which hosts it
  reaches and what it sends there, and pastes the `make check` summary.
- CI (`.github/workflows/check.yml`) runs the same `make check` with no secret. A maintainer
  reviews and merges; the catalog line appears after the merge.
