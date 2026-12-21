---
name: plugin-worker-developer
description: Build or change a vth community worker plugin entry (a JS plugin with runtime worker) in this folder, from the template to a pull request that `make check` passes. Use when asked to write, fix or release this entry.
---

# plugin-worker-developer

## Purpose

This entry is a worker plugin: one JavaScript file that vth runs in a Web Worker with no page. It
has no document, no window, no storage and no network of its own. It reads through `vth` and draws
by sending the host a view, a tree of data that the host draws with its own components. Because it
has no page, a worker plugin of any owner may read `system.read` and `usage.read` data: it can show
them and cannot send them anywhere. It lives in `plugins/<owner>/<name>/<version>` of
EquitySI/vth-community. `vth plugins install` installs it after the repository's checks pass.

Pick the other template (`make new TYPE=plugin`, a page in a frame) when you need the DOM, CSS,
canvas or a chart library; it cannot read system or usage data unless the owner is `equitysi`.

## When to use

- You are asked to build, change, fix or release this worker plugin entry.
- You are starting a new worker plugin: run `make new TYPE=plugin RUNTIME=worker OWNER=<login>
  SLUG=<name>` at the repository root first. It copies `_template/plugin-worker` and writes your
  identity.

## The contract

Files: `<version>/vth-plugin.json`, `<version>/main.js`, `tests/*.test.js`. Nothing else in the
version folder: the host loads the entry alone.

