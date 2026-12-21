"use strict";
// The pure helpers of chart.js: bars from a history answer, the intervals made from 1-minute bars, Vietnam time, the
// trading session, the futures' unit and the number words.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const Chart = require(path.join(__dirname, "..", "1.0.0", "chart.js"));

const at = (iso) => Date.parse(iso);
const bar = (iso, open, high, low, close, volume) => ({ end: at(iso), open, high, low, close, volume });

test("barsOf keeps one symbol, oldest first, and drops a row with a price that is not a number", () => {
  const history = {
    datetime: ["2026-12-04T02:02:00Z", "2026-12-04T02:01:00Z", "2026-12-04T02:01:00Z", "2026-12-04T02:03:00Z"],
    symbol: ["VN30F1M", "VN30F1M", "VN30", "VN30F1M"],
    open: [2, 1, 9, 3],
    high: [2, 1, 9, Number.NaN],
    low: [2, 1, 9, 3],
    close: [2, 1, 9, 3],
    volume: [5, 4, 0, 1],
  };
  const bars = Chart.barsOf(history, "VN30F1M");
  assert.deepEqual(bars.map((b) => b.close), [1, 2]);
  assert.equal(bars[0].end, at("2026-12-04T02:01:00Z"));
  assert.deepEqual(Chart.barsOf({}, "VN30F1M"), []);
});

test("a 5-minute bar ends on its boundary and sums the 1-minute bars inside it", () => {
  const minutes = [
    bar("2026-12-04T02:01:00Z", 10, 12, 9, 11, 1),
    bar("2026-12-04T02:02:00Z", 11, 13, 10, 12, 2),
    bar("2026-12-04T02:05:00Z", 12, 12, 8, 9, 3),
    bar("2026-12-04T02:06:00Z", 9, 10, 9, 10, 4),
  ];
  const five = Chart.resample(minutes, "5m", "1m");
  assert.equal(five.length, 2);
  assert.deepEqual(
    { end: five[0].end, open: five[0].open, high: five[0].high, low: five[0].low, close: five[0].close, volume: five[0].volume, count: five[0].count },
    { end: at("2026-12-04T02:05:00Z"), open: 10, high: 13, low: 8, close: 9, volume: 6, count: 3 },
  );
  assert.equal(five[1].end, at("2026-12-04T02:10:00Z"));
  assert.deepEqual(Chart.resample(minutes, "1m", "1m"), minutes);
});

test("a day is the Vietnam date of its bars, so 23:59 UTC belongs to the next Vietnam day", () => {
  const bars = [
    bar("2026-12-03T16:59:00Z", 1, 1, 1, 1, 1),
    bar("2026-12-03T17:01:00Z", 2, 2, 2, 2, 1),
    bar("2026-12-04T07:45:00Z", 3, 3, 3, 3, 1),
  ];
  const days = Chart.resample(bars, "1D", "1m");
  assert.equal(days.length, 2);
  assert.equal(days[1].open, 2);
  assert.equal(days[1].close, 3);
  assert.equal(days[1].end, at("2026-12-04T07:45:00Z"));
});

test("daily bars make only 1D", () => {
  assert.deepEqual(Chart.intervalsFor("1d"), ["1D"]);
  assert.equal(Chart.resample([], "5m", "1d"), null);
  assert.deepEqual(Chart.intervalsFor("1m"), ["1m", "5m", "15m", "1h", "1D"]);
});

test("upsert replaces a re-sent bar, adds a new one and keeps the newest", () => {
  const bars = [bar("2026-12-04T02:01:00Z", 1, 1, 1, 1, 1), bar("2026-12-04T02:02:00Z", 2, 2, 2, 2, 1)];
  const grown = Chart.upsert(bars, bar("2026-12-04T02:02:00Z", 2, 3, 2, 3, 5), 10);
  assert.equal(grown.length, 2);
  assert.equal(grown[1].close, 3);
  const added = Chart.upsert(grown, bar("2026-12-04T02:03:00Z", 4, 4, 4, 4, 1), 2);
  assert.deepEqual(added.map((b) => b.close), [3, 4]);
  assert.equal(bars[1].close, 2, "the input is not changed");
});

test("a future stored in VND per contract reads in index points; an index is never divided", () => {
  const vnd = [bar("2026-12-04T02:01:00Z", 185240000, 185250000, 185200000, 185240000, 9)];
  assert.equal(Chart.pointsScale("future", vnd), 100000);
  assert.equal(Chart.scaled(vnd, 100000)[0].close, 1852.4);
  assert.equal(Chart.pointsScale("future", [bar("2026-12-04T02:01:00Z", 1852, 1853, 1851, 1852.4, 9)]), 1);
  assert.equal(Chart.pointsScale("index", vnd), 1);
});

test("the session is Monday to Friday, 09:00 to 11:30 and 13:00 to 14:45 in Vietnam time", () => {
  assert.equal(Chart.sessionOpen(at("2026-12-04T02:00:00Z")), true, "Friday 09:00");
  assert.equal(Chart.sessionOpen(at("2026-12-04T05:00:00Z")), false, "Friday 12:00, lunch");
  assert.equal(Chart.sessionOpen(at("2026-12-04T07:45:00Z")), true, "Friday 14:45");
  assert.equal(Chart.sessionOpen(at("2026-12-04T08:00:00Z")), false, "Friday 15:00");
  assert.equal(Chart.sessionOpen(at("2026-12-05T03:00:00Z")), false, "Saturday");
});

test("numbers read as the design writes them", () => {
  assert.equal(Chart.price(1852.4), "1,852.40");
  assert.equal(Chart.price(129500), "129,500");
  assert.equal(Chart.price(Number.NaN), "unknown");
  assert.equal(Chart.signed(7.2), "+7.20");
  assert.equal(Chart.signed(-2.7), "-2.70");
  assert.equal(Chart.percent(0.0039), "+0.39 %");
  assert.equal(Chart.minuteOf(at("2026-12-04T07:31:07Z")), "14:31");
  assert.equal(Chart.dateTimeOf(at("2026-12-04T07:31:07Z")), "2026-12-04 14:31");
  assert.equal(Chart.ago(40), "Updated 40 s ago");
  assert.equal(Chart.ago(600), "Updated 10 min ago");
  assert.deepEqual(Chart.ticks(0, 10, 5), [0, 2, 4, 6, 8, 10]);
});
