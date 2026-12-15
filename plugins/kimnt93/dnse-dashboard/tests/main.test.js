"use strict";
// The dashboard's controller over a fake host: the datasets of VN30F1M, VN30F2M and VN30 (futures stored in VND per
// contract, as the core does), a sandbox DNSE account, the host's one broker call a second and a snapshot every
// interval. A new bar moves the candles, the basis and the spread at once; an account change shows within 5 s; a
// refused or missing account leaves the charts working.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const main = require(path.join(__dirname, "..", "1.0.0", "main.js"));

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

function refusal(code, message) {
  const error = new Error(message);
  error.code = code;
  return error;
}

function fakeHost(options) {
  const calls = [];
  const streams = [];
  const timers = [];
  const account = {
    snapshot: { at: "2026-12-04T07:30:00Z", cash: "2480000000", positions: [{ symbol: "VN30F1M", qty: "3", avg_price: "1851.30" }], open_orders: [], fills: [] },
    quotes: { VN30F1M: { bid: "1852.4", ask: "1852.5", bid_size: "42", ask_size: "38", at: "2026-12-04T07:30:00Z" }, VN30F2M: null },
  };
  let lastCall = -Infinity;
  const gate = (method) => {
    calls.push(method);
    if (options && options.refuse) throw refusal("PERMISSION", "broker.read is granted to plugins of equitysi only");
    if (Date.now() - lastCall < 1000) throw refusal("RATE_LIMITED", "at most 1 call per second");
    lastCall = Date.now();
  };
  const copy = (value) => JSON.parse(JSON.stringify(value));
  const vth = {
    hello: async () => ({ host_api: 3, theme: "dark", owner: "kimnt93", name: "dnse-dashboard", version: "1.0.0" }),
    market: {
      datasets: async () => (calls.push("market.datasets"), (options && options.datasets) || DATASETS),
      history: async (q) => (calls.push(`market.history ${q.symbols}`), history(q.symbols[0])),
      subscribe: async (q, cb) => (calls.push("market.subscribe"), streams.push({ q, cb }), `bar-${streams.length}`),
      unsubscribe: async () => null,
    },
    broker: {
      accounts: async () => (gate("broker.accounts"), [{ account_id: "acct-00000000000000a1", connector: "dnse-sandbox", environment: "SANDBOX", name: "dnse-sandbox" }]),
      snapshot: async () => (gate("broker.snapshot"), copy(account.snapshot)),
      quote: async (q) => (gate("broker.quote"), copy(account.quotes[q.symbol] ?? null)),
      subscribe: async (q, cb) => {
        gate("broker.subscribe");
        timers.push(setInterval(() => cb(copy(account.snapshot)), q.interval_ms));
        return "acct-sub";
      },
      unsubscribe: async () => (gate("broker.unsubscribe"), null),
    },
    ui: { status: [], query: [], setStatus: async (s) => (vth.ui.status.push(s), null), setQuery: async (q) => (vth.ui.query.push(q), null) },
  };
  return { vth, calls, streams, account, stop: () => timers.forEach(clearInterval) };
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
  const app = main.createDashboard(host.vth, view, { query: options && options.query, hidden: () => false });
  const run = app.start();
  await advance(t, 3500);
  await run;
  t.after(() => {
    app.stop();
    host.stop();
  });
  return { host, view, app };
}

test("with the three datasets and a sandbox account: candles, basis, spread, touch and account", async (t) => {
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
  assert.equal(s.broker.phase, "ready");
  assert.equal(s.broker.snapshot.positions[0].symbol, "VN30F1M");
  assert.equal(s.broker.quotes.VN30F1M.bid, "1852.4");
  assert.equal(s.broker.quotes.VN30F2M, null);
  assert.ok(host.calls.filter((c) => c.startsWith("broker.")).every((c) => /^broker\.(accounts|snapshot|subscribe|quote|unsubscribe)$/.test(c)));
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

test("an account change shows within 5 s", async (t) => {
  const { host, view } = await started(t);
  host.account.snapshot = { ...host.account.snapshot, at: "2026-12-04T07:30:24Z", open_orders: [{ client_order_id: "sbx-1", symbol: "VN30F2M", side: "SELL", type: "LIMIT", qty: "1", filled: "0", price: "1850.0", status: "NEW", at: "2026-12-04T07:30:24Z" }] };
  let seen = null;
  for (let waited = 0; waited <= 5000 && seen === null; waited += 100) {
    await advance(t, 100);
    if (view.last.broker.snapshot.open_orders.length === 1) seen = waited;
  }
  assert.ok(seen !== null && seen <= 5000, `seen after ${seen} ms`);
});

test("the host refuses broker.read: the charts work and the account side says why", async (t) => {
  const { host, view } = await started(t, { refuse: true });
  const s = view.last;
  assert.equal(s.market.phase, "ready");
  assert.equal(s.panels.basis.used, 29);
  assert.equal(s.broker.phase, "refused");
  assert.match(s.broker.message, /equitysi only/);
  assert.deepEqual(host.calls.filter((c) => c.startsWith("broker.")), ["broker.accounts"]);
  assert.equal(host.vth.ui.status.at(-1).state, "running");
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
