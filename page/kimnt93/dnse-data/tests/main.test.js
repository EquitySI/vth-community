"use strict";
// The explorer's model and its controller, over a fake host that has three `dnse` datasets and sends bars as the core's
// feed would: the table, the chart, the address, the empty and refused states, and a new bar on the chart within 5 s.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const main = require(path.join(__dirname, "..", "1.0.0", "main.js"));

const DATASETS = [
  { id: "dnse-futures-1m", source: "dnse", market: "futures", interval: "1m", symbols: ["VN30F2M", "VN30F1M"] },
  { id: "dnse-index-1m", source: "dnse", market: "index", interval: "1m", symbols: ["VN30"] },
  { id: "vn30-daily", source: "dnse", market: "hose", interval: "1d", symbols: ["FPT", "VN30"] },
  { id: "btc-1d", source: "binance", market: "spot", interval: "1d", symbols: ["BTCUSDT"] },
];

/** `count` 1-minute bars of `symbol` ending at `last`, in VND per contract for a future as the core stores them. */
function history(symbol, last, count) {
  const out = { datetime: [], symbol: [], open: [], high: [], low: [], close: [], volume: [] };
  const unit = /F\dM$/.test(symbol) ? 100000 : 1;
  for (let n = count - 1; n >= 0; n -= 1) {
    const close = 1850 + ((count - n) % 7);
    out.datetime.push(new Date(last - n * 60000).toISOString().replace(".000Z", "Z"));
    out.symbol.push(symbol);
    out.open.push((close - 0.5) * unit);
    out.high.push((close + 1) * unit);
    out.low.push((close - 1) * unit);
    out.close.push(close * unit);
    out.volume.push(100 + n);
  }
  return out;
}

/** A host with `datasets`, the bars above, and a `bar` stream the test drives; it records every call. */
function fakeHost(datasets, last) {
  const calls = [];
  const streams = [];
  const vth = {
    market: {
      datasets: async () => (calls.push("market.datasets"), datasets),
      history: async (q) => (calls.push(`market.history ${q.dataset} ${q.symbols.join(",")}`), history(q.symbols[0], last, 40)),
      subscribe: async (q, cb) => (calls.push(`market.subscribe ${q.dataset}`), streams.push({ q, cb }), `sub-${streams.length}`),
      unsubscribe: async () => null,
    },
    ui: {
      status: [],
      query: [],
      setStatus: async (s) => (vth.ui.status.push(s), null),
      setQuery: async (q) => (vth.ui.query.push(q), null),
    },
  };
  return { vth, calls, streams };
}

const recorder = () => ({ renders: 0, last: null, render(state) { this.renders += 1; this.last = state; }, point() {} });

test("rowsOf lists one row per dnse symbol, futures first, a 1-minute dataset before a daily one", () => {
  const rows = main.rowsOf(DATASETS);
  assert.deepEqual(rows.map((r) => [r.symbol, r.kind, r.dataset, r.base]), [
    ["VN30F1M", "future", "dnse-futures-1m", "1m"],
    ["VN30F2M", "future", "dnse-futures-1m", "1m"],
    ["VN30", "index", "dnse-index-1m", "1m"],
    ["FPT", "stock", "vn30-daily", "1d"],
  ]);
  assert.equal(main.kindOf("VN30", "futures"), "index", "a panel dataset's index is an index");
  assert.equal(main.kindOf("VN30F2512", "index"), "future");
});

test("the address is the view; a wrong part is the default and is named", () => {
  assert.deepEqual(main.readQuery("?symbol=vn30&interval=15m&kind=index"), { query: { symbol: "VN30", interval: "15m", kind: "index" }, wrong: [] });
  assert.deepEqual(main.readQuery("interval=2m&kind=bond"), { query: { symbol: "VN30F1M", interval: "5m", kind: null }, wrong: ["interval", "kind"] });
  assert.deepEqual(main.queryRecord({ symbol: "VN30F1M", interval: "5m", kind: null }), {});
  assert.deepEqual(main.queryRecord({ symbol: "VN30", interval: "1h", kind: "index" }), { symbol: "VN30", interval: "1h", kind: "index" });
});

test("the feed is live while the exchange trades and the last bar is recent, stale when not, closed outside", () => {
  const friday = Date.parse("2026-12-04T07:31:00Z");
  const row = { base: "1m", last: friday - 60000 };
  assert.equal(main.feedOf(row, friday).state, "live");
  assert.deepEqual(main.feedOf({ base: "1m", last: friday - 600000 }, friday), { state: "stale", text: "Updated 10 min ago" });
  assert.equal(main.feedOf(row, Date.parse("2026-12-05T03:00:00Z")).state, "closed");
  assert.equal(main.feedOf({ base: "1m", last: null }, friday).state, "none");
});

