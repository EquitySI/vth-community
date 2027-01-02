---
name: execution-profile-developer
description: Build or change a vth community execution profile entry in this folder, from the template to a pull request that `make check` passes. Use when asked to write, fix or release this entry, or to choose its values.
---

# execution-profile-developer

## Purpose

An execution profile is one file that says how an order is worked: the algorithm, the timing, the
price, the sizes and the age of the data (Spec 44 of the vth core). It lives in
`execution-profile/<owner>/<name>/` of EquitySI/vth-community. It holds no code, no host and no
credential, so installing one runs nothing. It is not a market profile (`profile/<owner>/<name>/`),
which describes the fees, lots and hours of a market.

## When to use

- You are asked to build, change, fix or release this execution profile entry, or to choose its
  values.
- You are starting a new one: run `make new TYPE=execution-profile OWNER=<login> SLUG=<name>` at the
  repository root first. It copies `_template/execution-profile` and writes your identity.

## The contract

Files: `src/execution-profile.yaml`, and nothing else in `src/`.

- `schema: vt.exec.profile.v1`, and `id`, which is the name of the folder.
- `version`, the only place it is written. A released version never changes, not one byte.
- `title` (1 to 60 characters) and `summary` (1 to 200).
- `algorithm`, `timing`, `price`, `size` and `data`. Every field is written, and `none` is a value.
- vth refuses a file that is incomplete or contradicts itself, and names the field. Which rule is
  hard and which is an aim comes from vth, not from the file.
- The file names no market profile: the hours stand in the file itself.

Every entry also has `README.md`, the plugin's page in vth: YAML front matter (`kind`, `title`, a
`summary` of 140 characters at most, `tags`, `license`, `support_url`, a `changelog` note for every
version, and optional `cover` and `screenshots`, 1280x720) and markdown for the person who installs
the plugin, with pictures from `assets/` where they belong (no HTML, links only `https://`).
`docs/CONTRIBUTING.md` has the layout, the picture limits and the release steps, and
`docs/EXECUTION_PROFILE.md` the fields.

## Start

1. Read this file, the repository's `AGENTS.md`, `docs/` and the comments of the template's file.
2. `make new TYPE=execution-profile OWNER=<login> SLUG=<name>`. The owner is your GitHub login in
   lower case. The name does not repeat it: vth shows `<owner>/<name>`. A pull request may only touch
   folders of its author's login.
3. `make check TYPE=execution-profile ENTRY=execution-profile/<login>/<name>` fails on the
   placeholder rule (ENT-PLACEHOLDER). That is expected until step 4 of Build it.

## Build it

1. Write down first, in `README.md`, for which market, which currency and which size of order the
   values are meant, and when not to use them. The values follow from that.
2. Choose the values (below) and write them in `src/execution-profile.yaml`.
3. `vth exec profiles check - < src/execution-profile.yaml` and read every sentence it prints. Each
   one is a rule that a person who installs the plugin gets. A sentence that you do not mean is a
   wrong value. (A person on their own terminal may name the file; a program passes it on standard
   input.)
4. Replace every placeholder mark of the template (ENT-PLACEHOLDER names each file): the `summary`
   of the file, the `summary` and every section of `README.md`, and the picture
   `assets/example.webp`.
5. For a new version, raise `version` in the file, change it, and add its note to `changelog` in
   `README.md`. After the merge the catalog workflow records that commit as the release and tags it.

## Choose the values

Ask the person what you cannot know: the market, the usual size of an order, and what matters more
when the market does not give both, a full order or a good price. Use what you can look up for that
market (its hours, its smallest order, how often its quotes change), and say in the README where a
value comes from. Never invent a measured number, and promise no result.

