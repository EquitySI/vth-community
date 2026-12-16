"use strict";
// The pure half of main.js, with node's own test runner: run `node --test` in the entry folder.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const { GROUPS, HISTORY, METRICS, afterEvent, initialState, viewOf, withSample } = require(
  path.join(__dirname, "..", "1.0.0", "main.js"),
);

const SAMPLE = {
  at: "2026-12-16T09:30:00Z",
  cpu: { percent: 12.5, cores: [10, 15] },
  memory: { used: 4e9, total: 16e9, percent: 25 },
  disk: [
    { mount: "/", fs: "ext4", used: 1e11, total: 5e11 },
    { mount: "/data", fs: "xfs", used: 0, total: 0 },
  ],
  network: { rx_bytes_per_s: 1200, tx_bytes_per_s: 800 },
};
const USAGE = {
  rows: [
    { key: "opus", turns: 3, input_tokens: 1200, output_tokens: 300, cache_tokens: 50, cost_usd: 0.02, cost_known: true },
    { key: "local", turns: 1, input_tokens: 10, output_tokens: 5, cache_tokens: 0, cost_usd: 0, cost_known: false },
  ],
  revision: "r1",
};

/** Every node of a view, depth first. */
function nodes(tree) {
  return [tree, ...(tree.children ?? []).flatMap(nodes)];
}

function find(tree, t) {
  return nodes(tree).filter((node) => node.t === t);
}

test("the first view is loading everywhere and has the two tabs", () => {
  const view = viewOf(initialState());
  const tabs = find(view, "Tabs")[0];
  assert.deepEqual(tabs.props.tabs.map((tab) => tab.key), ["system", "usage"]);
  assert.equal(tabs.children.length, 2);
  for (const t of ["Gauge", "Metric", "LineChart", "Table", "BarChart"]) {
    assert.ok(find(view, t).every((node) => node.props.status === "loading"), t);
  }
});

test("a sample fills the gauges, the network figures and the disks", () => {
  const view = viewOf(withSample(initialState(), SAMPLE));
  const [cpu, memory] = find(view, "Gauge");
  assert.equal(cpu.props.value, 12.5);
  assert.equal(memory.props.value, 25);
  assert.equal(cpu.props.status, undefined);
  assert.deepEqual(find(view, "Metric").map((node) => node.props.value), [1200, 800]);
  const disks = find(view, "Table")[0].props.rows;
  assert.deepEqual(disks[0], { mount: "/", fs: "ext4", used: 1e11, total: 5e11, share: 20 });
  assert.equal(disks[1].share, null, "a disk of unknown size has no share");
});

test("the history keeps the last HISTORY samples, a missing figure as a gap", () => {
  let state = initialState();
  for (let i = 0; i < HISTORY + 5; i += 1) state = withSample(state, { ...SAMPLE, cpu: { percent: i } });
  state = withSample(state, { memory: { percent: Number.NaN } });
  assert.equal(state.cpu.length, HISTORY);
  assert.equal(state.cpu.at(-1), null);
  assert.equal(state.memory.at(-1), null);
  assert.equal(state.cpu[0], 6);
  const chart = find(viewOf(state), "LineChart")[0];
  assert.equal(chart.props.series[0].values.length, HISTORY);
  assert.equal(chart.props.times, undefined, "a sample with no time drops the times of the chart");
});

test("the chart has the sample times when every kept sample has a UTC time", () => {
  let state = initialState();
  state = withSample(state, SAMPLE);
  state = withSample(state, { ...SAMPLE, at: "2026-12-16T09:30:02.123456Z" });
  const chart = find(viewOf(state), "LineChart")[0];
  assert.deepEqual(chart.props.times, ["2026-12-16T09:30:00Z", "2026-12-16T09:30:02.123456Z"]);
  assert.equal(chart.props.times.length, chart.props.series[1].values.length);
  state = withSample(state, { ...SAMPLE, at: "2026-12-16 09:30:04+00:00" });
  assert.equal(find(viewOf(state), "LineChart")[0].props.times, undefined);
});

test("usage draws a stacked bar per row and a table with unknown cost as null", () => {
  const view = viewOf({ ...initialState(), usage: USAGE });
  const bars = find(view, "BarChart")[0];
  assert.deepEqual(bars.props.categories, ["opus", "local"]);
  assert.deepEqual(bars.props.series.map((s) => s.values), [[1200, 10], [300, 5], [50, 0]]);
  const table = find(view, "Table")[1];
  assert.deepEqual(table.props.rows[0], { key: "opus", turns: 3, tokens: 1500, cost: 0.02 });
  assert.equal(table.props.rows[1].cost, null);
});

test("the controls have unique keys and the select shows the group", () => {
  const view = viewOf(initialState());
  const controls = nodes(view).filter((node) => ["Button", "Select", "Toggle"].includes(node.t));
  assert.deepEqual(controls.map((node) => node.key).sort(), ["group", "live"]);
  const select = controls.find((node) => node.t === "Select");
  assert.equal(select.props.value, GROUPS[0].value);
  assert.deepEqual(select.props.options, GROUPS);
});

test("an error shows as an alert, and the badge says live or paused", () => {
  const view = viewOf({ ...initialState(), error: "no" });
  assert.equal(find(view, "Alert")[0].props.text, "no");
  assert.equal(find(view, "Badge")[0].props.text, "Live");
  assert.equal(find(viewOf({ ...initialState(), live: false }), "Badge")[0].props.text, "Paused");
});

test("afterEvent: group changes and drops the old usage, live toggles, the rest is ignored", () => {
  const state = { ...initialState(), usage: USAGE };
  assert.deepEqual(afterEvent(state, "group", "day"), { ...state, group: "day", usage: null });
  assert.equal(afterEvent(state, "group", state.group), null);
  assert.equal(afterEvent(state, "group", "nope"), null);
  assert.deepEqual(afterEvent(state, "live", false), { ...state, live: false });
  assert.equal(afterEvent(state, "live", true), null);
  assert.equal(afterEvent(state, "live", "false"), null);
  assert.equal(afterEvent(state, "other", true), null);
});

test("the view holds only data: no key names a URL, a style or a class, no HTML", () => {
  const state = withSample({ ...initialState(), usage: USAGE, error: "<b>x</b>" }, SAMPLE);
  const text = JSON.stringify(viewOf(state));
  assert.doesNotMatch(text, /"[a-zA-Z]*(?:src|href|url|style|class|uri|link|image|icon)[a-zA-Z]*":/i);
  assert.ok(METRICS.every((metric) => ["cpu", "memory", "disk", "network", "process"].includes(metric)));
});