test("with dnse datasets the explorer charts the address's symbol, covers every row and follows each dataset", async () => {
  const last = Date.parse("2026-12-04T07:30:00Z");
  const host = fakeHost(DATASETS, last);
  const view = recorder();
  const app = main.createExplorer(host.vth, view, { query: "?interval=1m", now: () => last + 30000 });
  await app.start();
  const state = view.last;
  assert.equal(state.phase, "ready");
  assert.equal(state.query.symbol, "VN30F1M");
  assert.equal(state.series.length, 40);
  assert.equal(state.series[39].close, 1850 + (40 % 7), "a future stored in VND per contract is drawn in points");
  assert.ok(state.rows.every((r) => r.count === 40 && r.last === last));
  assert.deepEqual(host.streams.map((s) => s.q.dataset), ["dnse-futures-1m", "dnse-index-1m", "vn30-daily"]);
  assert.ok(!host.calls.some((c) => c.includes("btc-1d")), "a dataset of another source is never read");
  assert.equal(host.vth.ui.status.at(-1).state, "running");
});

test("a new bar of the feed is on the chart at once, well inside 5 s", async () => {
  const last = Date.parse("2026-12-04T07:30:00Z");
  const host = fakeHost(DATASETS, last);
  const view = recorder();
  let clock = last;
  const app = main.createExplorer(host.vth, view, { query: "?interval=1m", now: () => clock });
  await app.start();
  const renders = view.renders;
  const stream = host.streams.find((s) => s.q.symbols.includes("VN30F1M"));
  const sent = Date.now();
  clock = last + 60000;
  stream.cb({ symbol: "VN30F1M", interval: "1m", end: "2026-12-04T07:31:00Z", open: 185300000, high: 185400000, low: 185200000, close: 185390000, volume: 12 });
  assert.ok(Date.now() - sent < 5000);
  assert.ok(view.renders > renders);
  assert.equal(view.last.series.at(-1).close, 1853.9);
  assert.equal(view.last.series.at(-1).end, Date.parse("2026-12-04T07:31:00Z"));
  const row = view.last.rows.find((r) => r.symbol === "VN30F1M");
  assert.equal(row.last, Date.parse("2026-12-04T07:31:00Z"));
  stream.cb({ symbol: "VN30F1M", interval: "1m", end: "2026-12-04T07:31:00Z", open: 185300000, high: 185500000, low: 185200000, close: 185450000, volume: 20 });
  assert.equal(view.last.series.length, 41, "a re-sent bar replaces the one it grows from");
  assert.equal(view.last.series.at(-1).close, 1854.5);
});

test("picking an interval redraws from the bars already read and writes the address", async () => {
  const last = Date.parse("2026-12-04T07:30:00Z");
  const host = fakeHost(DATASETS, last);
  const view = recorder();
  const app = main.createExplorer(host.vth, view, { query: "", now: () => last });
  await app.start();
  const reads = host.calls.length;
  app.pickInterval("15m");
  assert.equal(host.calls.length, reads, "no new read");
  assert.ok(view.last.series.length <= 4);
  assert.deepEqual(host.vth.ui.query.at(-1), { interval: "15m" });
  await app.pickSymbol("FPT");
  assert.equal(view.last.query.interval, "1D", "a daily dataset is drawn at 1D");
});

test("no dnse dataset: the empty state and a disconnected status", async () => {
  const host = fakeHost([DATASETS[3]], Date.now());
  const view = recorder();
  await main.createExplorer(host.vth, view, { query: "" }).start();
  assert.equal(view.last.phase, "empty");
  assert.equal(host.vth.ui.status.at(-1).state, "disconnected");
});

test("a symbol of the address that no dataset has falls back to the first future and says so", async () => {
  const host = fakeHost(DATASETS, Date.parse("2026-12-04T07:30:00Z"));
  const view = recorder();
  await main.createExplorer(host.vth, view, { query: "?symbol=HPG" }).start();
  assert.equal(view.last.query.symbol, "VN30F1M");
  assert.deepEqual(view.last.wrong, ["symbol"]);
});

test("a refused read: the error state and a disconnected status", async () => {
  const host = fakeHost(DATASETS, Date.now());
  host.vth.market.datasets = async () => {
    const error = new Error("the manifest does not ask for market.read");
    error.code = "PERMISSION";
    throw error;
  };
  const view = recorder();
  await main.createExplorer(host.vth, view, { query: "" }).start();
  assert.equal(view.last.phase, "error");
  assert.match(host.vth.ui.status.at(-1).detail, /market\.read/);
});
