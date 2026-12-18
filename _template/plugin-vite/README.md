# Demo vite

A vth JS plugin written with Vite, React and TypeScript. `npm run build` writes `dist/`, one folder
that vth installs on this machine and opens in a sandboxed frame. It says which plugin the host runs
(`vth.hello()`), lists the datasets on this machine and draws the last closes of the first symbol of
the one you pick. It reads only through the host and makes no network call.

## Local install only

This template installs on your own machine (`vth plugins js-install`), not from the community
catalog. The catalog checker refuses its build for React DOM's own code:

- HC-URL: React DOM's script holds the XML namespace names of SVG, MathML, XLink and XML
  (`http://www.w3.org/2000/svg` and the like) and the link of React's error decoder
  (`https://react.dev/errors/`), and the rule fails every URL whose host `connect` does not name.
  The page never contacts them, but the rule reads text, and `connect` stays empty.
- HC-ORDER: React DOM calls `cancel()` and `form.submit()`, and the rule fails any call named like
  an order. The page sends no order.

So:

- Install your build with `vth plugins js-install` (below). It is yours, on your machine.
- Do not open a pull request with it in EquitySI/vth-community: `make check` fails on it.
- To publish to the catalog, start from `make new TYPE=plugin` (plain JavaScript, no framework)
  or `make new TYPE=plugin RUNTIME=worker` instead.

## Layout

```text
demo-vite/
  vth-plugin.json   manifest: schema, name, title, version, entry index.html, runtime iframe, icon, host_api, permissions, connect, sends
  package.json      scripts: dev, build, test
  package-lock.json the exact versions npm ci installs
  vite.config.ts    the build: base ./, one chunk, a classic script, CSS assets as data: URLs
  tsconfig.json
  index.html
  src/
    main.tsx        draws App with window.vth (a fixture host under npm run dev)
    App.tsx
    style.css
    vth.d.ts        types of the vth object: hello, market.*, ui.*
  tests/            App against a fake host, and the build
  dist/             what the build writes and vth installs (not committed)
    index.html
    main.js
    style.css
    vth-plugin.json
  README.md
```

## Commands

Node 22.12 or later.

| Command | Does |
|---|---|
| `npm ci` | installs the exact versions of `package-lock.json`; `.npmrc` runs no install script |
| `npm run dev` | runs the page on this machine while you write it, with a fixture host |
| `npm run build` | type-checks, then writes `dist/` |
| `npm test` | App against a fake host, and the checks of `dist/` (build first) |
| `vth plugins js-install kimnt93/demo-vite --path dist` | installs the build on this machine, typed in your own terminal |

The plugin then opens at `/plugins/kimnt93/demo-vite` in vth. Give the id as `<owner>/<name>`:
a bare name is read as `equitysi/<name>`. After a change, build again, raise `version` in
`vth-plugin.json` and install again; `vth plugins js-use kimnt93/demo-vite <version>` goes back.

## The rules of the build

- One HTML entry, `index.html`, which loads one classic script (`main.js`) and one style sheet
  (`style.css`) by relative path. The host puts them into the frame's one document.
- No dynamic import: the build is one chunk, and a plugin loads no module at run time.
- A font or an image a style uses is written into the CSS as a `data:` URL, never linked.
- Only `.html .js .css .json .svg .png .woff2 .txt` files, 5 MB in all.
- Network only to the origins in `connect`: it is empty here, so the frame's policy blocks every
  request, and `tests/build.test.ts` fails on fetch, WebSocket, XMLHttpRequest, EventSource,
  sendBeacon, `import()` or `window.open` in the build, or on a host besides the two React
  carries as text.
- Call `vth.ui.setStatus` once the page has rendered.

## The host API

`window.vth` is the host's shim (host API 1); `src/vth.d.ts` types it. Every call returns a
promise and a refused one rejects with an error whose `code` names why.

- `vth.hello()`: `{host_api, theme, owner, name, version}`.
- `vth.market.datasets()`, `vth.market.history({dataset, symbols?, start?, end?, limit?})` (bars
  as columns: `datetime, symbol, open, high, low, close, volume`),
  `vth.market.subscribe({dataset, symbols}, onBar)` and `vth.market.unsubscribe(id)`: they need
  the permission `market.read`.
- `vth.ui.setTitle(text)`, `vth.ui.setStatus({state: "running" | "disconnected", detail?})`,
  `vth.ui.setQuery(params)`, `vth.ui.onTheme(callback)`, `vth.ui.onRetry(callback)`.

A community iframe plugin has no `vth.system`, `vth.usage` or `vth.broker`.
