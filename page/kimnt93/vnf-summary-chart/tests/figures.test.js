"use strict";
// The rules VN-R1 to VN-R13 of EquitySI/vth-community#53 (VN-R6 belongs to the page), each with a case it allows and the
// wrong answer it refuses. The numbers were worked out by hand; every bar is made up. "property" tests draw 1,000 cases
// from a fixed seed.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const F = require(path.join(__dirname, "..", "src", "figures.js"));
const { SESSIONS, at, bar, clocks, day, random } = require("./bars.js");

const CASES = 1000;
const near = (value, expected, within = 5e-3) => assert.ok(value !== null && Math.abs(value - expected) < within, `${value} is not ${expected}`);
/** `figuresOf` at a Vietnam time, with the symbols that are not given as missing ones. */
const figures = (now, input) => F.figuresOf({ front: null, next: null, index: null, ...input, now: at(now) });
/** The entry of a series at a clock time. */
const valueAt = (series, time) => series.find((point) => point.end === at(time)).value;
/** VN30F1M and VN30 bars whose basis is `values`, at `times`, over an index of 1,800. */
const pair = (times, values) => ({
  front: times.map((time, n) => bar(time, 1800 + values[n])),
  index: times.map((time) => bar(time, 1800)),
});
const WORKED = [7.2, 5.0, 6.1, 5.5, 9.0];
const plain = (values, divisor) => {
  const mean = values.reduce((sum, value) => sum + value, 0) / values.length;
  return (values[values.length - 1] - mean) / Math.sqrt(values.reduce((sum, value) => sum + (value - mean) ** 2, 0) / divisor);
};

// ---- VN-R1: the basis, only where both have a bar ----

test("VN-R1 allowed: 1,852.4 - 1,845.2 at 09:01 is a basis of +7.20 and a premium of +0.39%", () => {
  const got = figures("2026-12-24 09:01:20", { front: [bar("2026-12-24 09:01", 1852.4)], index: [bar("2026-12-24 09:01", 1845.2)] });
  assert.equal(got.basis, 7.2);
  near(got.premium, 0.3902, 5e-5);
  assert.equal(got.basis_time, at("2026-12-24 09:01"));
  assert.deepEqual(got.basis_series, [{ value: 7.2, premium: got.premium, end: at("2026-12-24 09:01") }]);
});

test("VN-R1 refused: VN30F1M of 09:02 minus the index of 09:01", () => {
  const front = day("2026-12-24", [["09:01", 1852.4], ["09:02", 1860.0]]);
  const got = figures("2026-12-24 09:02:20", { front, index: [bar("2026-12-24 09:01", 1845.2)] });
  assert.equal(valueAt(got.basis_series, "2026-12-24 09:02"), null, "14.80 would be a basis of two different minutes");
  assert.equal(got.basis, 7.2, "the basis of now is the one of 09:01, and says so");
  assert.equal(got.basis_time, at("2026-12-24 09:01"));
  assert.deepEqual([got.used.basis, got.total.basis], [1, 2]);
});

test("VN-R1 property: a basis at exactly the minutes both have, from the closes of that minute", () => {
  const next = random(5601);
  const minutes = clocks("09:01", "09:30").map((clock) => `2026-12-24 ${clock}`);
  for (let n = 0; n < CASES; n += 1) {
    const draw = (base) => minutes.filter(() => next() < 0.6).map((time) => bar(time, Math.round((base + next() * 20) * 10) / 10));
    const front = draw(1850);
    const index = draw(1840);
    const got = figures("2026-12-24 09:30:20", { front, index });
    const closes = new Map(index.map((b) => [b.end, b.close]));
    assert.equal(got.basis_series.length, front.length);
    got.basis_series.forEach((point, k) => {
      if (!closes.has(front[k].end)) assert.equal(point.value, null);
      else assert.ok(Math.abs(point.value - (front[k].close - closes.get(front[k].end))) < 1e-6);
    });
    assert.equal(got.used.basis, front.filter((b) => closes.has(b.end)).length);
  }
});

test("the calendar spread is VN30F2M - VN30F1M on common minutes only", () => {
  const front = day("2026-12-24", [["10:01", 1852.4], ["10:02", 1853.0], ["10:03", 1851.0]]);
  const next = day("2026-12-24", [["10:02", 1850.3], ["10:04", 1849.0]]);
  const got = figures("2026-12-24 10:04:20", { front, next });
  assert.equal(got.calendar_spread, -2.7);
  assert.equal(got.calendar_spread_time, at("2026-12-24 10:02"));
  assert.deepEqual(got.calendar_series.map((point) => point.value), [null, -2.7, null]);
  assert.deepEqual([got.used.calendar_spread, got.total.calendar_spread], [1, 3]);
  const apart = figures("2026-12-24 10:04:20", { front, next: next.slice(1) });
  assert.equal(apart.calendar_spread, null);
  assert.deepEqual(apart.reasons.calendar_spread, { reason: "no_common" });
});

