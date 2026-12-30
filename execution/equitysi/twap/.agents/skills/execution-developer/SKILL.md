---
name: execution-developer
description: Build or change a vth community execution entry in this folder, from the template to a pull request that `make check` passes. Use when asked to write, fix or release this entry.
---

# execution-developer

## Purpose

An execution plugin is a Python package with one execution algorithm: it splits a parent order into
child orders over time. The runtime of vth sends the children; the algorithm only decides. It lives
in `execution/<owner>/<name>/` of EquitySI/vth-community. `vth plugins install` installs it after
the repository's checks pass.

## When to use

- You are asked to build, change, fix or release this execution entry.
- You are starting a new execution: run `make new TYPE=execution OWNER=<login> SLUG=<name>` at the
  repository root first. It copies `_template/execution` and writes your identity.

## The contract

Files: `pyproject.toml` (`[tool.vth] kind = "execution"`, one entry point in
`vector_trading.execution`), `src/vth/community_<owner_>/<name_>/__init__.py`,
`tests/test_contract.py`.

- One class with `name` (lower-case letters, digits, hyphens; not a built-in name), `version`,
  `options_schema`, `contract_revision = EXEC_CONTRACT_REVISION` and `plan_with_history`.
- `validate(parent, constraints)` raises `ExecutionParam` naming the field it refuses.
- `plan(parent, constraints)` returns the `Slice`s; `decide(snapshot, state)` returns a `Decision`:
  `Send`, `Wait` or `Finish`.
- It is pure: no clock (the snapshot carries `at`), no network, no file, no random. `lint_algo`
  refuses imports of `vector_trading.connectors`, `httpx`, `socket`, `time` and `random`.
- Python only: no compiled code (the core's PY-ONLY rule).
- The algorithm name keeps your login in front: all installed plugins of a kind share one list. The
  plugin's own name does not.

The code is in `src/`, and no folder is named after a version: the version is a value in the
manifest.

Every entry also has `README.md`, the plugin's page in vth: YAML front matter (`kind`, `title`, a
`summary` of 140 characters at most, `tags`, `license`, `support_url`, a `changelog` note for every
version, and optional `cover` and `screenshots`, 1280x720) and markdown for the person who installs
the plugin, with pictures from `assets/` where they belong (no HTML, links only `https://`).
`docs/CONTRIBUTING.md` has the layout, the picture limits and the release steps, and
`docs/ALGORITHM.md` the details of this kind.

## Start

1. Read this file, the repository's `AGENTS.md`, `docs/` and the template's code comments.
2. `make new TYPE=execution OWNER=<login> SLUG=<name>`. The owner is your GitHub login in lower
   case. The name does not repeat it: vth shows `<owner>/<name>`. A pull request may only touch
   folders of its author's login.
3. `make check TYPE=execution ENTRY=execution/<login>/<name>` fails on the placeholder rule
   (ENT-PLACEHOLDER). That is expected until step 4 of Build it.

## Build it

1. Change the example behaviour to yours, smallest step first, and keep `make check` green after
   each step.
2. Replace every value that names the example (the vendor, host or market) with yours.
3. Write the tests for what you added.
4. Replace every placeholder mark of the template (ENT-PLACEHOLDER names each file): the `summary`
   and every section of `README.md`, and the picture `assets/example.webp`.
5. For a new version, raise `[project].version` in `pyproject.toml`, change `src/`, and add its note
   to `changelog` in `README.md`. After the merge the catalog workflow records that commit as the
   release and tags it.

## Prefer built-ins

- `market` and `limit` ship in the core (`vector_trading.services.execution.algos.BUILTIN_ALGOS`).
  `best-bid-ask`, `twap`, `vwap` and `iceberg` are plugins of this repository, in
  `execution/equitysi/<name>`. If one of them, or a preset of its options, does the job, use it: do
  not write a new algorithm.
- Reuse the core's types (`Child`, `Slice`, `Send`, `Wait`, `Finish`, `PriceRule`) and its rounding
  to `constraints.step_size`; do not reimplement them.

## Checks

`make check TYPE=execution ENTRY=<folder>` (or `make check` in the entry folder) runs:

- the core checker, `python -m vector_trading.extensions.check`: entry, manifest, syntax,
  contract, hard-coded hosts and orders, secrets;
- pytest: `tests/test_contract.py` runs the core's algorithm contract and the behaviours of the
  example.

Its rules are listed with their fixtures in the core (`vector_trading/extensions/rules.py`). Each
finding names its rule, file and line. Fix the cause; there is no ignore comment.

## Commands

| Command | Does |
|---|---|
| `make new TYPE=execution OWNER=<login> SLUG=<name>` | the entry from its template (repository root) |
| `make check` | every check of this entry (entry folder) |
| `make check-static` | the checks that run none of its code |
| `make build` | the entry built and loaded as `vth plugins install` does |
| `make check` (repository root) | the catalog and every entry your branch changed |

## Do not

- This is a money path: a change to what the algorithm sends needs a test that replays it. Use
  `Decimal` for every quantity and price.
- Do not read a clock, the network, a file or an environment variable in the algorithm.
- Do not send an order yourself, and do not import a connector.
- Do not take a built-in name (W-BUILTIN-ALGO warns).
- Do not change `src/` of a released version without a new version number, and do not make a folder
  named after a version.
- Do not edit `index.json`: the catalog workflow writes it after the merge.
- Do not touch another owner's folder, `_template/`, `scripts/` or `.github/` in an entry's pull
  request.
- Do not add a secret, a token or a credential anywhere. CI needs none.

## Definition of done

- `make check TYPE=execution ENTRY=<folder>` exits 0 with no placeholder left.
- `make build TYPE=execution ENTRY=<folder>` exits 0.
- Every behaviour you added has a test, and `README.md` has the version's `changelog` note and shows
  the screen as it is now.
- `git status` shows only files in your entry's folder.

## PR

- One entry per pull request, from a branch of your fork, opened by the owner's login.
- Title: `feat(execution/<owner>/<name>): <what it adds>`. The body says what it does, which hosts it
  reaches and what it sends there, and pastes the `make check` summary.
- CI (`.github/workflows/check.yml`) runs the same `make check` with no secret. A maintainer
  reviews and merges; the catalog line appears after the merge.
