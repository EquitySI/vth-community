---
name: page-developer
description: Build or change a vth community page entry in this folder, from the template to a pull request that `make check` passes. Use when asked to write, fix or release this entry.
---

# page-developer

## Purpose

A page is a plugin the vth app shows in its own tab: a small web page in a sandboxed frame (this
template), or one script in a Web Worker that the host draws from the view it sends
(`docs/WORKER.md`). It reads data through the host API, never a vendor's API unless its manifest
names the origin. It lives in `page/<owner>/<name>/` of EquitySI/vth-community. `vth plugins
install` installs it after the repository's checks pass.

## When to use

- You are asked to build, change, fix or release this page entry.
- You are starting a new page: run `make new TYPE=page OWNER=<login> SLUG=<name>` at the
  repository root first. It copies `_template/page` and writes your identity.

## The contract

Files: `src/vth-plugin.json`, `src/index.html`, `src/main.js`, `src/style.css`,
`tests/*.test.js`.

- `vth-plugin.json`: `schema: "vth.plugin.v1"`, `name` (the entry's name), `version` (the release's
  number), `entry`, `host_api: 1`, `permissions`, `connect` and `sends`.
- The host injects `window.vth`: `hello()` (`{host_api, theme, owner, name, version}`),
  `market.datasets()`, `market.history(q)`, `market.subscribe(q, onBar)` and
  `market.unsubscribe(id)` (all need `market.read`), plus `ui.setTitle(text)`, `ui.setStatus({state,
  detail})` with state `running` or `disconnected`, and `ui.setQuery(params)`. `docs/HOST_API.md`
  has the rest.
- A history is columnar: `{datetime, symbol, open, high, low, close, volume}`.
- The page renders within 2 s with no uncaught error and calls `vth.ui.setStatus` once it has
  rendered (CON-PLUGIN).
- It reaches only the origins `connect` lists. fetch, WebSocket, XMLHttpRequest, EventSource,
  sendBeacon and window.open to any other origin are refused.
- `system.read`, `usage.read` and `broker.read` are the official owner's only in a frame; a worker
  page of any owner may hold `system.read` and `usage.read` (`docs/WORKER.md`).

The code is in `src/`, and no folder is named after a version: a version is a release tag.
Entries the catalog already lists keep the former version folder until
EquitySI/vth-community#40 and #41; the catalog takes a new entry with `src/` after #40.

Every entry also has `README.md`: YAML front matter (`kind`, `title`, a `summary` of 140
characters at most, `tags`, `license`, `support_url`, a `changelog` note for every version, and an
optional `cover` and `screenshots` in `assets/`, 1280x720) and a markdown description (no HTML,
images only from `assets/`, links only `https://`). `docs/CONTRIBUTING.md` has the layout and
`docs/HOST_API.md`, `docs/WORKER.md` the details of this kind.

## Start

1. Read this file, the repository's `AGENTS.md`, `docs/` and the template's code comments.
2. `make new TYPE=page OWNER=<login> SLUG=<name>`. The owner is your GitHub login in lower case.
   A pull request may only touch folders of its author's login.
3. `make check TYPE=page ENTRY=page/<login>/<name>` fails on the placeholder rule
   (ENT-PLACEHOLDER). That is expected until step 4 of Build it.

## Build it

1. Change the example behaviour to yours, smallest step first, and keep `make check` green after
   each step.
2. Replace every value that names the example (the vendor, host or market) with yours.
3. Write the tests for what you added.
4. Replace every placeholder mark of the template (ENT-PLACEHOLDER names each file): the
   `summary` and the description in `README.md`.
5. For a new version, raise `version` in `src/vth-plugin.json`, change `src/`, and add the version's
   note to `changelog` in `README.md`. A version is a release tag; no folder is copied. The catalog
   workflow adds the version's line after the merge.

## Prefer built-ins

- The host already charts datasets, runs backtests and shows tables. Build a page only for a view
  the host lacks.
- Read market data through `vth.market.*`, not a vendor's API. A vendor origin in `connect` is for
  live data the host cannot give.
- Draw with the DOM, SVG or canvas. Use no framework and no CDN: every file ships in `src/`.

## Checks

`make check TYPE=page ENTRY=<folder>` (or `make check` in the entry folder) runs:

- the core checker, `python -m vector_trading.extensions.check`: entry, manifest, syntax,
  contract, hard-coded hosts and orders, secrets;
- node's test runner over `tests/*.test.js`, then the page in the community mock host (jsdom; a worker page in the core's worker mock host).

Its rules are listed with their fixtures in the core (`vector_trading/extensions/rules.py`). Each
finding names its rule, file and line. Fix the cause; there is no ignore comment.

## Commands

| Command | Does |
|---|---|
| `make new TYPE=page OWNER=<login> SLUG=<name>` | the entry from its template (repository root) |
| `make check` | every check of this entry (entry folder) |
| `make check-static` | the checks that run none of its code |
| `make build` | the entry built and loaded as `vth plugins install` does |
| `make check` (repository root) | the catalog and every entry your branch changed |

## Do not

- Do not load a script, style or font from another origin, and do not use `eval` or `import()` of a
  URL.
- Do not call a host method your permissions do not open, or an origin `connect` does not name.
- Do not change `src/` of a released version without a new version, and do not make a folder named
  after a version.
- Do not edit `index.json`: the catalog workflow writes it after the merge.
- Do not touch another owner's folder, `_template/`, `scripts/` or `.github/` in an entry's pull
  request.
- Do not add a secret, a token or a credential anywhere. CI needs none.

## Definition of done

- `make check TYPE=page ENTRY=<folder>` exits 0 with no placeholder left.
- `make build TYPE=page ENTRY=<folder>` exits 0.
- Every behaviour you added has a test, and `README.md` has the version's `changelog` note.
- `git status` shows only files in your entry's folder.

## PR

- One entry per pull request, from a branch of your fork, opened by the owner's login.
- Title: `feat(page/<owner>/<name>): <what it adds>`. The body says what it does, which hosts it
  reaches and what it sends there, and pastes the `make check` summary.
- CI (`.github/workflows/check.yml`) runs the same `make check` with no secret. A maintainer
  reviews and merges; the catalog line appears after the merge.
