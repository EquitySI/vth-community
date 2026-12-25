"use strict";
// The pure half of main.js, with node's own test runner: run `node --test` in the entry folder.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const { closesOf, drawdownOf, pointsOf, percent } = require(path.join(__dirname, "..", "src", "main.js"));

test("closesOf keeps the positive closes of one symbol, oldest first", () => {
  const history = { symbol: ["A", "B", "A", "A", "A"], close: [1, 9, 2, Number.NaN, 0] };
  assert.deepEqual(closesOf(history, "A"), [1, 2]);
  assert.deepEqual(closesOf({}, "A"), []);
});

test("drawdownOf measures each close against the running peak", () => {
  const result = drawdownOf([100, 120, 90, 110, 130, 117]);
  assert.deepEqual(
    result.series.map((d) => Number(d.toFixed(4))),
    [0, 0, -0.25, -0.0833, 0, -0.1],
  );
  assert.equal(result.deepest, -0.25);
  assert.equal(Number(result.now.toFixed(4)), -0.1);
  assert.equal(result.sincePeak, 1);
});

test("drawdownOf of a rising series is zero, of nothing is empty", () => {
  const rising = drawdownOf([1, 2, 3]);
  assert.equal(rising.deepest, 0);
  assert.equal(rising.sincePeak, 0);
  assert.deepEqual(drawdownOf([]), { series: [], now: null, deepest: null, sincePeak: null });
});

test("pointsOf spans the box, within a fixed range when given", () => {
  assert.equal(pointsOf([1, 2], 10, 10), "0.0,10.0 10.0,0.0");
  assert.equal(pointsOf([0, -0.5], 10, 10, -1, 0), "0.0,0.0 10.0,5.0");
  assert.equal(pointsOf([], 10, 10), "");
});

test("percent has one decimal", () => {
  assert.equal(percent(-0.25), "-25.0%");
  assert.equal(percent(null), "–");
});
