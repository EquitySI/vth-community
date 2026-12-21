"use strict";
// The pure half of main.js, with node's own test runner.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const m = require(path.join(__dirname, "..", "1.0.0", "main.js"));

test("the view comes from the address: the sort and the dataset", () => {
  assert.deepEqual(m.readView(""), { sort: "symbol", dataset: null, badSort: false });
  assert.deepEqual(m.readView("?sort=change&dataset=dnse_vn30_1m"), { sort: "change", dataset: "dnse_vn30_1m", badSort: false });
  assert.deepEqual(m.readView("?sort=price"), { sort: "symbol", dataset: null, badSort: true });
  assert.deepEqual(m.viewQuery({ sort: "symbol", dataset: null }), {});
  assert.deepEqual(m.viewQuery({ sort: "volume", dataset: "x" }), { sort: "volume", dataset: "x" });
});

test("the reads stay within the host's limits: 5000 rows a history read, 200 symbols and 8 subscriptions", () => {
  const symbols = Array.from({ length: 400 }, (_, n) => `S${n}`);
  const calls = m.historyCalls(symbols);
  assert.deepEqual(calls.map((c) => c.symbols.length), [160, 160, 80]);
  assert.ok(calls.every((c) => c.limit <= 5000 && c.limit === c.symbols.length * m.SPARK));
  assert.deepEqual(m.historyCalls(["A"]), [{ symbols: ["A"], limit: 30 }]);
  const plan = m.subscribePlan([{ id: "a", symbols }, { id: "b", symbols: ["X"] }]);
  assert.deepEqual(plan.calls.map((c) => [c.dataset, c.symbols.length]), [["a", 200], ["a", 200], ["b", 1]]);
  assert.equal(plan.skipped, 0);
  const many = Array.from({ length: 10 }, (_, n) => ({ id: `d${n}`, symbols: ["A", "B"] }));
  const capped = m.subscribePlan(many);
  assert.equal(capped.calls.length, m.MAX_SUBSCRIPTIONS);
  assert.equal(capped.skipped, 4);
});

test("barsBySymbol reads the columns of vth.market.history, oldest first, and drops bad rows", () => {
  const found = m.barsBySymbol({
    datetime: ["2026-01-02T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "bad"],
    symbol: ["A", "A", "B", "A"],
    open: [1, 1, 1, 1], high: [1, 1, 1, 1], low: [1, 1, 1, 1],
    close: [11, 10, null, 9],
    volume: [5, 4, 3, null],
  });
  assert.deepEqual(found.get("A").map((b) => b.close), [10, 11]);
  assert.equal(found.has("B"), false);
  assert.equal(m.barsBySymbol(null).size, 0);
});

test("a bar event, flat or nested, moves a row; an old bar is dropped", () => {
  assert.deepEqual(m.barOf({ symbol: "A", interval: "1m", end: "t2", open: 1, high: 1, low: 1, close: 2, volume: 3 }), { symbol: "A", end: "t2", close: 2, volume: 3 });
  assert.deepEqual(m.barOf({ symbol: "A", bar: { datetime: "t2", close: 2 } }), { symbol: "A", end: "t2", close: 2, volume: null });
  assert.equal(m.barOf({ symbol: "A", end: "t2", close: "2" }), null);
  assert.equal(m.barOf(null), null);
  const bars = [{ end: "2026-01-01T00:01:00Z", close: 10, volume: 1 }];
  assert.equal(m.applyBar(bars, { end: "2026-01-01T00:01:00Z", close: 11, volume: 2 }), "up");
  assert.equal(bars.length, 1);
  assert.equal(m.applyBar(bars, { end: "2026-01-01T00:01:00Z", close: 11, volume: 2 }), null, "nothing changed");
  assert.equal(m.applyBar(bars, { end: "2026-01-01T00:02:00Z", close: 9, volume: 1 }), "down");
  assert.equal(bars.length, 2);
  assert.equal(m.applyBar(bars, { end: "2026-01-01T00:00:00Z", close: 1, volume: 1 }), null, "an older bar");
  assert.equal(m.applyBar([], { end: "t", close: 1, volume: 1 }), "same");
  const full = Array.from({ length: 30 }, (_, n) => ({ end: `t${String(n).padStart(2, "0")}`, close: n, volume: 0 }));
  m.applyBar(full, { end: "t99", close: 1, volume: 0 });
  assert.equal(full.length, 30);
});

test("figures: the last close, the change against the previous close, the last volume", () => {
  assert.deepEqual(m.figures([{ close: 100, volume: 1 }, { close: 101, volume: 7 }]), { last: 101, change: 0.01, volume: 7 });
  assert.deepEqual(m.figures([{ close: 100, volume: null }]), { last: 100, change: null, volume: null });
  assert.deepEqual(m.figures([]), { last: null, change: null, volume: null });
});

test("sorting puts the missing figures last", () => {
  const rows = [
    { dataset: "d", symbol: "B", change: 0.02, volume: null },
    { dataset: "d", symbol: "A", change: null, volume: 5 },
    { dataset: "d", symbol: "C", change: -0.01, volume: 9 },
  ];
  assert.deepEqual(m.sortRows(rows, "symbol").map((r) => r.symbol), ["A", "B", "C"]);
  assert.deepEqual(m.sortRows(rows, "change").map((r) => r.symbol), ["B", "C", "A"]);
  assert.deepEqual(m.sortRows(rows, "volume").map((r) => r.symbol), ["C", "A", "B"]);
});

test("words: price, change with its arrow, volume, sparkline", () => {
  assert.equal(m.formatPrice(24350), "24,350");
  assert.equal(m.formatPrice(123.456), "123.5");
  assert.equal(m.formatPrice(1.2345), "1.23");
  assert.equal(m.formatPrice(null), "unknown");
  assert.equal(m.formatChange(0.0087), "▲ +0.87 %");
  assert.equal(m.formatChange(-0.0123), "▼ -1.23 %");
  assert.equal(m.formatChange(0), "0.00 %");
  assert.equal(m.formatChange(null), "unknown");
  assert.equal(m.formatVolume(1234567), "1.2M");
  assert.equal(m.sparkPoints([1, 3], 100, 20), "0.0,19.0 100.0,1.0");
  assert.equal(m.sparkPoints([], 100, 20), "");
  assert.equal(m.sparkText("A", []), "A: no closes yet");
  assert.match(m.sparkText("A", [1, 3, 2]), /^A, last 3 closes: low 1.00, high 3.00, last 2.00$/);
});

test("it draws at most twice a second", () => {
  assert.equal(m.mayRender(null, 0), true);
  assert.equal(m.mayRender(1000, 1400), false);
  assert.equal(m.mayRender(1000, 1500), true);
});