// ---- VN-R2: the z-score ----

test("VN-R2 allowed: both z-scores of the worked example, +1.53 and then +0.30", () => {
  near(F.zscoreOf(WORKED, 5).value, 1.53);
  near(F.zscoreOf(WORKED, 5).value, 2.44 / Math.sqrt(10.132 / 4), 1e-9);
  near(F.zscoreOf([...WORKED, 7.0], 5).value, 0.3);
});

test("VN-R2 refused: the same values divided by n, +1.71; a number from 12 values with N = 60", () => {
  near(plain(WORKED, 5), 1.71);
  assert.ok(Math.abs(F.zscoreOf(WORKED, 5).value - plain(WORKED, 5)) > 0.1);
  const times = clocks("09:01", "09:12").map((clock) => `2026-12-24 ${clock}`);
  const got = figures("2026-12-24 09:12:20", pair(times, times.map((_, n) => 5 + (n % 3))));
  assert.equal(got.zscore, null);
  assert.equal(got.zscore_window, 60);
  assert.deepEqual(got.reasons.zscore, { reason: "collecting", have: 12, need: 60, since: "start" });
  assert.ok(got.zscore_series.every((point) => point.value === null && point.reason === "collecting"));
});

test("VN-R2: the window is the last N values, the present one included", () => {
  const times = clocks("09:01", "09:21").map((clock) => `2026-12-24 ${clock}`);
  // An outlier first, then 19 times 5 and a 6: with N = 20 the outlier is out, and one apart from 19 equal ones is 19 / sqrt(20).
  const got = figures("2026-12-24 09:21:20", { ...pair(times, [100, ...Array(19).fill(5), 6]), window: 20 });
  near(got.zscore, 4.2485, 5e-5);
  assert.equal(got.zscore_window, 20);
  near(valueAt(got.zscore_series, "2026-12-24 09:20"), -0.2236, 5e-5); // (5 - 9.75) / (95 / sqrt(20))
});

test("VN-R2 property: never above (N - 1) / sqrt(N), 4.25 for 20 and 7.62 for 60, and moved by no constant", () => {
  assert.equal(((20 - 1) / Math.sqrt(20)).toFixed(2), "4.25");
  assert.equal(((60 - 1) / Math.sqrt(60)).toFixed(2), "7.62");
  const next = random(5602);
  for (let n = 0; n < CASES; n += 1) {
    const size = [5, 20, 60, 120][Math.floor(next() * 4)];
    // Half of the cases have one value far away from the others, at the end: they come close to the limit.
    const values = Array.from({ length: size + 3 }, () => Math.round(next() * 100) / 10);
    if (next() < 0.5) values[values.length - 1] += 1000;
    const { value } = F.zscoreOf(values, size);
    assert.ok(Math.abs(value) <= (size - 1) / Math.sqrt(size) + 1e-9, `${value} for N = ${size}`);
    near(value, plain(values.slice(-size), size - 1), 1e-9);
    near(F.zscoreOf(values.map((v) => v + 64), size).value, value, 1e-6);
  }
});

// ---- VN-R3: the z-score restarts at the roll ----

const ROLL = [{ last_day: "2026-12-17", first_day: "2026-12-18" }];

test("VN-R3 allowed: 09:01 to 09:12 on 18 December 2026 is 12 of 60 since the roll", () => {
  const before = clocks("09:01", "11:30").map((clock) => `2026-12-17 ${clock}`);
  const after = clocks("09:01", "09:12").map((clock) => `2026-12-18 ${clock}`);
  const times = [...before, ...after];
  const got = figures("2026-12-18 09:12:20", pair(times, times.map((_, n) => 5 + (n % 3))));
  assert.equal(got.zscore, null);
  assert.deepEqual(got.reasons.zscore, { reason: "collecting", have: 12, need: 60, since: "roll" });
  assert.notEqual(valueAt(got.zscore_series, "2026-12-17 11:30"), null, "the old contract keeps its own z-scores");
});

test("VN-R3 refused: -1.75 from four values before the roll and one after it", () => {
  const values = [7.2, 5.0, 6.1, 5.5, -3.0];
  near(plain(values, 4), -1.75);
  const times = ["2026-12-17 14:28", "2026-12-17 14:29", "2026-12-17 14:30", "2026-12-17 14:45", "2026-12-18 09:01"];
  const points = times.map((time, n) => ({ end: at(time), value: values[n] }));
  assert.deepEqual(F.zscoresOf(points, 5, ROLL)[4], { end: at("2026-12-18 09:01"), value: null, reason: "collecting", have: 1, need: 5, since: "roll" });
});

