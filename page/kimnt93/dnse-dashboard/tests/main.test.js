"use strict";
// The dashboard's controller over a fake host: the datasets of VN30F1M, VN30F2M and VN30 (futures stored in VND per
// contract, as the core does). A new bar moves the candles, the basis and the spread at once; a missing dataset leaves
// the other panels drawn. The page reads through vth.market only.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const main = require(path.join(__dirname, "..", "1.0.1", "main.js"));

const T0 = Date.parse("2026-12-04T07:30:00Z");
const DATASETS = [
  { id: "vn30-basis-1m", source: "dnse", market: "futures", interval: "1m", symbols: ["VN30F1M", "VN30F2M", "VN30"] },
];

/** 30 one-minute bars ending at T0; the index has no bar at T0 - 5 min, so the basis uses 29 of 30. */
function history(symbol) {
  const out = { datetime: [], symbol: [], open: [], high: [], low: [], close: [], volume: [] };
  const base = { VN30F1M: 1852, VN30F2M: 1849, VN30: 1845 }[symbol];
  const unit = symbol === "VN30" ? 1 : 100000;
  for (let n = 29; n >= 0; n -= 1) {
    if (symbol === "VN30" && n === 5) continue;
    const close = base + (n % 3) * 0.5;
    out.datetime.push(new Date(T0 - n * 60000).toISOString().replace(".000Z", "Z"));
    out.symbol.push(symbol);
    out.open.push(close * unit);
    out.high.push((close + 1) * unit);
    out.low.push((close - 1) * unit);
    out.close.push(close * unit);
    out.volume.push(10);
  }
  return out;
}

function fakeHost(options) {
  const calls = [];
  const streams = [];
  const vth = {
    hello: async () => ({ host_api: 3, theme: "dark", owner: "kimnt93", name: "dnse-dashboard", version: "1.0.1" }),
    market: {
      datasets: async () => (calls.push("market.datasets"), (options && options.datasets) || DATASETS),
      history: async (q) => (calls.push(`market.history ${q.symbols}`), history(q.symbols[0])),
      subscribe: async (q, cb) => (calls.push("market.subscribe"), streams.push({ q, cb }), `bar-${streams.length}`),
      unsubscribe: async () => null,
    },
    ui: { status: [], query: [], setStatus: async (s) => (vth.ui.status.push(s), null), setQuery: async (q) => (vth.ui.query.push(q), null) },
  };
  return { vth, calls, streams };
}

const recorder = () => ({ renders: 0, last: null, render(state) { this.renders += 1; this.last = state; }, point() {} });
const flush = () => new Promise((resolve) => setImmediate(resolve));
async function advance(t, ms) {
  for (let done = 0; done < ms; done += 100) {
    t.mock.timers.tick(100);
    for (let n = 0; n < 5; n += 1) await flush();
  }
}

async function started(t, options) {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval", "Date"], now: T0 + 20000 });
  const host = fakeHost(options);
  const view = recorder();
  const app = main.createDashboard(host.vth, view, { query: options && options.query });
  const run = app.start();
  await advance(t, 3500);
  await run;
  t.after(() => app.stop());
  return { host, view, app };
}

test("with the three datasets: candles, basis and spread, read through vth.market only", async (t) => {
  const { host, view } = await started(t);
  await advance(t, 3000);
  const s = view.last;
  assert.equal(s.market.phase, "ready");
  assert.deepEqual(s.market.missing, []);
  assert.equal(s.panels.candles.length, 30);
  assert.equal(s.panels.candles[29].close, 1852, "futures stored in VND per contract are drawn in points");
  assert.equal(s.panels.basis.used, 29);
  assert.equal(s.panels.basis.total, 30);
  assert.equal(s.panels.basis.points.at(-1).value, 7);
  assert.equal(s.panels.spread.points.at(-1).value, -3);
  assert.ok(host.calls.every((c) => c.startsWith("market.")), host.calls.join(", "));
  assert.equal(host.vth.ui.status.at(-1).state, "running");
  assert.match(host.vth.ui.status.at(-1).detail, /basis \+7\.00/);
});

test("a new bar of each contract moves the candles, the basis and the spread at once", async (t) => {
  const { host, view } = await started(t);
  const stream = host.streams[0];
  const end = "2026-12-04T07:31:00Z";
  stream.cb({ symbol: "VN30F1M", interval: "1m", end, open: 185500000, high: 185600000, low: 185400000, close: 185600000, volume: 3 });
  stream.cb({ symbol: "VN30", interval: "1m", end, open: 1846, high: 1847, low: 1845, close: 1846.5, volume: 0 });
  stream.cb({ symbol: "VN30F2M", interval: "1m", end, open: 185100000, high: 185200000, low: 185000000, close: 185150000, volume: 1 });
  const s = view.last;
  assert.equal(s.panels.candles.at(-1).close, 1856);
  assert.equal(Number(s.panels.basis.points.at(-1).value.toFixed(6)), 9.5);
  assert.equal(Number(s.panels.spread.points.at(-1).value.toFixed(6)), -4.5);
});

test("a missing contract: the panels that need it are empty, the rest are drawn, the status says so", async (t) => {
  const { view } = await started(t, { datasets: [{ id: "f", source: "dnse", market: "futures", interval: "1m", symbols: ["VN30F1M", "VN30F2M"] }] });
  const s = view.last;
  assert.deepEqual(s.market.missing, ["VN30"]);
  assert.equal(s.panels.basis, null);
  assert.equal(s.panels.spread.used, 30);
});

test("no dataset at all: a disconnected status that names the download", async (t) => {
  const { host, view } = await started(t, { datasets: [] });
  assert.deepEqual(view.last.market.missing, ["VN30F1M", "VN30F2M", "VN30"]);
  assert.equal(host.vth.ui.status.at(-1).state, "disconnected");
});

test("the address's interval is kept; a wrong one is the default and is named; picking writes it", async (t) => {
  const { host, view, app } = await started(t, { query: "?interval=2m" });
  assert.equal(view.last.interval, "1m");
  assert.deepEqual(view.last.wrong, ["interval"]);
  app.pickInterval("5m");
  assert.deepEqual(host.vth.ui.query.at(-1), { interval: "5m" });
  assert.ok(view.last.panels.candles.length <= 7);
});
