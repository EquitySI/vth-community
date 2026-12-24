---
name: profile-developer
description: Build or change a vth community profile entry in this folder, from the template to a pull request that `make check` passes. Use when asked to write, fix or release this entry.
---

# profile-developer

## Purpose

A profile is a market profile for vth: the trading rules of one market (sessions, lot size, tick
size, fees, leverage) that backtests and the runtime use. It lives in `profile/<owner>/<name>/` of
EquitySI/vth-community. `vth plugins install` installs it after the repository's checks pass.

## When to use

- You are asked to build, change, fix or release this profile entry.
- You are starting a new profile: run `make new TYPE=profile OWNER=<login> SLUG=<name>` at the
  repository root first. It copies `_template/profile` and writes your identity.

## The contract

Files: `src/profile.yaml`.

- `profile.yaml`: `schema: vth.profile.v1`, `profile` (the `MarketProfile` setup
  object of kind `spot`, `stock` or `future`), a markdown `description` and a `changelog` with a
  note for the version.
- `profile.market_id` (`[a-z0-9_]`) is not a built-in profile's id. `vth profiles validate
  <market_id>` checks the setup object.
- A catalog profile is self-contained: no `extends`.

The code is in `src/`, and no folder is named after a version: a version is a release tag.
Entries the catalog already lists keep the former version folder until
EquitySI/vth-community#40 and #41; the catalog takes a new entry with `src/` after #40.

Every entry also has `README.md`: YAML front matter (`kind`, `title`, a `summary` of 140
characters at most, `tags`, `license`, `support_url`, a `changelog` note for every version, and an
optional `cover` and `screenshots` in `assets/`, 1280x720) and a markdown description (no HTML,
images only from `assets/`, links only `https://`). `docs/CONTRIBUTING.md` has the layout and
`docs/PROFILE.md` the details of this kind.

## Start

1. Read this file, the repository's `AGENTS.md`, `docs/` and the template's code comments.
2. `make new TYPE=profile OWNER=<login> SLUG=<name>`. The owner is your GitHub login in lower case.
   A pull request may only touch folders of its author's login.
3. `make check TYPE=profile ENTRY=profile/<login>/<name>` fails on the placeholder rule
   (ENT-PLACEHOLDER). That is expected until step 4 of Build it.

## Build it

1. Change the example behaviour to yours, smallest step first, and keep `make check` green after
   each step.
2. Replace every value that names the example (the vendor, host or market) with yours.
3. Write the tests for what you added.
4. Replace every placeholder mark of the template (ENT-PLACEHOLDER names each file): the
   `summary` and the description in `README.md`.
5. For a new version, change `src/profile.yaml`, and add the version's note to its `changelog` and
   to `changelog` in `README.md`: the newest note is the version. A version is a release tag; no
   folder is copied. The catalog workflow adds the version's line after the merge.

## Prefer built-ins

- The core ships `binance_spot`, `binance_perp`, `vn_stock_hose`, `vn_stock_hnx`, `vn_stock_upcom`
  and `vn_futures_vn30` (`vector_trading/profiles`), listed here as `profile/equitysi/*`. If one
  fits, use it; do not copy it under a new id.

## Checks

`make check TYPE=profile ENTRY=<folder>` (or `make check` in the entry folder) runs:

- the core checker, `python -m vector_trading.extensions.check`: entry, manifest, syntax,
  contract, hard-coded hosts and orders, secrets;
- the core's profile loader over `src/profile.yaml`.

Its rules are listed with their fixtures in the core (`vector_trading/extensions/rules.py`). Each
finding names its rule, file and line. Fix the cause; there is no ignore comment.

## Commands

| Command | Does |
|---|---|
| `make new TYPE=profile OWNER=<login> SLUG=<name>` | the entry from its template (repository root) |
| `make check` | every check of this entry (entry folder) |
| `make check-static` | the checks that run none of its code |
| `make build` | the entry built and loaded as `vth plugins install` does |
| `make check` (repository root) | the catalog and every entry your branch changed |

## Do not

- Do not copy a built-in profile under a new id.
- Do not change `src/` of a released version without a new version, and do not make a folder named
  after a version.
- Do not edit `index.json`: the catalog workflow writes it after the merge.
- Do not touch another owner's folder, `_template/`, `scripts/` or `.github/` in an entry's pull
  request.
- Do not add a secret, a token or a credential anywhere. CI needs none.

## Definition of done

- `make check TYPE=profile ENTRY=<folder>` exits 0 with no placeholder left.
- `make build TYPE=profile ENTRY=<folder>` exits 0.
- Every behaviour you added has a test, and `README.md` has the version's `changelog` note.
- `git status` shows only files in your entry's folder.

## PR

- One entry per pull request, from a branch of your fork, opened by the owner's login.
- Title: `feat(profile/<owner>/<name>): <what it adds>`. The body says what it does, which hosts it
  reaches and what it sends there, and pastes the `make check` summary.
- CI (`.github/workflows/check.yml`) runs the same `make check` with no secret. A maintainer
  reviews and merges; the catalog line appears after the merge.
