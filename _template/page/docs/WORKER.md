# A worker page

A page may run as one classic script in a Web Worker instead of a frame. It has no DOM: it sends
the host a view (`vth.view.render(tree)`) and the host draws it. Set it in `vth-plugin.json`:

```json
{ "entry": "main.js", "runtime": "worker", "host_api": 4 }
```

- The version folder holds `vth-plugin.json` and the one script, at most 1 MB: no `import`,
  `export`, `importScripts`, `import()`, `new Worker` or `sendBeacon`. Bundle any library into it.
- No `document`, `window`, `localStorage` or `innerHTML`. Read the address query with
  `vth.ui.getQuery()`.
- A worker of any owner may hold `system.read` and `usage.read` (and then keeps `connect` empty);
  `broker.read` stays the official owner's.
- A view node is `{t, key?, props?, children?}` of the components in the core's
  `vector_trading/extensions/vth-view.schema.json` (`Stack`, `Row`, `Grid`, `Tabs`, `Text`,
  `Metric`, `Table`, `LineChart`, `Button`, ...). No key may carry a URL, a style or a class.
- Within 2 s it calls `vth.view.render` (a loading view is fine), and it answers its first control
  event with a new view.

The checks add `HC-WORKER-BUNDLE`, `HC-WORKER-DOM`, `HC-WORKER-BROKER` and `HC-VIEW`, and run it
in the core's worker mock host. The reference is `page/kimnt93/system-glance`.
