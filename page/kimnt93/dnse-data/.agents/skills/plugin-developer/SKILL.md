---
name: plugin-developer
description: Build or change a vth community plugin entry (a JS plugin) in this folder, from the template to a pull request that `make check` passes. Use when asked to write, fix or release this entry.
---

# plugin-developer

## Purpose

This entry is a JS plugin: a static page that vth opens in a sandboxed frame and that talks to the host only through `window.vth`. It lives in `plugins/<owner>/<name>/<version>` of EquitySI/vth-community. `vth plugins
install` installs it after the repository's checks pass.

## When to use

- You are asked to build, change, fix or release this plugin entry.
- You are starting a new plugin entry: run `make new TYPE=plugin OWNER=<login> SLUG=<name>` at
  the repository root first. It copies `_template/plugin` and writes your identity.

## The contract

Files: <version>/vth-plugin.json, <version>/index.html, <version>/main.js, <version>/style.css, tests/*.test.js.

- `vth-plugin.json`: `schema: "vth.plugin.v1"`, `name` (the folder's name), `version` (the
  folder's), `entry`, `host_api: 1`, `permissions`, `connect` and `sends`.
- The host injects `window.vth`: `hello()` (`{host_api, theme, owner, name, version}`),
  `market.datasets()`, `market.history(q)`,
  `market.subscribe(q, onBar)` and `market.unsubscribe(id)` (all need `market.read`), plus
  `ui.setTitle(text)`, `ui.setStatus({state, detail})` with state `running` or `disconnected`,
  and `ui.setQuery(params)`.
- A history is columnar: `{datetime, symbol, open, high, low, close, volume}`.
- The page renders within 2 s with no uncaught error and calls `vth.ui.setStatus` once it has
  rendered.
- It reaches only the origins `connect` lists. fetch, WebSocket, XMLHttpRequest, EventSource,
  sendBeacon and window.open to any other origin are refused.
- A released version folder never changes. A fix is a new version folder.

Every entry also has `entry.json` (`schema: "vth.entry.v1"`, a title, a summary of 140
characters at most, the `vth-community` tag, a license and alt texts), `DESCRIPTION.txt`,
`CHANGELOG.md`, `LICENSE` and three images in `assets/`. The images are a cover and two
screenshots, WebP, PNG or JPEG, 1280x720 each, cover at most 300 KB, each screenshot at most
400 KB.

## Start

1. Read this file, the repository's `AGENTS.md` and the template's code comments.
2. `make new TYPE=plugin OWNER=<login> SLUG=<name>`. The owner is your GitHub login in lower
   case. A pull request may only touch folders of its author's login.
3. `make check TYPE=plugin ENTRY=plugins/<owner>/<name>` fails on the placeholder rule (ENT-PLACEHOLDER). That is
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

- The host already charts datasets, runs backtests and shows tables. Build a plugin only for a
  view the host lacks.
- Read market data through `vth.market.*`, not a vendor's API. A vendor origin in `connect` is
  for live data the host cannot give.
- Draw with the DOM, SVG or canvas. Use no framework and no CDN: every file ships in the version
  folder.

## Checks

`make check TYPE=plugin ENTRY=<folder>` (or `make check` in the entry folder) runs:

- the core checker, `python -m vector_trading.extensions.check`: entry, manifest, syntax,
  contract, hard-coded hosts and orders, secrets;
- `node --test` in the entry folder runs tests/*.test.js against the pure half of main.js; the mock host (scripts/js-host/host.mjs, jsdom, offline) loads every version with the host's own shim and fixtures.

Its rules are listed with their fixtures in the core (`vector_trading/extensions/rules.py`). Each
finding names its rule, file and line. Fix the cause; there is no ignore comment.

## Release a version

1. Copy the newest version folder to the next one, `<next version>/`, beside it: a released
   folder never changes.
2. Set `version` in `<next version>/vth-plugin.json` to the folder's name, then change the copy.
3. Add a `## <next version>` section to CHANGELOG.md, newest first.
4. `make check` (it loads every version in the mock host), then a pull request. On merge the
   catalog workflow adds the version's line to `index.json`; a person updates with
   `vth plugins install <owner>/<name>` and rolls back with
   `vth plugins js-use <owner>/<name> <version>`.

## Try it in vth

`vth plugins js-install <owner>/<name> --path plugins/<owner>/<name>/<version>`, typed in a
terminal, installs one version folder; the plugin opens at `/plugins/<owner>/<name>`.

## Commands

| Command | Does |
|---|---|
| `make new TYPE=plugin OWNER=<login> SLUG=<name>` | the entry from its template (repository root) |
| `make check` | every check of this entry (entry folder) |
| `make check-static` | the checks that run none of its code |
| `make build` | the manifest of every version, as `vth plugins install` reads it |
| `make check` (repository root) | the catalog and every entry your branch changed |

## Do not

- Do not load a script, style or font from another origin, and do not use `eval` or `import()`
  of a URL.
- Do not call a host method your permissions do not open, or an origin `connect` does not name.
- Do not edit a released version folder: add `<next version>/`.
- Do not edit `index.json`: the catalog workflow writes it after the merge.
- Do not touch another owner's folder, `_template/`, `scripts/` or `.github/` in an entry's pull
  request.
- Do not add a secret, a token or a credential anywhere. CI needs none.

## Definition of done

- `make check TYPE=plugin ENTRY=<folder>` exits 0 with no placeholder left.
- `make build TYPE=plugin ENTRY=<folder>` exits 0.
- Every behaviour you added has a test, and the CHANGELOG.md has its line.
- `git status` shows only files in your entry's folder.

## PR

- One entry per pull request, from a branch of your fork, opened by the owner's login.
- Title: `feat(plugins/<owner>/<name>): <what it adds>`. The body says what it does, which hosts it
  reaches and what it sends there, and pastes the `make check` summary.
- CI (`.github/workflows/check.yml`) runs the same `make check` with no secret. A maintainer
  reviews and merges; the catalog line appears after the merge.