test("VN-R3 property: the values before the roll change no z-score after it", () => {
  const next = random(5603);
  for (let n = 0; n < CASES; n += 1) {
    const size = 5 + Math.floor(next() * 16);
    const draw = (date, count) => clocks("09:01", "10:30").slice(0, count).map((clock) => ({ end: at(`${date} ${clock}`), value: Math.round(next() * 100) / 10 }));
    const old = draw("2026-12-17", 1 + Math.floor(next() * 30));
    const fresh = draw("2026-12-18", 1 + Math.floor(next() * 40));
    const both = F.zscoresOf([...old, ...fresh], size, ROLL).slice(old.length);
    assert.deepEqual(both, F.zscoresOf(fresh, size, ROLL));
    assert.equal(both.filter((point) => point.reason === "collecting").length, Math.min(fresh.length, size - 1));
  }
});

// ---- VN-R4: the volume against usual ----

/** Five sessions up to the roll of 17 December, with their volumes up to 09:30, half of each at 08:46; then 10,000 more. */
const EARLIER = ["2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"];
const earlier = (volumes) =>
  volumes.flatMap((volume, n) => day(EARLIER[EARLIER.length - volumes.length + n], [["08:46", 1850, volume / 2], ["09:30", 1850, volume / 2], ["10:00", 1850, 10000]]));

test("VN-R4 allowed: 140 contracts by 09:30 against a mean of 100 is 1.4 times, also over a roll", () => {
  const front = [...earlier([100, 120, 80, 110, 90]), ...day("2026-12-18", [["09:10", 1850, 60], ["09:30", 1850, 80]])];
  const got = figures("2026-12-18 09:30:20", { front });
  assert.equal(got.volume_today, 140);
  assert.equal(got.volume_ratio, 1.4);
  assert.equal(got.rolls.length, 1, "the roll of 17/18 December is among these bars");
  // 08:46 has a usual 50 and 09:30 too; at 09:10 no session had a trade, and that is a level of 0.
  assert.deepEqual(got.usual_series.slice(-2).map((point) => point.value), [0, 50]);
  assert.deepEqual(got.volume_series.slice(-2).map((point) => point.value), [60, 80]);
});

test("VN-R4 allowed: 142,300 / 101,640 is 1.4 times", () => {
  const front = [...earlier([100000, 103280, 101640, 101000, 102280]), bar("2026-12-18 09:30", 1850, 142300)];
  assert.equal(figures("2026-12-18 09:30:20", { front }).volume_ratio.toFixed(1), "1.4");
});

test("VN-R4 refused: a ratio from 3 sessions, or today up to 09:30 against whole days", () => {
  const today = bar("2026-12-18 09:30", 1850, 140);
  const three = figures("2026-12-18 09:30:20", { front: [...earlier([80, 110, 90]), today] });
  assert.equal(three.volume_ratio, null);
  assert.deepEqual(three.reasons.volume_ratio, { reason: "few_sessions", have: 3, need: 5 });
  assert.deepEqual(three.reasons.usual_series, { reason: "few_sessions", have: 3, need: 5 });
  assert.equal(three.volume_today, 140, "the volume itself needs no other session");
  assert.ok(three.usual_series.every((point) => point.value === null));
  const five = figures("2026-12-18 09:30:20", { front: [...earlier([100, 120, 80, 110, 90]), today] });
  assert.ok(five.volume_ratio > 1, "140 / 10,100, against whole days, is 0.01");
});

test("VN-R4: the last 20 sessions count, not an older one", () => {
  const front = SESSIONS.flatMap((date, n) => [bar(`${date} 09:30`, 1850, n === 0 ? 1e6 : 100)]);
  assert.equal(figures("2026-12-24 09:30:20", { front }).volume_ratio, 1);
});

test("VN-R4: the oldest day of a read that was cut does not count", () => {
  const whole = [...clocks("08:46", "11:30"), ...clocks("13:01", "14:30"), "14:45"];
  // 5,152 bars: 14:00 to the close on the first day, then 19 whole sessions and today, one contract a minute.
  const front = SESSIONS.slice(1).flatMap((date, n) => day(date, whole.filter((clock) => n > 0 || clock >= "14:00").map((clock) => [clock, 1850, 1])));
  assert.equal(front.length, 32 + 20 * 256);
  const got = figures("2026-12-24 14:46", { front });
  assert.equal(got.volume_today, 256);
  assert.equal(got.volume_ratio, 1, "with the cut day in the mean it is 256 / 244.8 = 1.05");
});

