"use strict";
// The pure half of the drawing (src/chart.js): the places of the bars, the marks, the scales, the paths and the keys.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const C = require(path.join(__dirname, "..", "src", "chart.js"));
const F = require(path.join(__dirname, "..", "src", "figures.js"));
const { at, bar, clocks, day } = require("./bars.js");

const SESSION = [...clocks("08:46", "11:30"), ...clocks("13:01", "14:30"), "14:45"];
const bars = (dates, minutes = SESSION) => dates.flatMap((date) => day(date, minutes.map((clock) => [clock, 1850])));
const slots = (dates, interval, minutes) => {
  const all = bars(dates, minutes);
  return C.slotsOf(F.resample(all, interval), interval, F.rollsOf(dates), all[all.length - 1].end);
};
const whole = (values) => ({ start: 0, count: values.length });

test("numbers have a sign of their own, a real minus, and none at zero", () => {
  assert.deepEqual([7.2, -2.7, 0, -0.001, 0.006].map((value) => C.signedText(value)), ["+7.20", "−2.70", "0.00", "0.00", "+0.01"]);
  assert.deepEqual([C.pointsText(1852.4), C.contractsText(142300), C.signedText(-4, 0)], ["1,852.4", "142,300", "−4"]);
});

test("times are Vietnam time", () => {
  const time = Date.parse("2026-12-23T18:05:00Z");
  assert.deepEqual([C.dateOf(time), C.clockText(time), C.dayText(time), C.weekdayText(time), C.minutesOf(time)], ["2026-12-24", "01:05", "24 Dec", "Thu 24 Dec", 65]);
});

test("a thin line before the first bar after lunch and before a session, at every size", () => {
  for (const interval of F.INTERVALS) {
    const marks = C.marksOf(slots(["2026-12-22", "2026-12-23"], interval));
    assert.deepEqual(marks.map((mark) => [mark.weight, mark.label]), [["faint", "Lunch"], ["quiet", "Wed 23 Dec"], ["faint", "Lunch"]], interval);
  }
});

test("the roll of 17/18 December 2026 is marked before the first bar of the 18th; the volume has a session line there", () => {
  const drawn = slots(["2026-12-17", "2026-12-18"], "1m");
  assert.deepEqual(C.marksOf(drawn)[1], { at: SESSION.length, weight: "strong", label: "Roll 18 Dec" });
  assert.deepEqual(C.marksOf(drawn, false)[1], { at: SESSION.length, weight: "quiet", label: "Fri 18 Dec" });
  assert.ok(slots(["2026-12-22", "2026-12-23"], "1m").every((slot) => slot.roll === null));
});

test("a long bar is written with the end of its session part, and an unfinished one with its last minute", () => {
  const hours = slots(["2026-12-23"], "1h").map((slot) => C.clockText(slot.t));
  assert.deepEqual(hours, ["09:00", "10:00", "11:00", "11:30", "14:00", "14:45"]);
  const open = slots(["2026-12-23"], "5m", clocks("10:31", "10:42"));
  assert.deepEqual(open.map((slot) => [C.clockText(slot.t), slot.partial]), [["10:35", false], ["10:40", false], ["10:42", true]]);
});

test("a line breaks at a bar without a value and at the roll, and a value alone is a dot", () => {
  const pane = { lo: 0, hi: 10 };
  const path = (values, breaks = []) => C.linePath(values, breaks, pane, whole(values));
  assert.equal(path([0, 10]), "M25.000 100.000L75.000 0.000");
  assert.equal(path([5, null, 5, 5]).match(/M/g).length, 2);
  assert.equal(path([5, null]), "M25.000 50.000L25.000 50.000");
  assert.equal(path([1, 2, 3, 4], [2]).match(/M/g).length, 2);
  assert.equal(path([null, null]), "");
});

test("the z-score is drawn from −4 to +4, and a value past it stands at the edge with its number", () => {
  const values = [0, 5.2, 4.5, null, -6];
  const at4 = (value) => C.linePath([value], [], C.Z_AXIS, { start: 0, count: 1 });
  assert.equal(at4(5.2), at4(4));
  assert.equal(at4(-9), at4(-4));
  assert.notEqual(at4(3.9), at4(4));
  const edges = C.edgesOf(values, C.Z_AXIS.hold, whole(values), (value) => C.signedText(value));
  assert.deepEqual(edges, [{ at: 1, side: "top", label: "+5.20" }, { at: 4, side: "bottom", label: "−6.00" }]);
  assert.deepEqual(C.edgesOf([4, -4], C.Z_AXIS.hold, { start: 0, count: 2 }, String), []);
});

