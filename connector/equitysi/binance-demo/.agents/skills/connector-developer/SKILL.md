---
name: connector-developer
description: Build or change a vth community connector entry in this folder, from the template to a pull request that `make check` passes. Use when asked to write, fix or release this entry.
---

# connector-developer

## Purpose

This connector is a Python package that trades a venue's demo environment for vth, with test money: it
places and cancels orders and reads balances, positions and fills through the core's connector contract. It
lives in `connector/<owner>/<name>/` of EquitySI/vth-community. `vth plugins install` installs it
after the repository's checks pass.

## When to use

- You are asked to build, change, fix or release this connector entry.
- You are starting a new connector: run `make new TYPE=connector OWNER=<login> SLUG=<name>` at the
  repository root first. It copies `_template/connector` and writes your identity.

## The contract

Files: `pyproject.toml` (`[tool.vth] kind = "connector"`, `hosts`, `sends`, `credentials`, one
entry point in `vector_trading.connectors`), `src/vth/community_<owner_>/<name_>/__init__.py`,
`tests/test_contract.py`.

- A connector class with `id`, `name`, `version`, `description`, `contract_revision = 2`,
  `capabilities`, and `hosts` and `base_urls` per `Environment`.
- This entry serves `SANDBOX` only, under `binance-demo` and `binance-sandbox`: the core's table of the connectors
  that may order names this package for these ids.
- The class holds only its id, name, environment, base URL, sign-in steps, capabilities and notes. What
  signs, sizes, sends, cancels or reads is in `_binance/`, a copy of `shared/binance/`. Never edit the copy:
  change `shared/binance/` and run `make vendor` at the repository root. The same holds for `tests/_kit/` and
  `shared/kit/`.
- Every base URL is on a host in `hosts`; any other host is refused. `credentials` names every field
  the connector asks the account for.
- The connector id never changes: the accounts and the core's table name it.

The code is in `src/`, and no folder is named after a version: the version is a value in the
manifest.

Every entry also has `README.md`, the plugin's page in vth: YAML front matter (`kind`, `title`, a
`summary` of 140 characters at most, `tags`, `license`, `support_url`, a `changelog` note for every
version, and optional `cover` and `screenshots`, 1280x720) and markdown for the person who installs
the plugin, with pictures from `assets/` where they belong (no HTML, links only `https://`).
`docs/CONTRIBUTING.md` has the layout, the picture limits and the release steps, and
`docs/CONNECTOR.md` the details of this kind.

## Start

1. Read this file, the repository's `AGENTS.md`, `docs/CONNECTOR.md` (the parts, the rules and their tests) and
   `_binance/NOTES.md` (the venue pages the code follows).
2. `make check TYPE=connector ENTRY=connector/equitysi/binance-demo` at the repository root must pass before you change
   anything.

## Build it

1. Write the test first. A rule of `docs/CONNECTOR.md` that you touch needs its allowed and its refused case.
2. Change the class here, or `shared/binance/` and then `make vendor`. The legacy package and the other demo
   connectors of the venue use the same shared code: check every entry that `make check` names.
3. `python scripts/save_requests.py --check` must pass. A request that changes needs a maintainer's review; never write
   `requests.json` again to make a test pass.
4. For a new version, raise `[project].version` in `pyproject.toml` and `version` of the class, change `src/`, and
   add its note to `changelog` in `README.md`. After the merge the catalog workflow records that commit as the
   release and tags it.

## Prefer built-ins

- The core has no venue code: every venue is a package, such as `connector/equitysi/okx-sandbox` and
  the legacy package `connector/equitysi/connectors`. A connector that places orders needs a row in
  the core's table first (`ORDER_ROWS` in `vector_trading/connectors/demo_guard.py`, EquitySI/vth#1189);
  one that only reads needs none.
- Use the core's models (`vector_trading.connectors.models`: `Environment`, `Fill`, ...), its
  credential handling (`vector_trading.connectors.auth`) and its `Http`. Do not reimplement retries,
  rate limits or the fill journal.

## Checks

`make check TYPE=connector ENTRY=<folder>` (or `make check` in the entry folder) runs:

- the core checker, `python -m vector_trading.extensions.check`: entry, manifest, syntax,
  contract, hard-coded hosts and orders, secrets;
- pytest: `tests/test_contract.py` runs the core's connector contract suite against the class,
  offline.

Its rules are listed with their fixtures in the core (`vector_trading/extensions/rules.py`). Each
finding names its rule, file and line. Fix the cause; there is no ignore comment.

## Commands

| Command | Does |
|---|---|
| `make new TYPE=connector OWNER=<login> SLUG=<name>` | the entry from its template (repository root) |
| `make check` | every check of this entry (entry folder) |
| `make check-static` | the checks that run none of its code |
| `make build` | the entry built and loaded as `vth plugins install` does |
| `make vendor` (repository root) | every copy of `shared/` written again |
| `make check` (repository root) | the catalog and every entry your branch changed |

## Do not

- This is a money path. Do not change order, fill, position or balance semantics without a replay
  test, and do not guess decimals: use `Decimal`.
- Do not contact a host `hosts` does not name, and do not log or store a credential.
- Do not add a live host or a live environment, and do not send an order to a sandbox: only a person runs
  `docs/SANDBOX_PROOF.md`.
- Do not put a real key, account or venue answer in the tests: fake values only.
- Do not change `src/` of a released version without a new version number, and do not make a folder
  named after a version.
- Do not edit `index.json`: the catalog workflow writes it after the merge.
- Do not touch another owner's folder, `_template/`, `scripts/` or `.github/` in an entry's pull
  request.
- Do not add a secret, a token or a credential anywhere. CI needs none.

## Definition of done

- `make check TYPE=connector ENTRY=<folder>` exits 0 with no placeholder left.
- `make build TYPE=connector ENTRY=<folder>` exits 0.
- Every behaviour you added has a test, and `README.md` has the version's `changelog` note and shows
  the screen as it is now.
- `git status` shows only files in this entry's folder, and in `shared/` with its copies when you changed that.

## PR

- One entry per pull request, from a branch of your fork, opened by the owner's login.
- Title: `feat(connector/<owner>/<name>): <what it adds>`. The body says what it does, which hosts it
  reaches and what it sends there, and pastes the `make check` summary.
- CI (`.github/workflows/check.yml`) runs the same `make check` with no secret. A maintainer
  reviews and merges; the catalog line appears after the merge.