test("VN-R4: a day without a bar has no volume, and a usual level of nothing gives no ratio", () => {
  const got = figures("2026-12-18 09:02", { front: earlier([100, 120, 80, 110, 90]) });
  assert.equal(got.volume_today, null);
  assert.deepEqual(got.reasons.volume_today, { reason: "no_bars_today" });
  assert.deepEqual(got.reasons.volume_ratio, { reason: "no_bars_today" });
  assert.equal(got.last, 1850, "the last price is still that of 17 December");
  const early = figures("2026-12-18 08:45:20", { front: [...earlier([100, 120, 80, 110, 90]), bar("2026-12-18 08:45", 1850, 5)] });
  assert.equal(early.volume_today, 5);
  assert.deepEqual(early.reasons.volume_ratio, { reason: "no_usual" });
});

test("VN-R4: a larger bar that is not over is compared up to today's newest minute", () => {
  const front = [...EARLIER.flatMap((date) => day(date, [["09:10", 1850, 30], ["09:50", 1850, 70]])), bar("2026-12-18 09:20", 1850, 60)];
  const got = figures("2026-12-18 09:20:20", { front, interval: "1h" });
  assert.equal(valueAt(got.usual_series, "2026-12-18 10:00"), 30, "not 100, the whole hour");
  assert.equal(valueAt(got.usual_series, "2026-12-17 10:00"), 100);
});

// ---- VN-R5: the change ----

test("VN-R5 allowed: 1,852.4 - 1,846.1 is +6.30, +0.34%", () => {
  const front = [...day("2026-12-23", [["10:00", 1840], ["14:45", 1846.1]]), ...day("2026-12-24", [["08:46", 1850], ["10:42", 1852.4]])];
  const got = figures("2026-12-24 10:42:20", { front });
  assert.equal(got.change, 6.3);
  near(got.change_pct, 0.3413, 5e-5);
});

test("VN-R5 refused: a change on 18 December 2026 against the close of 17 December", () => {
  const front = [bar("2026-12-17 14:45", 1846.1), bar("2026-12-18 09:01", 1852.4)];
  const got = figures("2026-12-18 09:01:20", { front });
  assert.deepEqual([got.change, got.change_pct], [null, null]);
  assert.deepEqual(got.reasons.change, { reason: "new_contract" });
  const second = figures("2026-12-21 09:01:20", { front: [...front, bar("2026-12-21 09:01", 1853.0)] });
  assert.equal(second.change, 0.6, "the second session after the roll has one again");
  const alone = figures("2026-12-24 09:01:20", { front: [bar("2026-12-24 09:01", 1852.4)] });
  assert.equal(alone.change, null);
  assert.deepEqual(alone.reasons.change, { reason: "no_earlier_session" });
});

// ---- VN-R7: 08:45 to 09:00 ----

const yesterday = { front: [bar("2026-12-23 14:45", 1846.1, 10)], index: [bar("2026-12-23 14:45", 1840)] };

test("VN-R7 allowed: a VN30F1M bar of 08:50 is in the candles and in the volume; 08:55 without a bar is live", () => {
  const front = [...yesterday.front, bar("2026-12-24 08:50", 1850, 1200)];
  const got = figures("2026-12-24 08:50:20", { front, index: yesterday.index });
  assert.equal(got.volume_today, 1200);
  assert.deepEqual(got.candles.map((candle) => candle.end), [at("2026-12-23 14:45"), at("2026-12-24 08:50")]);
  assert.equal(got.state, "live");
  const none = figures("2026-12-24 08:55", yesterday);
  assert.equal(none.state, "live");
  assert.equal(none.bar_today, false);
  assert.equal(figures("2026-12-24 08:45", yesterday).state, "live");
});

test("VN-R7 refused: a basis at 08:50 from the index of the day before; closed at 08:50; stopped at 08:55", () => {
  const front = [...yesterday.front, bar("2026-12-24 08:50", 1850, 1200)];
  const got = figures("2026-12-24 08:50:20", { front, index: yesterday.index });
  assert.deepEqual([got.basis, got.premium, got.zscore], [null, null, null], "neither 10.00 nor the 6.10 of the day before");
  assert.deepEqual(got.reasons.basis, { reason: "opening" });
  assert.deepEqual(got.reasons.zscore, { reason: "opening" });
  assert.equal(valueAt(got.basis_series, "2026-12-24 08:50"), null);
  assert.deepEqual([got.used.basis, got.total.basis], [1, 1], "a bar before 09:00 cannot have a basis and is not counted");
  for (const clock of ["08:45:00", "08:50:00", "08:55:00", "08:59:59"]) {
    assert.equal(figures(`2026-12-24 ${clock}`, yesterday).state, "live", clock);
  }
  assert.equal(figures("2026-12-24 08:44:59", yesterday).state, "closed");
  assert.equal(figures("2026-12-24 09:03", yesterday).state, "live");
  assert.equal(figures("2026-12-24 09:03:01", yesterday).state, "stopped");
});

