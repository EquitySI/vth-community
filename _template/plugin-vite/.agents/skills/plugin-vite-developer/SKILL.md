---
name: plugin-vite-developer
description: Build or change a vth JS plugin written with Vite, React and TypeScript in this folder, from the template to a build that `vth plugins js-install` installs on this machine. Use when asked to write, fix or install this plugin.
---

# plugin-vite-developer

## Purpose

This folder is a JS plugin (runtime `iframe`) written with Vite, React and TypeScript. `npm run
build` writes `dist/`: `index.html`, one classic script `main.js`, `style.css` and
`vth-plugin.json`. vth opens `dist/` in a sandboxed frame and the page talks to the host only
through `window.vth`.

It installs on the person's own machine only, with `vth plugins js-install <owner>/<name> --path
dist`. It is not a catalog entry: the catalog checker refuses the React build (HC-URL on the XML
namespace names and the error-decoder link React DOM carries as text, HC-ORDER on React DOM's
`cancel()` and `submit()` calls), and `make check` in
EquitySI/vth-community fails on it. For a plugin in the catalog, use `make new TYPE=plugin` (plain
JavaScript) or `make new TYPE=plugin RUNTIME=worker`.

## When to use

- You are asked to build, change, fix or install this plugin.
- You are starting one: `make new TYPE=plugin TEMPLATE=plugin-vite OWNER=<login> SLUG=<name>` at
  the root of EquitySI/vth-community copies `_template/plugin-vite` and writes your identity, or
  copy the folder anywhere and put your login and the plugin's name where the example's
  stand (`vth-plugin.json`, `package.json`, `package-lock.json`, `README.md`).

## The contract

Files: `vth-plugin.json`, `package.json`, `package-lock.json`, `vite.config.ts`, `tsconfig.json`,
`index.html`, `src/{main.tsx,App.tsx,style.css,vth.d.ts}`, `tests/*.test.ts(x)`, `README.md`.

- `vth-plugin.json`: `schema: "vth.plugin.v1"`, `name` (the plugin's name), `version`, `entry:
  "index.html"`, `runtime: "iframe"`, `host_api: 1`, `permissions`, `connect` and `sends`. The
  build copies it into `dist/`.
- The host injects `window.vth`, typed in `src/vth.d.ts`: `hello()`
  (`{host_api, theme, owner, name, version}`), `market.datasets()`, `market.history(q)`,
  `market.subscribe(q, onBar)` and `market.unsubscribe(id)` (all need `market.read`), plus
  `ui.setTitle(text)`, `ui.setStatus({state, detail})` with state `running` or `disconnected`,
  `ui.setQuery(params)`, `ui.onTheme(cb)` and `ui.onRetry(cb)`. Keep the file in step with the
  host; do not add a method the host does not have.
- A history is columnar: `{datetime, symbol, open, high, low, close, volume}`.
- The page renders within 2 s with no uncaught error and calls `vth.ui.setStatus` once it has
  rendered.
- The build (`vite.config.ts`): base `./`, one chunk, a classic script loaded by relative path
  (no `type="module"`, no inline script), no `import()`, no module preload polyfill, every
  asset a style uses as a `data:` URL. Do not loosen any of these.
- It reaches only the origins `connect` lists, and here it lists none. No fetch, WebSocket,
  XMLHttpRequest, EventSource, sendBeacon, `import()` or `window.open`.

## Build it

1. `npm ci`, then `npm run dev` to see the page with the fixture host of `src/main.tsx`.
2. Change `App.tsx`, smallest step first. Keep `vth` a prop, so a test can give it a fake host.
3. Write the tests for what you added in `tests/`.
4. `npm run build && npm test` until both pass.
5. Replace the example's name, title and `sends` in `vth-plugin.json`, and this README's text.

## Prefer built-ins

- The host already charts datasets, runs backtests and shows tables. Build a plugin only for a
  view the host lacks.
- Read market data through `vth.market.*`, not a vendor's API.
- Add a dependency only when the page needs it, at an exact version, with the lockfile. No
  CDN: everything ships in `dist/`.

## Checks

| Command | Does |
|---|---|
| `npm ci` | the exact versions of the lockfile; `.npmrc` runs no install script |
| `npm run build` | `tsc --noEmit`, then the build into `dist/` |
| `npm test` | vitest in jsdom: App against a fake `vth`, and `dist/` (one page, one script, the manifest, no network call, no `import()`, no host but React's text) |

## Install it

`vth plugins js-install <owner>/<name> --path dist`, typed in the person's own terminal, installs
the build; the plugin opens at `/plugins/<owner>/<name>`. Give `<owner>/<name>`: a bare name is
read as `equitysi/<name>`. For a new version, raise `version` in `vth-plugin.json`, build and
install again; `vth plugins js-use <owner>/<name> <version>` goes back.

## Do not

- Do not load a script, style or font from another origin, and do not use `eval` or `import()`.
- Do not add an origin to `connect` or call a host method your permissions do not open.
- Do not add a secret, a token or a credential anywhere.
- Do not commit `node_modules/` or `dist/`.
- Do not open a catalog pull request with this plugin: it is local install only.

## Definition of done

- `npm ci && npm run build && npm test` exit 0.
- `vth plugins js-install <owner>/<name> --path dist` installs it and the page shows its status.
- Every behaviour you added has a test.
