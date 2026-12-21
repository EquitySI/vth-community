# The host API of a page

A page runs in a sandboxed frame. The host injects `window.vth`; every call returns a promise.

| Call | Permission | Gives |
|---|---|---|
| `vth.hello()` | none | `{host_api, theme, owner, name, version}` |
| `vth.market.datasets()` | `market.read` | the datasets on this machine |
| `vth.market.history(q)` | `market.read` | a columnar history `{datetime, symbol, open, high, low, close, volume}` |
| `vth.market.subscribe(q, onBar)`, `vth.market.unsubscribe(id)` | `market.read` | live bars |
| `vth.ui.setTitle(text)` | none | the tab's title |
| `vth.ui.setStatus({state, detail})` | none | `running` or `disconnected`, with a detail |
| `vth.ui.setQuery(params)` | none | the page's address query |

`system.read`, `usage.read` and `broker.read` are the official owner's only in a frame.

## Rules the checks enforce

- The page renders within 2 s with no uncaught error and calls `vth.ui.setStatus` once it has
  rendered.
- It reaches only the origins `connect` lists, and says in `sends` what it sends there.
- Every file ships in the version folder: no CDN, no script from another origin, no `eval`.