// ---- VN-R8: lunch and night ----

test("VN-R8 allowed: 11:30 and 13:01 are neighbours, 12:10 is closed and 13:02 is live", () => {
  const front = day("2026-12-24", [["11:29", 1850], ["11:30", 1851], ["13:01", 1852]]);
  assert.deepEqual(figures("2026-12-24 13:01:20", { front }).candles.map((candle) => candle.end), front.map((b) => b.end));
  const morning = { front: front.slice(0, 2) };
  assert.equal(figures("2026-12-24 12:10", morning).state, "closed");
  assert.equal(figures("2026-12-24 13:02", morning).state, "live");
});

test("VN-R8 refused: flat bars over lunch at any size; stopped at 13:02", () => {
  const front = day("2026-12-24", [["11:29", 1850], ["11:30", 1851], ["13:01", 1852]]);
  for (const [interval, count] of [["1m", 3], ["5m", 2], ["15m", 2], ["1h", 2]]) {
    assert.equal(figures("2026-12-24 13:01:20", { front, interval }).candles.length, count, interval);
  }
  const morning = { front: front.slice(0, 2) };
  assert.notEqual(figures("2026-12-24 13:02", morning).state, "stopped", "the last bar is 92 minutes old");
  assert.equal(figures("2026-12-24 13:03:01", morning).state, "stopped");
  assert.equal(figures("2026-12-24 11:30", morning).state, "closed");
});

test("VN-R8: the z-score window runs on over lunch and over a night", () => {
  const values = [...Array(19).fill(5), 6];
  const lunch = [...clocks("11:21", "11:30"), ...clocks("13:01", "13:10")].map((clock) => `2026-12-24 ${clock}`);
  near(figures("2026-12-24 13:10:20", { ...pair(lunch, values), window: 20 }).zscore, 4.2485, 5e-5);
  const night = [...clocks("14:21", "14:30").map((clock) => `2026-12-23 ${clock}`), ...clocks("09:01", "09:10").map((clock) => `2026-12-24 ${clock}`)];
  near(figures("2026-12-24 09:10:20", { ...pair(night, values), window: 20 }).zscore, 4.2485, 5e-5);
});

// ---- VN-R9: the closing auction ----

test("VN-R9 allowed: auction at 14:40 with the last bar of 14:30, and the auction's bar counts", () => {
  const front = day("2026-12-24", [["14:29", 1850, 10], ["14:30", 1851, 20]]);
  assert.equal(figures("2026-12-24 14:40", { front }).state, "auction");
  for (const clock of ["14:45", "14:46"]) {
    const got = figures("2026-12-24 14:46:20", { front: [...front, bar(`2026-12-24 ${clock}`, 1855, 5000)] });
    assert.equal(got.last, 1855, clock);
    assert.equal(got.last_time, at(`2026-12-24 ${clock}`));
    assert.equal(got.volume_today, 5030);
    assert.equal(got.candles.length, 3);
    assert.equal(got.state, "closed");
  }
});

test("VN-R9 refused: stopped at 14:40; the bar of 14:46 left out of a larger bar", () => {
  const front = day("2026-12-24", [["14:29", 1850, 10], ["14:30", 1851, 20], ["14:46", 1855, 5000]]);
  for (const clock of ["14:30:00", "14:33:01", "14:40:00", "14:44:59"]) {
    assert.equal(figures(`2026-12-24 ${clock}`, { front: front.slice(0, 2) }).state, "auction", clock);
  }
  assert.equal(figures("2026-12-24 14:45", { front }).state, "closed");
  const hour = figures("2026-12-24 14:46:20", { front, interval: "1h" });
  assert.deepEqual(hour.candles.map((candle) => [candle.end, candle.close, candle.volume]), [[at("2026-12-24 15:00"), 1855, 5030]]);
});

// ---- live and stopped ----

test("live and stopped: the last bar of 10:42 is live at 10:45:00 and stopped at 10:45:01; a weekend is closed", () => {
  const front = [bar("2026-12-24 10:42", 1852.4)];
  assert.equal(figures("2026-12-24 10:45:00", { front }).state, "live");
  assert.equal(figures("2026-12-24 10:45:01", { front }).state, "stopped");
  assert.equal(figures("2026-12-24 10:45:01", { front }).bar_today, true);
  assert.equal(figures("2026-12-26 10:42", { front }).state, "closed", "Saturday");
  assert.equal(figures("2026-12-27 14:40", { front }).state, "closed", "Sunday, also at the time of the auction");
  assert.equal(figures("2026-12-28 10:42", { front }).state, "stopped", "Monday");
  assert.equal(figures("2026-12-24 09:02", { front: [] }).state, "live");
  assert.equal(figures("2026-12-24 09:30", { front: null }).state, "stopped");
});

