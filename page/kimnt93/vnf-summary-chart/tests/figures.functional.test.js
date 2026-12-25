"use strict";
// The reads, the scaling and `figuresOf` together, over a fake host in the shape of equitysi/vn30-basis-1m: 22 sessions of
// made-up bars over the roll of 17/18 December 2026. `sessionRows` in bars.js says what the bars are; the numbers here were
// worked out by hand from that rule, before the module ran.
//
//   last       10:42 today: 1,845.2 + 7.2 = 1,852.40
//   change     against 14:45 on 23 December: 1,852.4 − 1,846.1 = +6.30; ÷ 1,846.1 = +0.3413 %
//   premium    7.2 ÷ 1,845.2 = +0.3902 %
//   z-score    the last 60 basis values are 09:42 to 10:42 without 10:30: 29 times 6.5, 30 times 5.5 and 7.2.
//              As distances from 6: sum 14.5 − 15 + 1.2 = 0.7, mean 0.011667; squares 59 × 0.25 + 1.44 = 16.19;
//              16.19 − 60 × 0.011667² = 16.181833; ÷ 59 = 0.274268; root 0.523706; (1.2 − 0.011667) ÷ 0.523706 = +2.2691
//   spread     −2.70 at 10:42
//   volume     08:46 to 10:42 is 117 minutes, 116 with a bar: 116 × 1,260 = 146,160
//   usual      the 20 sessions from 26 November: ten of 800 and ten of 1,000 for 117 minutes, less the missing 10:15 of
//              23 December: (18,000 × 117 − 1,000) ÷ 20 = 105,250; 146,160 ÷ 105,250 = 1.3887 times
//   used       23 December: 149 + 90 + 1 = 240 bars after 09:00, all with the index; today 101, 100 with the index
//              VN30F2M, at even minutes: 83 + 45 = 128 on 23 December; today 59 less 09:30 = 58
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const F = require(path.join(__dirname, "..", "src", "figures.js"));
const { EXPECTED, NOW, at, fakeHost, readBars, shown } = require("./bars.js");

const near = (value, expected) => assert.ok(Math.abs(value - expected) < 5e-5, `${value} is not ${expected}`);
async function figures(options, view) {
  const host = fakeHost(options);
  const bars = await readBars(host.vth, F);
  return { host, bars, result: F.figuresOf({ ...bars, now: NOW, ...view }) };
}

test("the figures of now are the ones worked out by hand", async () => {
  const { result } = await figures();
  assert.deepEqual(shown(result), {
    last: "1852.40",
    change: "6.30",
    change_pct: "0.34",
    basis: "7.20",
    premium: "0.39",
    zscore: "2.27",
    calendar_spread: "-2.70",
    volume_today: "146160",
    volume_ratio: "1.39",
    state: "live",
  });
  assert.deepEqual(shown(result), EXPECTED, "check-page.mjs compares the page with the same numbers");
  near(result.change_pct, 0.34126);
  near(result.premium, 0.3902);
  near(result.zscore, 2.26909);
  near(result.volume_ratio, 1.388694);
  assert.equal(result.last_time, at("2026-12-24 10:42"));
  assert.deepEqual(result.reasons, {});
  assert.deepEqual(result.rolls, [{ last_day: "2026-12-17", first_day: "2026-12-18" }]);
});

test("VN30F1M takes two reads of at most 5,000 rows, and the bar both hold is there once", async () => {
  const { host, bars } = await figures();
  const reads = host.calls.filter((call) => call.method === "market.history");
  assert.deepEqual(reads.map((call) => [call.symbols[0], call.limit]), [["VN30F1M", 5000], ["VN30F1M", 5000], ["VN30F2M", 5000], ["VN30", 5000]]);
  // 21 sessions of 256 bars less one, and 116 today.
  assert.equal(bars.front.length, 21 * 256 - 1 + 116);
  assert.equal(new Set(bars.front.map((bar) => bar.end)).size, bars.front.length);
  assert.equal(bars.front[bars.front.length - 1].close, 1852.4, "in points, from 185,240,000 VND for one contract");
  assert.equal(bars.index[bars.index.length - 1].close, 1845.2);
});

test("the charts: two sessions at 1 minute, and the size changes no figure of now", async () => {
  const { result } = await figures();
  assert.equal(result.candles.length, 255 + 116);
  assert.deepEqual(result.used, { basis: 240 + 100, calendar_spread: 128 + 58 });
  assert.deepEqual(result.total, { basis: 240 + 101, calendar_spread: 255 + 116 });
  const usual = new Map(result.usual_series.map((point) => [point.end, point.value]));
  assert.equal(usual.get(at("2026-12-24 10:14")), 900);
  assert.equal(usual.get(at("2026-12-24 10:15")), 850, "one of the 20 sessions had no trade in this minute");
  for (const interval of ["5m", "15m", "1h"]) {
    const larger = (await figures({}, { interval })).result;
    assert.deepEqual(shown(larger), EXPECTED, interval);
    assert.equal(larger.zscore_series[larger.zscore_series.length - 1].value, result.zscore, interval);
  }
});

test("without VN30F2M only the calendar spread is null", async () => {
  const { result } = await figures({ without: ["VN30F2M"] });
  assert.deepEqual(shown(result), { ...EXPECTED, calendar_spread: "missing" });
  assert.deepEqual(result.reasons.calendar_spread, { reason: "missing", symbol: "VN30F2M" });
  assert.deepEqual(Object.keys(result.reasons), ["calendar_spread", "calendar_spread_time"]);
});

test("without VN30 only the basis, the premium and the z-score are null", async () => {
  const { result } = await figures({ without: ["VN30"] });
  assert.deepEqual(shown(result), { ...EXPECTED, basis: "missing", premium: "missing", zscore: "missing" });
  assert.deepEqual(result.reasons.zscore, { reason: "missing", symbol: "VN30" });
  assert.deepEqual(Object.keys(result.reasons), ["basis", "premium", "basis_time", "zscore"]);
});

test("without VN30F1M no figure has a value, and each says so", async () => {
  const { result } = await figures({ without: ["VN30F1M"] });
  const { state, ...values } = shown(result);
  assert.deepEqual(new Set(Object.values(values)), new Set(["missing"]));
  assert.deepEqual(result.candles, []);
});
