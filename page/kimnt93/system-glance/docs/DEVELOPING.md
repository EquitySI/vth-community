# system-glance: a reference worker plugin

`kimnt93/system-glance` is the reference worker plugin of the community catalog: a plugin of a
community owner (not `equitysi`) that reads `system.read` and `usage.read` data. It is written for
AI contributors who build their own worker plugin: copy its shape, not its folder. Start a new one
with `make new TYPE=page OWNER=<login> SLUG=<name>` at the repository root, then follow
`docs/WORKER.md` of the page template and `.agents/skills/page-developer/SKILL.md` in this folder.

## What it is

| Field | Value | Why |
|---|---|---|
| `runtime` | `worker` | vth runs the entry in a Web Worker with no page: no DOM, no storage, no network |
| `host_api` | `4` | the API with `vth.view` and `vth.ui.getQuery`; only a worker may declare it |
| `entry` | `main.js` | one classic script, at most 1 MB, alone in its version folder |
| `permissions` | `system.read`, `usage.read` | a worker plugin of any owner may hold these two |
| `connect` | `[]` | must stay empty with a local-data permission |

It shows two tabs. **System**: CPU and memory gauges, bytes received and sent per second, a
two-minute CPU and memory chart and the disks, from `vth.system.subscribe` every 2 seconds, with a
Live switch that stops and restarts the subscription. **Usage**: tokens by model, day or harness as
stacked bars and a table, from `vth.usage.summary` and then `vth.usage.subscribe`.

## What a third-party worker plugin may and may not do

- It may hold `market.read`, `system.read` and `usage.read`. The server and the host page serve
  `system.read` and `usage.read` to a community owner only because the installed manifest says
  `runtime: "worker"`: the same plugin as a page (`runtime: "iframe"`) is refused with
  `PERMISSION`.
- It does not get `broker.read`: that stays with the official owner. The core checker refuses it in
  the manifest (`HC-WORKER-BROKER`), and every `vth.broker.*` call of a community plugin is
  answered `PERMISSION` ("broker.read is granted to plugins of equitysi only") by the host page
  and by the server.
- With `system.read`, `usage.read` or `broker.read`, `connect` is empty. It has no way out, so it
  can show the data and cannot send it anywhere. Say so in `sends`.
- It has no `document`, `window`, `localStorage`, `location` or `innerHTML` (`HC-WORKER-DOM`), no
  `import`, `importScripts`, `new Worker` or `fetch` (`HC-WORKER-BUNDLE`, `HC-NET`).

## How the code is split

`1.0.0/main.js` has two halves:

1. **Pure** (state in, view out): `initialState()`, `withSample(state, sample)`,
   `afterEvent(state, key, value)` and `viewOf(state)`. They touch no `vth` and are exported with
   `module.exports` for `node --test` (`tests/main.test.js`).
2. **Host side**: `start()` runs only where `vth` exists. It draws a loading view at once (the
   mock host wants a render within 2 s), subscribes, redraws on every sample and on every
   `vth.view.onEvent`, and calls `vth.ui.setStatus({state: "running"})` once data came.

Rules the code keeps, and why:

- **Every number goes through `num()`.** The view takes only finite numbers; a `NaN` from a
  missing figure would make the host refuse the whole tree. A chart gap is `null`.
- **Every string is cut** (`slice`): a view string is at most 2000 characters, and a disk mount or
  a usage key comes from the machine, not from the plugin.
- **No URL, style or class key anywhere.** The host draws text as text; the test
  `the view holds only data` keeps it so.
- **Each control has a unique `key` and every event gets a new view.** The host shows the value
  of the tree, so a Toggle that is not redrawn springs back. The mock host clicks the first control
  and fails `CON-PLUGIN` if no new view comes within 2 s.
- **Subscriptions have a generation.** A stop or a newer start makes an older answer stale, so a
  quick Live off and on, or two quick group changes, never leaves two subscriptions running.
- **`usage.summary` first, then `usage.subscribe`.** The subscription only sends when the usage
  changes; the summary gives the first figures. A `RATE_LIMITED` answer (one summary per 2 s) is
  retried once.

## Change it

1. A released version folder never changes: copy `1.0.0/` to `1.0.1/`, set `version`, change the
   copy, and add its note under `changelog` in the entry's `README.md` front matter.
2. Change the pure half first and its test with it, then `start()`.
3. Check, at the repository root:

```sh
make check TYPE=page ENTRY=page/kimnt93/system-glance
make build TYPE=page ENTRY=page/kimnt93/system-glance
```

`make check` runs the core checker (entry, manifest, syntax, the worker rules, the worker mock
host with fixtures for every method, `HC-VIEW` on every view) and `node --test` here. Each finding
names its rule, file and line; there is no ignore comment.

4. Try it in vth, typed in a terminal (it refuses a program caller):
   `vth plugins js-install kimnt93/system-glance --path page/kimnt93/system-glance/1.0.0`,
   then open `/plugins/kimnt93/system-glance`.

The catalog line (`index.json`) is written by the `catalog` workflow after the merge; never edit
it in a pull request.