// ---- VN-R10: the roll ----

const THIRD_THURSDAYS = [
  "2026-01-15", "2026-02-19", "2026-03-19", "2026-04-16", "2026-05-21", "2026-06-18", "2026-07-16", "2026-08-20", "2026-09-17", "2026-10-15", "2026-11-19", "2026-12-17",
  "2027-01-21", "2027-02-18", "2027-03-18", "2027-04-15", "2027-05-20", "2027-06-17", "2027-07-15", "2027-08-19", "2027-09-16", "2027-10-21", "2027-11-18", "2027-12-16",
];

test("VN-R10: the third Thursday of all 24 months of 2026 and 2027", () => {
  const months = [2026, 2027].flatMap((year) => Array.from({ length: 12 }, (_, n) => F.thirdThursday(year, n + 1)));
  assert.deepEqual(months, THIRD_THURSDAYS);
  const weekdays = [];
  for (let ms = Date.UTC(2026, 0, 1); ms <= Date.UTC(2027, 11, 31); ms += 86400000) {
    if (![0, 6].includes(new Date(ms).getUTCDay())) weekdays.push(new Date(ms).toISOString().slice(0, 10));
  }
  assert.deepEqual(F.rollsOf(weekdays).map((roll) => roll.last_day), THIRD_THURSDAYS);
});

const rollsWith = (dates, now) => figures(now, { front: dates.map((date) => bar(`${date} 10:00`, 1850)) }).rolls;

test("VN-R10 allowed: 17/18 December 2026, and 20/22 January 2027 when the 21st has no bar", () => {
  assert.deepEqual(rollsWith(["2026-12-16", "2026-12-17", "2026-12-18"], "2026-12-18 10:00:20"), [{ last_day: "2026-12-17", first_day: "2026-12-18" }]);
  assert.deepEqual(rollsWith(["2027-01-19", "2027-01-20", "2027-01-22"], "2027-01-22 10:00:20"), [{ last_day: "2027-01-20", first_day: "2027-01-22" }]);
});

test("VN-R10 refused: a roll on 24 December 2026, or one in the evening of 17 December", () => {
  assert.deepEqual(rollsWith(["2026-12-22", "2026-12-23", "2026-12-24", "2026-12-25"], "2026-12-25 10:00:20"), []);
  assert.deepEqual(rollsWith(["2026-12-16", "2026-12-17"], "2026-12-17 20:00"), []);
  assert.deepEqual(rollsWith([], "2026-12-17 20:00"), []);
  // Nothing between 10 November and 21 December: two Thursdays went by, and the bars show one change.
  assert.deepEqual(rollsWith(["2026-11-10", "2026-12-21"], "2026-12-21 10:00:20"), [{ last_day: "2026-11-10", first_day: "2026-12-21" }]);
});

// ---- VN-R11: joined at 1 minute, drawn larger ----

test("VN-R11 allowed: the 5-minute bar of 10:05 shows the basis of 10:04, its last joined minute", () => {
  const front = day("2026-12-24", [["10:03", 1849], ["10:04", 1850], ["10:05", 1860]]);
  const index = day("2026-12-24", [["10:03", 1845], ["10:04", 1845]]);
  const got = figures("2026-12-24 10:05:20", { front, index, interval: "5m" });
  assert.equal(valueAt(got.basis_series, "2026-12-24 10:05"), 5);
  assert.deepEqual([got.basis, got.basis_time], [5, at("2026-12-24 10:04")]);
  assert.deepEqual([got.used.basis, got.total.basis], [2, 3], "minutes, not 5-minute bars");
});

test("VN-R11 refused: 1,860 of 10:05 minus 1,845 of 10:04, which larger bars joined first would give", () => {
  const front = day("2026-12-24", [["10:04", 1850], ["10:05", 1860]]);
  const index = day("2026-12-24", [["10:04", 1845]]);
  for (const interval of F.INTERVALS) {
    const series = figures("2026-12-24 10:05:20", { front, index, interval }).basis_series.map((point) => point.value);
    assert.ok(!series.includes(15), interval);
  }
});

