"use strict";
// The pure half of main.js, with node's own test runner: run `node --test` in the entry folder.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const { closesOf, pointsOf } = require(path.join(__dirname, "..", "1.0.0", "main.js"));

test("closesOf keeps the closes of one symbol, oldest first", () => {
  const history = { symbol: ["A", "B", "A", "A"], close: [1, 9, 2, Number.NaN] };
  assert.deepEqual(closesOf(history, "A", 10), [1, 2]);
  assert.deepEqual(closesOf(history, "A", 1), [2]);
  assert.deepEqual(closesOf({}, "A", 10), []);
});

test("pointsOf spans the box", () => {
  assert.equal(pointsOf([1, 2], 10, 10), "0.0,10.0 10.0,0.0");
  assert.equal(pointsOf([], 10, 10), "");
});