| Field | Decide it from |
|---|---|
| `timing.hours` | the times in which the market trades continuously, in its own time zone, with a break as two sessions. Leave out opening and closing auctions. `always` only for a market that never closes |
| `timing.window` and `pace` | how long the order may take, and how often the market can take a part of it. The number of slices is the window divided by the pace, rounded up. A part below the smallest order of the venue waits until enough is due |
| `timing.latest_end.after` | at least the window and the time for the last order. A break does not count: `after` is trading time |
| `timing.latest_end.before_close` | how far from the close the order should end; `none` if the close does not matter |
| `timing.pauses` | times inside a session with no orders, such as around a known release of data; else `none` |
| `timing.at_end` | `last-order` when the order must be filled: it crosses the spread for the rest and pays for it. `cancel` or `leave` when the price matters more than a full order: something may be left |
| `price.first`, `rest_for` | `passive` does not pay the spread but may not fill; `rest_for` is at most the pace. `cross` pays the spread and fills more surely |
| `price.cross_when_behind` | a small number catches up early and pays the spread more often; `none` never crosses to catch up |
| `size.largest_slice.share_of_order` | at least 1 divided by the number of slices, and more than that: with no room, what a break or a thin market cost cannot be caught up, and the last order is limited like any other |
| `size.largest_slice.value` | the largest value of one slice in the currency of the caps of the account, or `none` |
| `size.volume_share` | `none` unless the market is thin. It needs bars of one minute from the connector over the whole `over` time, else nothing goes out |
| `data.max_quote_age` | how old a quote may be: as short as the connector's quotes allow, at most `5s`. Too short and nothing goes out |

## Try it on a demo account

1. `vth exec profiles check`, `make check` and `make build` pass.
2. Install the folder and look at it as a person would. `vth plugins install` runs only when a person
   types it on their own terminal, so give them the commands:
   `vth plugins install <owner>/<name> --path <entry folder> --dry-run`, then without `--dry-run`.
   Then `vth exec profiles show <owner>/<name>`.
3. A run by an execution profile needs a vth that can follow one, and the algorithm of the major
   version that the file names, in a version that follows profiles. Look at `vth exec run --help`: a
   vth that has no option for an execution profile cannot run one. Then there is nothing to try on an
   account yet, and the README must not say that it was tried.
4. With both, use a demo (sandbox) account only, and send an order only after the person said yes,
   each time. Start with a dry run. Then try one small order inside the hours, one that crosses a
   break, and one near the latest end.
5. Compare what was done with what the file says: when the first order went out, how large the
   slices were, how long a passive order rested, and what happened at the latest end. Write down what
   you saw, not what you expected, and what you did not try.

## Prefer what exists

- `vth plugins catalog --kind execution-profile` lists the execution profiles that exist. If one
  fits, use it; do not publish a copy under a new id.
- The algorithm is named, not written: this kind holds no code. A new algorithm is an `execution`
  entry of its own.

## Checks

`make check TYPE=execution-profile ENTRY=<folder>` (or `make check` in the entry folder) runs the core
checker, `python -m vector_trading.extensions.check`: entry, manifest (the reader of vth over the
file), hard-coded hosts and secrets. The core has no logic rules for this kind.

Its rules are listed with their fixtures in the core (`vector_trading/extensions/rules.py`). Each
finding names its rule, file and line. Fix the cause; there is no ignore comment.

## Commands

| Command | Does |
|---|---|
| `make new TYPE=execution-profile OWNER=<login> SLUG=<name>` | the entry from its template (repository root) |
| `make check` | every check of this entry (entry folder) |
| `make check-static` | the checks that run none of its code (it has none) |
| `make build` | the file read as `vth plugins install` reads it |
| `make check` (repository root) | the catalog and every entry your branch changed |

## Do not

- Do not add code, a host, a credential or the name of a market profile.
- Do not write a promise of a result, a number that you did not measure, or whose idea a value is.
- Do not change the file of a released version without a new version number.
- Do not edit `index.json`: the catalog workflow writes it after the merge.
- Do not touch another owner's folder, `_template/`, `scripts/` or `.github/` in an entry's pull
  request.

## Definition of done

- `make check TYPE=execution-profile ENTRY=<folder>` exits 0 with no placeholder left.
- `make build TYPE=execution-profile ENTRY=<folder>` exits 0.
- `README.md` says for which market and size of order the values are meant and when not to use them,
  has the version's `changelog` note, and claims only what was seen.
- `git status` shows only files in your entry's folder.

## PR

- One entry per pull request, from a branch of your fork, opened by the owner's login.
- Title: `feat(execution-profile/<owner>/<name>): <what it adds>`. The body says how the profile
  works an order, that it reaches no host and sends nothing, and pastes the `make check` summary.
- CI (`.github/workflows/check.yml`) runs the same `make check` with no secret. A maintainer
  reviews and merges; the catalog line appears after the merge.