test("VN-R11: the z-score is one of 1-minute values at every size, and the size changes no figure of now", () => {
  const times = [...clocks("09:01", "11:30"), ...clocks("13:01", "13:10")].map((clock) => `2026-12-24 ${clock}`);
  const bars = pair(times, times.map((_, n) => 5 + ((n * 7) % 11) / 10));
  const one = figures("2026-12-24 13:10:20", { ...bars, window: 120 });
  assert.notEqual(one.zscore, null);
  for (const interval of ["5m", "15m", "1h"]) {
    const got = figures("2026-12-24 13:10:20", { ...bars, window: 120, interval });
    for (const name of ["last", "basis", "premium", "zscore", "volume_today"]) assert.equal(got[name], one[name], `${name} at ${interval}`);
    assert.equal(got.zscore_series[got.zscore_series.length - 1].value, one.zscore);
    for (const name of ["basis_series", "zscore_series", "calendar_series", "volume_series", "usual_series"]) {
      assert.deepEqual(got[name].map((point) => point.end), got.candles.map((candle) => candle.end), `${name} at ${interval}`);
    }
  }
});

test("VN-R11: a larger bar whose last minute has no z-score shows none, not that of an earlier minute", () => {
  const times = clocks("09:45", "10:05").map((clock) => `2026-12-24 ${clock}`);
  const got = figures("2026-12-24 10:05:20", { ...pair(times, [7, ...Array(20).fill(5)]), window: 20, interval: "5m" });
  const last = got.zscore_series[got.zscore_series.length - 1];
  assert.deepEqual([last.value, last.reason], [null, "flat"]);
});

test("the charts draw 2, 6 and 12 sessions and, at 1 hour, all", () => {
  const front = SESSIONS.flatMap((date) => day(date, [["09:30", 1850], ["10:30", 1851]]));
  const count = (interval) => figures("2026-12-24 10:30:20", { front, interval }).candles.length;
  assert.deepEqual(F.INTERVALS.map(count), [4, 12, 24, 44]);
});

// ---- VN-R12: rounded before the z-score ----

const NOISY = {
  front: [1852.4, 1853.4, 1851.9, 1850.1, 1850.6],
  index: [1845.2, 1846.2, 1844.7, 1842.9, 1843.4],
};

test("VN-R12 allowed: 1,852.4 - 1,845.2 and 1,850.1 - 1,842.9 are both 7.2", () => {
  const at2 = (n) => F.basisJoin([bar("2026-12-24 10:00", NOISY.front[n])], [bar("2026-12-24 10:00", NOISY.index[n])]).points[0].value;
  assert.deepEqual([at2(0), at2(3)], [7.2, 7.2]);
});

test("VN-R12 refused: -1.10 out of the noise of five equal basis values", () => {
  near(plain(NOISY.front.map((close, n) => close - NOISY.index[n]), 4), -1.1);
  const minutes = clocks("10:01", "10:05").map((clock) => `2026-12-24 ${clock}`);
  const joined = F.basisJoin(minutes.map((time, n) => bar(time, NOISY.front[n])), minutes.map((time, n) => bar(time, NOISY.index[n])));
  assert.deepEqual(F.zscoreOf(joined.points.map((point) => point.value), 5), { value: null, reason: "flat", have: 5, need: 5 });
  const times = clocks("10:01", "10:20").map((clock) => `2026-12-24 ${clock}`);
  const got = figures("2026-12-24 10:20:20", {
    front: times.map((time, n) => bar(time, NOISY.front[n % 5])),
    index: times.map((time, n) => bar(time, NOISY.index[n % 5])),
    window: 20,
  });
  assert.equal(got.zscore, null);
  assert.equal(got.reasons.zscore.reason, "flat");
});

// ---- VN-R13: futures in points first ----

test("VN-R13 allowed: 185,240,000 VND for one contract is 1,852.40 points, and the index stays 1,845.20", () => {
  const got = figures("2026-12-24 09:01:20", {
    front: [bar("2026-12-24 09:01", 185240000)],
    next: [bar("2026-12-24 09:01", 184970000)],
    index: [bar("2026-12-24 09:01", 1845.2)],
  });
  assert.equal(got.last, 1852.4);
  assert.equal(got.candles[0].high, 1852.4);
  assert.equal(got.calendar_spread, -2.7);
  assert.equal(F.pointsScale("index", [bar("2026-12-24 09:01", 185240000)]), 1);
});

test("VN-R13 refused: a basis of 185,238,154.80", () => {
  const bars = { front: [bar("2026-12-24 09:01", 185240000)], index: [bar("2026-12-24 09:01", 1845.2)] };
  assert.equal(figures("2026-12-24 09:01:20", bars).basis, 7.2);
  const points = F.scaled(bars.front, F.pointsScale("future", bars.front));
  assert.equal(figures("2026-12-24 09:01:20", { ...bars, front: points }).basis, 7.2, "bars that are in points already stay as they are");
});

// ---- the entry and the copied helpers ----

