"use strict";
// The pure half of main.js, with node's own test runner: run `node --test` in the entry folder.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const { statsOf, formatNumber, formatChange } = require(path.join(__dirname, "..", "src", "main.js"));

const HISTORY = {
  symbol: ["B", "A", "A", "A", "B"],
  close: [50, 10, 12, 11, 40],
  low: [49, 9, 11, 10, 39],
  high: [51, 11, 13, 12, 41],
  volume: [5, 100, 200, 300, 15],
};

test("statsOf gives one row per symbol, sorted, over the period", () => {
  const [a, b] = statsOf(HISTORY);
  assert.equal(a.symbol, "A");
  assert.equal(a.last, 11);
  assert.equal(a.change, 0.1);
  assert.equal(a.low, 9);
  assert.equal(a.high, 13);
  assert.equal(a.place, 0.5);
  assert.equal(a.volume, 200);
  assert.equal(a.bars, 3);
  assert.equal(b.symbol, "B");
  assert.equal(b.change, -0.2);
});

test("statsOf skips bars with no close and copes with missing columns", () => {
  assert.deepEqual(statsOf({}), []);
  const [only] = statsOf({ symbol: ["A", "A"], close: [Number.NaN, 5] });
  assert.equal(only.bars, 1);
  assert.equal(only.low, 5);
  assert.equal(only.place, null);
  assert.equal(only.volume, null);
});

test("formatChange keeps a sign and an arrow", () => {
  assert.equal(formatChange(0.1234), "▲ +12.34%");
  assert.equal(formatChange(-0.05), "▼ -5.00%");
  assert.equal(formatChange(0), "0.00%");
  assert.equal(formatChange(null), "–");
});

test("formatNumber groups digits and marks a missing value", () => {
  assert.equal(formatNumber(1234567.891), "1,234,567.89");
  assert.equal(formatNumber(1234.5, 0), "1,235");
  assert.equal(formatNumber(Number.NaN), "–");
});