test("zero is on the axis of a signed figure; the candles fill theirs", () => {
  const signed = C.signedAxis([5, 7, null], { start: 0, count: 3 });
  assert.ok(signed.lo < 0 && signed.hi > 7);
  assert.deepEqual(signed.ticks.map((tick) => tick.label), ["0", "+2", "+4", "+6"]);
  const price = C.priceAxis([bar("2026-12-24 10:00", 1850), bar("2026-12-24 10:01", 1860)], { start: 0, count: 2 });
  assert.ok(price.lo > 1840 && price.hi < 1870);
  const level = C.priceAxis([bar("2026-12-24 10:00", 1850)], { start: 0, count: 1 });
  assert.ok(level.lo < 1850 && level.hi > 1850);
});

test("one large auction bar does not press the volume flat, and its number stands at the edge", () => {
  const many = Array.from({ length: 200 }, (_, n) => (n === 199 ? 9000 : 1000));
  const axis = C.volumeAxis(many, whole(many));
  assert.ok(axis.hold.hi < 1200);
  assert.deepEqual(C.edgesOf(many, axis.hold, whole(many), C.contractsText), [{ at: 199, side: "top", label: "9,000" }]);
  assert.equal(C.volumeAxis([1000, 9000], { start: 0, count: 2 }).hold, undefined);
  assert.ok(C.volumeAxis([0, 0], { start: 0, count: 2 }).hi > 0);
});

test("a candle that closed at its open is hollow", () => {
  const candle = { ...bar("2026-12-24 10:00", 1850), high: 1851, low: 1849 };
  const pane = { lo: 1840, hi: 1860 };
  const view = { start: 0, count: 1 };
  assert.ok(C.candlePaths([candle], true, pane, view).bodies);
  assert.equal(C.candlePaths([candle], false, pane, view).bodies, "");
  assert.ok(C.candlePaths([{ ...candle, open: 1850.1 }], false, pane, view).bodies);
});

test("the labels under a chart: the date of a session, the last time and hours, none over another", () => {
  const drawn = slots(["2026-12-22", "2026-12-23"], "1m");
  const view = whole(drawn);
  const ticks = C.timeTicks(drawn, view);
  assert.deepEqual([ticks[0].label, ticks[ticks.length - 1].label], ["22 Dec", "14:45"]);
  assert.ok(ticks.some((tick) => tick.label === "23 Dec"));
  for (const [n, tick] of ticks.slice(1).entries()) assert.ok(((tick.at - ticks[n].at) / view.count) * 800 >= 58);
  const week = slots(["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"], "15m");
  assert.ok(C.timeTicks(week, whole(week)).slice(0, -1).every((tick) => tick.label.endsWith("Dec")));
});

test("the keys: a bar, a tenth, the ends, and Escape puts the reading away", () => {
  const cases = [["ArrowLeft", null, 99], ["ArrowLeft", 5, 4], ["ArrowLeft", 0, 0], ["ArrowRight", 99, 99], ["PageDown", 50, 40], ["PageUp", 50, 60], ["Home", 50, 0], ["End", null, 99], ["Escape", 50, null], ["Escape", null, undefined], ["a", 50, undefined]];
  for (const [key, index, next] of cases) assert.equal(C.stepBar(key, index, 100), next, `${key} at ${index}`);
  assert.equal(C.stepBar("End", null, 0), undefined);
});

test("a read longer than 520 bars is drawn a part at a time, and the part follows the keys", () => {
  const seen = [];
  const cross = C.crosshair({ moved: () => seen.push("moved"), turned: () => seen.push("turned") });
  const key = (name) => cross.listeners.keydown({ key: name, preventDefault: () => {}, stopPropagation: () => {} });
  cross.size(900);
  assert.deepEqual(cross.view, { start: 380, count: 520, total: 900 });
  key("End");
  key("Home");
  assert.deepEqual([cross.index, cross.view.start, seen], [0, 0, ["moved", "turned"]]);
  cross.later();
  assert.equal(cross.view.start, 260);
  cross.newest();
  cross.size(901);
  assert.equal(cross.view.start, 381, "the newest bars stay in view when one more arrives");
  cross.earlier();
  assert.equal(cross.view.start, 121);
});