- `vth-plugin.json`: `schema: "vth.plugin.v1"`, `name` (the folder's name), `version` (the
  folder's), `entry` (a `.js` file), `runtime: "worker"`, `host_api: 4`, `permissions`,
  `connect` and `sends`.
- Permissions: `market.read`, `system.read`, `usage.read`. `broker.read` stays with the official
  owner. A plugin that holds `system.read` or `usage.read` keeps `connect` empty.
- The entry is one classic script of at most 1 MB: no `import` or `export` statement, no
  `importScripts`, no `import()`, no `new Worker` or `SharedWorker`, no `sendBeacon`. Bundle
  your code and any library into it.
- No `document`, `window`, `localStorage`, `location.` or `innerHTML`: a worker has none. Read
  the address query with `vth.ui.getQuery()` and write it with `vth.ui.setQuery(params)`.
- `vth` is global and every call returns a promise:
  `hello()` (`{host_api: 4, theme, owner, name, version, runtime: "worker"}`);
  `market.datasets()`, `market.history(q)`, `market.subscribe(q, onBar)`,
  `market.unsubscribe(id)` (`market.read`; a dataset and its symbols only from `datasets()`);
  `system.sample({metrics})`, `system.subscribe({metrics, interval_ms}, onSample)`,
  `system.unsubscribe(id)` (`system.read`);
  `usage.summary({group_by, since, until})`, `usage.subscribe({group_by}, onUsage)`,
  `usage.unsubscribe(id)` (`usage.read`);
  `ui.setTitle(text)`, `ui.setStatus({state, detail})` with state `running` or `disconnected`,
  `ui.setQuery(params)`, `ui.getQuery()`, `ui.onTheme(cb)`, `ui.onRetry(cb)`;
  `view.render(tree)` and `view.onEvent(cb)`.
- The view, `vth.view.v1`: a node is `{t, key?, props?, children?}`. `t` is one of `Stack`, `Row`,
  `Grid`, `Tabs` (only these take `children`), `Text`, `Heading`, `Badge`, `Alert`, `Metric`,
  `Table`, `Progress`, `Gauge`, `LineChart`, `BarChart`, `AreaChart`, `CandleChart`, `Sparkline`,
  `Button`, `Select`, `Toggle`. The props of each are in the core's
  `vector_trading/extensions/vth-view.schema.json`. An unknown component, prop or key is refused,
  and no key may carry a URL, a style or a class. Text is drawn as text, never HTML or a link.
  Caps: depth 12, 2000 nodes, 2000 characters a string, 5000 points a series, 512 KB a view, 10
  views a second.
- A control (`Button`, `Select`, `Toggle`) needs a `key`, unique in the tree. A click sends
  `view.onEvent` `{key, value}`: `true` for a button, the new boolean of a toggle, an option value
  of a select. Controls show the value of the tree, so answer every event with a new view.
- Within 2 s of starting it calls `vth.view.render` (a loading view is fine) with no uncaught
  error, and it calls `vth.ui.setStatus` once its data is drawn.
- A released version folder never changes. A fix is a new version folder.

Every entry also has `entry.json` (`schema: "vth.entry.v1"`, a title, a summary of 140
characters at most, the `vth-community` tag, a license and alt texts), `DESCRIPTION.txt`,
`CHANGELOG.md`, `LICENSE` and three images in `assets/`. The images are a cover and two
screenshots, WebP, PNG or JPEG, 1280x720 each, cover at most 300 KB, each screenshot at most
400 KB.

## Start

1. Read this file, the repository's `AGENTS.md` and the template's code comments.
2. `make new TYPE=plugin RUNTIME=worker OWNER=<login> SLUG=<name>`. The owner is your GitHub
   login in lower case. A pull request may only touch folders of its author's login.
3. `make check TYPE=plugin ENTRY=plugins/<owner>/<name>` fails on the placeholder rule
   (ENT-PLACEHOLDER). That is expected until step 4 of Build it.

## Build it

1. Change the example behaviour to yours, smallest step first, and keep `make check` green after
   each step. Keep the split of the template: a pure half (state in, view out) that `node --test`
   covers, and a small `start()` that talks to `vth`.
2. Replace every value that names the example with yours.
3. Write the tests for what you added: the views your state gives, and every event you answer.
4. Replace every placeholder: `DESCRIPTION.txt`, the `summary` in `entry.json`, and
   `assets/cover.webp`, `assets/shot-1.webp` and `assets/shot-2.webp` with real 1280x720 images
   of your entry. Write alt texts that say what each image shows.
5. Add a new `<version>/` folder for every change and a CHANGELOG.md line; the catalog workflow
   adds its line after the merge.

## Prefer built-ins

- The host already charts datasets, runs backtests and shows tables. Build a plugin only for a
  view the host lacks.
- Draw with the view's components: a chart component takes numbers and UTC times, a `Table` takes
  rows, a `Metric` takes a figure and its `format`. The host formats numbers; send them raw.
- Read market data through `vth.market.*`, not a vendor's API.

## Checks

`make check TYPE=plugin ENTRY=<folder>` (or `make check` in the entry folder) runs:

- the core checker, `python -m vector_trading.extensions.check`: entry, manifest, syntax,
  contract, hard-coded hosts and orders, secrets, and the worker rules `HC-WORKER-BUNDLE` (one
  classic script of at most 1 MB, alone in its folder), `HC-WORKER-DOM` (no page names) and
  `HC-NET` (nothing loaded or sent). Its contract step runs each version in the worker mock host
  (Node `worker_threads`, offline, fixtures for every method): it fails `CON-PLUGIN` when the
  plugin does not draw within 2 s, throws, calls a method its permissions do not open or leaves the
  first control's event unanswered for 2 s, and `HC-VIEW` when a view breaks `vth.view.v1`;
- `node --test` in the entry folder runs tests/*.test.js against the pure half of main.js.

Its rules are listed with their fixtures in the core (`vector_trading/extensions/rules.py`). Each
finding names its rule, file and line. Fix the cause; there is no ignore comment.

## Release a version

1. Copy the newest version folder to the next one, `<next version>/`, beside it: a released
   folder never changes.
2. Set `version` in `<next version>/vth-plugin.json` to the folder's name, then change the copy.
3. Add a `## <next version>` section to CHANGELOG.md, newest first.
4. `make check` (it runs every version in the mock host), then a pull request. On merge the
   catalog workflow adds the version's line to `index.json`; a person updates with
   `vth plugins install <owner>/<name>` and rolls back with
   `vth plugins js-use <owner>/<name> <version>`.

## Try it in vth

`vth plugins js-install <owner>/<name> --path plugins/<owner>/<name>/<version>`, typed in a
terminal, installs one version folder; the plugin opens at `/plugins/<owner>/<name>`. The review
of a one-click install says "Runs without a page: can read system and usage data and cannot send it
anywhere".

## Commands

| Command | Does |
|---|---|
| `make new TYPE=plugin RUNTIME=worker OWNER=<login> SLUG=<name>` | the entry from its template (repository root) |
| `make check` | every check of this entry (entry folder) |
| `make check-static` | the checks that run none of its code (no mock host, no tests) |
| `make build` | the manifest of every version, as `vth plugins install` reads it |
| `make check` (repository root) | the catalog and every entry your branch changed |

## Do not

- Do not split the plugin into several files, load a script, or use `eval` or `new Function`.
- Do not put a URL, a style or a class in a view; the host refuses the tree.
- Do not call a host method your permissions do not open, or ask for `broker.read`.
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
- Title: `feat(plugins/<owner>/<name>): <what it adds>`. The body says what it reads, that it
  sends nothing, and pastes the `make check` summary.
- CI (`.github/workflows/check.yml`) runs the same `make check` with no secret. A maintainer
  reviews and merges; the catalog line appears after the merge.
