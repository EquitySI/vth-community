"use strict";
// The pure half of main.js, with node's own test runner: run `node --test` in the entry folder.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const { GROUPS, afterEvent, viewOf } = require(path.join(__dirname, "..", "1.0.0", "main.js"));

const SAMPLE = { cpu: { percent: 12.5 }, memory: { percent: 40 } };
const USAGE = {
  rows: [{ key: "2026-01-02", turns: 3, input_tokens: 1200, output_tokens: 300, cost_usd: 0.02, cost_known: true }],
  revision: "r1",
};

/** Every node of a view, depth first. */
function nodes(tree) {
  return [tree, ...(tree.children ?? []).flatMap(nodes)];
}

test("viewOf shows loading figures until the data comes", () => {
  const view = viewOf({ sample: null, usage: null, group: "day", error: null });
  const metrics = nodes(view).filter((node) => node.t === "Metric");
  assert.equal(metrics.length, 2);
  assert.ok(metrics.every((node) => node.props.status === "loading" && node.props.value === null));
});

test("viewOf draws the sample and the usage rows, a cost it does not know as null", () => {
  const usage = { rows: [USAGE.rows[0], { ...USAGE.rows[0], key: "2026-01-03", cost_known: false }] };
  const view = viewOf({ sample: SAMPLE, usage, group: "day", error: null });
  const table = nodes(view).find((node) => node.t === "Table");
  assert.equal(table.props.status, undefined);
  assert.deepEqual(table.props.rows[0], { key: "2026-01-02", turns: 3, tokens: 1500, cost: 0.02 });
  assert.equal(table.props.rows[1].cost, null);
  assert.equal(nodes(view).find((node) => node.t === "Metric").props.value, 12.5);
});

test("viewOf holds only data: no key of any node names a URL, a style or a class", () => {
  const text = JSON.stringify(viewOf({ sample: SAMPLE, usage: USAGE, group: "day", error: "x" }));
  assert.doesNotMatch(text, /"(?:[a-zA-Z]*(?:src|href|url|style|class)[a-zA-Z]*)":/i);
});

test("afterEvent changes the group, refreshes, and ignores what it does not know", () => {
  const state = { sample: SAMPLE, usage: USAGE, group: "day", error: null };
  assert.deepEqual(afterEvent(state, "group", "model"), { ...state, group: "model", usage: null });
  assert.deepEqual(afterEvent(state, "refresh", true), { ...state, sample: null, usage: null });
  assert.equal(afterEvent(state, "group", "nope"), null);
  assert.equal(afterEvent(state, "other", true), null);
  assert.equal(GROUPS.length, 3);
});
