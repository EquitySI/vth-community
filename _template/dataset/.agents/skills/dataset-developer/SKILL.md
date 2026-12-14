---
name: dataset-developer
description: Build or change a vth community dataset entry (a dataset recipe) in this folder, from the template to a pull request that `make check` passes. Use when asked to write, fix or release this entry.
---

# dataset-developer

## Purpose

This entry is a dataset recipe: a JSON file that tells vth which bars to download from which source. It lives in `datasets/<owner>/<name>/<version>` of EquitySI/vth-community. `vth plugins
install` installs it after the repository's checks pass.

## When to use

- You are asked to build, change, fix or release this dataset entry.
- You are starting a new dataset entry: run `make new TYPE=dataset OWNER=<login> SLUG=<name>` at
  the repository root first. It copies `_template/dataset` and writes your identity.

## The contract

Files: <version>/dataset.json.

- One `dataset.json` per version: `schema: "vth.dataset.v1"`, `requests` (each with
  `source`, `market`, `interval`, `symbols` and `start`, optionally `end`), `hosts` (every URL
  the requests reach) and `sends` (what leaves the machine).
- At most 4 requests and 200 symbols. It holds no data, only the recipe; vth downloads on the
  user's machine.
- A released version folder never changes. A fix is a new version folder.

Every entry also has `entry.json` (`schema: "vth.entry.v1"`, a title, a summary of 140
characters at most, the `vth-community` tag, a license and alt texts), `DESCRIPTION.txt`,
`CHANGELOG.md`, `LICENSE` and three images in `assets/`. The images are a cover and two
screenshots, WebP, PNG or JPEG, 1280x720 each, cover at most 300 KB, each screenshot at most
400 KB.

## Start

1. Read this file, the repository's `AGENTS.md` and the template's code comments.
2. `make new TYPE=dataset OWNER=<login> SLUG=<name>`. The owner is your GitHub login in lower
   case. A pull request may only touch folders of its author's login.
3. `make check TYPE=dataset ENTRY=datasets/<owner>/<name>` fails on the placeholder rule (ENT-PLACEHOLDER). That is
   expected until step 4 of Build it.

## Build it

1. Change the example behaviour to yours, smallest step first, and keep `make check` green after
   each step.
2. Replace every value that names the example (the vendor, host or market) with yours.
3. Write the tests for what you added.
4. Replace every placeholder: `DESCRIPTION.txt`, the `summary` in `entry.json`, and
   `assets/cover.webp`, `assets/shot-1.webp` and `assets/shot-2.webp` with real 1280x720 images
   of your entry. Write alt texts that say what each image shows.
5. Add a new `<version>/` folder for every change and a CHANGELOG.md line; the catalog workflow adds its line after the merge.

## Prefer built-ins

- Name a built-in source (`binance`, `yahoo`, `dnse`): their hosts are
  `https://data-api.binance.vision`, `https://query1.finance.yahoo.com` and
  `https://api.dnse.com.vn`. A recipe needs no code; write a data source only when no built-in
  source has the market.

## Checks

`make check TYPE=dataset ENTRY=<folder>` (or `make check` in the entry folder) runs:

- the core checker, `python -m vector_trading.extensions.check`: entry, manifest, syntax,
  contract, hard-coded hosts and orders, secrets;
- no tests of its own: the checker parses the recipe with the core's `parse_dataset`.

Its rules are listed with their fixtures in the core (`vector_trading/extensions/rules.py`). Each
finding names its rule, file and line. Fix the cause; there is no ignore comment.

## Commands

| Command | Does |
|---|---|
| `make new TYPE=dataset OWNER=<login> SLUG=<name>` | the entry from its template (repository root) |
| `make check` | every check of this entry (entry folder) |
| `make check-static` | the checks that run none of its code |
| `make build` | the manifest of every version, as `vth plugins install` reads it |
| `make check` (repository root) | the catalog and every entry your branch changed |

## Do not

- Do not ship data files: the 5 MB cap and the format allow only the recipe.
- Do not name a host the requests do not reach.
- Do not edit a released version folder: add `<next version>/`.
- Do not edit `index.json`: the catalog workflow writes it after the merge.
- Do not touch another owner's folder, `_template/`, `scripts/` or `.github/` in an entry's pull
  request.
- Do not add a secret, a token or a credential anywhere. CI needs none.

## Definition of done

- `make check TYPE=dataset ENTRY=<folder>` exits 0 with no placeholder left.
- `make build TYPE=dataset ENTRY=<folder>` exits 0.
- Every behaviour you added has a test, and the CHANGELOG.md has its line.
- `git status` shows only files in your entry's folder.

## PR

- One entry per pull request, from a branch of your fork, opened by the owner's login.
- Title: `feat(datasets/<owner>/<name>): <what it adds>`. The body says what it does, which hosts it
  reaches and what it sends there, and pastes the `make check` summary.
- CI (`.github/workflows/check.yml`) runs the same `make check` with no secret. A maintainer
  reviews and merges; the catalog line appears after the merge.