test("the window is 60 and the size 1m when not given; another window or 1D is refused", () => {
  const front = [bar("2026-12-24 09:01", 1852.4)];
  assert.equal(figures("2026-12-24 09:01:20", { front }).zscore_window, 60);
  for (const window of [0, 5, 30, "60", null]) assert.throws(() => figures("2026-12-24 09:01:20", { front, window }), RangeError);
  for (const interval of ["1D", "1d", "", null]) assert.throws(() => figures("2026-12-24 09:01:20", { front, interval }), RangeError);
  assert.equal(F.resample(front, "1D"), null);
});

test("no value is never a zero, the bars given are not changed, and there is no bid, ask or imbalance", () => {
  const front = Object.freeze(day("2026-12-24", [["09:01", 1852.4], ["09:02", 1853]]).map(Object.freeze));
  const got = figures("2026-12-24 09:02:20", { front, interval: "5m" });
  for (const name of ["change", "change_pct", "basis", "premium", "zscore", "calendar_spread", "volume_ratio"]) {
    assert.equal(got[name], null, name);
    assert.equal(typeof got.reasons[name].reason, "string", name);
  }
  assert.ok(!Object.keys(got).some((name) => /bid|ask|imbalance|depth/.test(name)));
  const empty = figures("2026-12-24 09:02:20", { front: [], next: [], index: [] });
  assert.deepEqual(empty.reasons.last, { reason: "no_bars", symbol: "VN30F1M" });
  assert.deepEqual([empty.last, empty.volume_today, empty.candles.length], [null, null, 0]);
});

test("barsOf, barOfEvent and upsert: the bars of one symbol, oldest first, one for each end", () => {
  const history = { datetime: ["2026-12-24T02:02:00Z", "2026-12-24T02:01:00Z", "2026-12-24T02:01:00Z", "2026-12-24T02:03:00Z"], symbol: ["A", "A", "B", "A"], open: [2, 1, 9, 3], high: [2, 1, 9, 3], low: [2, 1, 9, 3], close: [2, 1, 9, NaN], volume: [5, null, 9, 1] };
  const bars = F.barsOf(history, "A");
  assert.deepEqual(bars.map((b) => [b.end, b.close, b.volume]), [[at("2026-12-24 09:01"), 1, 0], [at("2026-12-24 09:02"), 2, 5]]);
  assert.deepEqual(F.barsOf(null, "A"), []);
  const event = F.barOfEvent({ symbol: "A", interval: "1m", end: "2026-12-24T02:02:00Z", open: 4, high: 4, low: 4, close: 4, volume: 7 });
  assert.deepEqual(event, bar("2026-12-24 09:02", 4, 7));
  assert.equal(F.barOfEvent({ symbol: "A", end: "soon" }), null);
  assert.deepEqual(F.upsert(bars, event, 10).map((b) => b.close), [1, 4]);
  assert.deepEqual(F.upsert(bars, bar("2026-12-24 09:00", 8), 10).map((b) => b.close), [8, 1, 2]);
  assert.deepEqual(F.upsert(bars, bar("2026-12-24 09:03", 3), 2).map((b) => b.close), [2, 3]);
});

test("sourcesOf: 1-minute datasets of dnse, never of another source; missingOf names the rest", () => {
  const sources = F.sourcesOf([
    { id: "daily", source: "dnse", market: "index", interval: "1d", symbols: ["VN30"] },
    { id: "elsewhere", source: "yahoo", market: "index", interval: "1m", symbols: ["VN30"] },
    { id: "first", source: "DNSE", market: "futures", interval: "1m", symbols: ["VN30F1M", "FPT"] },
    { id: "second", source: "dnse", market: "futures", interval: "1m", symbols: ["VN30F1M", "VN30F2M"] },
  ]);
  assert.deepEqual(sources, { VN30F1M: { dataset: "first" }, VN30F2M: { dataset: "second" } });

test("sourcesOf: a recipe of two markets is `composite` for vth, and counts after dnse", () => {
  const recipe = { id: "vn30-basis-1m", source: "composite", market: "multi", interval: "1m", symbols: ["VN30", "VN30F1M", "VN30F2M"] };
  const of = (dataset) => ({ dataset });
  assert.deepEqual(F.sourcesOf([recipe]), { VN30: of("vn30-basis-1m"), VN30F1M: of("vn30-basis-1m"), VN30F2M: of("vn30-basis-1m") });
  const index = { id: "index", source: "dnse", market: "index", interval: "1m", symbols: ["VN30"] };
  assert.deepEqual(F.sourcesOf([recipe, index]).VN30, of("index"));
  assert.deepEqual(F.sourcesOf([{ ...recipe, interval: "1d" }, { ...recipe, source: "merge of a, b" }, { ...recipe, source: "" }]), {});
});
  assert.deepEqual(F.missingOf(sources), ["VN30"]);
  assert.deepEqual(F.missingOf(F.sourcesOf(null)), F.NEEDED);
});
