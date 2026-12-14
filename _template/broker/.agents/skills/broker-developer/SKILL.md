---
name: broker-developer
description: Build or change a vth community broker entry (a broker connector) in this folder, from the template to a pull request that `make check` passes. Use when asked to write, fix or release this entry.
---

# broker-developer

## Purpose

This entry is a broker connector: a Python class that trades one venue's LIVE environment. It lives in `broker/<owner>.<slug>` of EquitySI/vth-community. `vth plugins
install` installs it after the repository's checks pass.

## When to use

- You are asked to build, change, fix or release this broker entry.
- You are starting a new broker entry: run `make new TYPE=broker OWNER=<login> SLUG=<slug>` at
  the repository root first. It copies `_template/broker` and writes your identity.

## The contract

Files: pyproject.toml (`[tool.vth] kind = "connector"`, `hosts`, `sends`, `credentials`, one entry point in `vector_trading.connectors`), src/vth/community_<owner_>/<slug_>/__init__.py, tests/test_contract.py.

- A connector class with `id`, `name`, `version`, `description`,
  `contract_revision = 2`, `capabilities`, `hosts` and `base_urls` per `Environment`.
- A community connector serves LIVE only, under the venue's own id. The core ships the sandbox
  halves (`<venue>-sandbox`).
- The template starts as the core's `FakeConnector` under your id, so every contract test passes
  from the first commit. Then change the base class to
  `vector_trading.extensions.contracts.Connector` and write each `async` method against the venue
  through the core's `Http`.
- Every base URL is on a host in `hosts`; any other host is refused.

Every entry also has `entry.json` (`schema: "vth.entry.v1"`, a title, a summary of 140
characters at most, the `vth-community` tag, a license and alt texts), `DESCRIPTION.txt`,
`CHANGELOG.md`, `LICENSE` and three images in `assets/`. The images are a cover and two
screenshots, WebP, PNG or JPEG, 1280x720 each, cover at most 300 KB, each screenshot at most
400 KB.

## Start

1. Read this file, the repository's `AGENTS.md` and the template's code comments.
2. `make new TYPE=broker OWNER=<login> SLUG=<slug>`. The owner is your GitHub login in lower
   case. A pull request may only touch folders of its author's login.
3. `make check TYPE=broker ENTRY=broker/<owner>.<slug>` fails on the placeholder rule (ENT-PLACEHOLDER). That is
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

- The core ships the `binance`, `bybit`, `okx` and `dnse` venues
  (`vector_trading.connectors.venues`) and the `vth_connectors` legacy package. Do not write a
  connector for a venue the core already trades.
- Use the core's models (`vector_trading.connectors.models`: `Environment`, `Fill`, ...), its
  credential handling (`vector_trading.connectors.auth`) and its `Http`. Do not reimplement
  retries, rate limits or the fill journal.

## Checks

`make check TYPE=broker ENTRY=<folder>` (or `make check` in the entry folder) runs:

- the core checker, `python -m vector_trading.extensions.check`: entry, manifest, syntax,
  contract, hard-coded hosts and orders, secrets;
- pytest: `tests/test_contract.py` runs the core's connector contract suite against the class, offline.

Its rules are listed with their fixtures in the core (`vector_trading/extensions/rules.py`). Each
finding names its rule, file and line. Fix the cause; there is no ignore comment.

## Commands

| Command | Does |
|---|---|
| `make new TYPE=broker OWNER=<login> SLUG=<slug>` | the entry from its template (repository root) |
| `make check` | every check of this entry (entry folder) |
| `make check-static` | the checks that run none of its code |
| `make build` | the wheel, installed and loaded as `vth plugins install` does |
| `make check` (repository root) | the catalog and every entry your branch changed |

## Do not

- This is a money path. Do not change order, fill, position or balance semantics without a
  replay test, and do not guess decimals: use `Decimal`.
- Do not contact a host `hosts` does not name, and do not log or store a credential.
- Do not ship a sandbox environment; the core owns those.
- Do not edit `index.json`: the catalog workflow writes it after the merge.
- Do not touch another owner's folder, `_template/`, `scripts/` or `.github/` in an entry's pull
  request.
- Do not add a secret, a token or a credential anywhere. CI needs none.

## Definition of done

- `make check TYPE=broker ENTRY=<folder>` exits 0 with no placeholder left.
- `make build TYPE=broker ENTRY=<folder>` exits 0.
- Every behaviour you added has a test, and the CHANGELOG.md has its line.
- `git status` shows only files in your entry's folder.

## PR

- One entry per pull request, from a branch of your fork, opened by the owner's login.
- Title: `feat(broker/<owner>.<slug>): <what it adds>`. The body says what it does, which hosts it
  reaches and what it sends there, and pastes the `make check` summary.
- CI (`.github/workflows/check.yml`) runs the same `make check` with no secret. A maintainer
  reviews and merges; the catalog line appears after the merge.
