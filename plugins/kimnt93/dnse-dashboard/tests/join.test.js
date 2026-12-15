"use strict";
// The basis and the calendar spread on fixed series: they join only on the bars both series have, never fill a gap,
// and a missing contract leaves its panel empty with the command to download it.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const main = require(path.join(__dirname, "..", "1.0.0", "main.js"));

const minute = (hhmm) => Date.parse(`2026-12-04T${hhmm}:00Z`);
const bars = (rows) => rows.map(([hhmm, close]) => ({ end: minute(hhmm), open: close, high: close, low: close, close, volume: 1 }));

test("the basis is the future's close minus the index's, and the premium a fraction of the index, on common bars only", () => {
  const future = bars([["02:01", 1852.4], ["02:02", 1853.0], ["02:03", 1851.0], ["02:05", 1850.0]]);
  const index = bars([["02:01", 1845.2], ["02:03", 1846.0], ["02:04", 1847.0], ["02:05", 1850.0]]);
  const joined = main.basisJoin(future, index, "1m");
  assert.deepEqual(joined.points.map((p) => p.end), [minute("02:01"), minute("02:03"), minute("02:05")]);
  assert.deepEqual(joined.points.map((p) => Number(p.value.toFixed(6))), [7.2, 5, 0]);
  assert.equal(Number(joined.points[0].premium.toFixed(6)), Number((7.2 / 1845.2).toFixed(6)));
  assert.equal(joined.used, 3);
  assert.equal(joined.total, 4);
  assert.equal(main.usedNote(joined, "Basis"), "Basis uses 3 of 4 bars: it is drawn only where both series have a bar.");
});

test("the calendar spread is the far contract minus the near one, on common bars only", () => {
  const near = bars([["02:01", 1852.4], ["02:02", 1853.0], ["02:03", 1851.0]]);
  const far = bars([["02:02", 1850.3], ["02:03", 1848.9], ["02:04", 1849.0]]);
  const joined = main.spreadJoin(far, near, "1m");
  assert.deepEqual(joined.points.map((p) => [p.end, Number(p.value.toFixed(6))]), [
    [minute("02:02"), -2.7],
    [minute("02:03"), -2.1],
  ]);
  assert.equal(main.usedNote({ points: [], used: 2, total: 2 }, "Spread"), null);
});

test("with no time in common the join is empty, never filled in", () => {
  const joined = main.basisJoin(bars([["02:01", 1]]), bars([["02:02", 1]]), "1m");
  assert.deepEqual(joined, { points: [], used: 0, total: 1 });
});

test("daily bars join on the Vietnam date, since a future's day and the index's end at different minutes", () => {
  const future = [{ end: Date.parse("2026-12-04T07:45:00Z"), open: 1, high: 1, low: 1, close: 1860, volume: 1 }];
  const index = [{ end: Date.parse("2026-12-04T08:00:00Z"), open: 1, high: 1, low: 1, close: 1850, volume: 1 }];
  assert.equal(main.basisJoin(future, index, "1m").used, 0);
  assert.equal(main.basisJoin(future, index, "1D").points[0].value, 10);
});

test("the sources: one per needed symbol, a 1-minute dataset before a daily one; a missing contract is named", () => {
  const sources = main.sourcesOf([
    { id: "vn30-basis-1m", source: "dnse", market: "futures", interval: "1m", symbols: ["VN30F1M", "VN30F2M", "VN30"] },
    { id: "vn30-1d", source: "dnse", market: "hose", interval: "1d", symbols: ["VN30", "FPT"] },
    { id: "other", source: "yahoo", market: "index", interval: "1m", symbols: ["VN30F2M"] },
  ]);
  assert.deepEqual(sources, {
    VN30F1M: { dataset: "vn30-basis-1m", base: "1m" },
    VN30F2M: { dataset: "vn30-basis-1m", base: "1m" },
    VN30: { dataset: "vn30-basis-1m", base: "1m" },
  });
  const partial = main.sourcesOf([{ id: "f", source: "dnse", market: "futures", interval: "1m", symbols: ["VN30F1M"] }]);
  assert.deepEqual(main.missingOf(partial), ["VN30F2M", "VN30"]);
  assert.deepEqual(main.commonIntervals({ VN30F1M: { base: "1m" }, VN30: { base: "1d" } }, ["VN30F1M", "VN30"]), ["1D"]);
});

test("a missing contract: its panels are null and the others are drawn", () => {
  const sources = { VN30F1M: { dataset: "f", base: "1m" }, VN30: { dataset: "i", base: "1m" } };
  const raw = { VN30F1M: bars([["02:01", 1852.4], ["02:02", 1853]]), VN30: bars([["02:01", 1845.2], ["02:02", 1846]]) };
  const panels = main.panelsOf(sources, raw, "1m");
  assert.equal(panels.candles.length, 2);
  assert.equal(panels.basis.used, 2);
  assert.equal(panels.spread, null, "no VN30F2M: no spread, and the panel shows the command");
  assert.match(main.COMMANDS.futures, /--symbols VN30F1M,VN30F2M/);
  assert.equal(main.panelsOf({}, {}, "1m").basis, null);
});
