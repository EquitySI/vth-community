"use strict";
// The pure half of main.js, with node's own test runner.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const m = require(path.join(__dirname, "..", "1.0.0", "main.js"));

const row = (key, turns, cost, known, tokens = [10, 20, 5]) => ({
  key, turns, input_tokens: tokens[0], output_tokens: tokens[1], cache_tokens: tokens[2], cost_usd: cost, cost_known: known,
});

test("the grouping comes from the address: day, model or harness, default day", () => {
  assert.deepEqual(m.readGroup(""), { by: "day", fallback: false });
  assert.deepEqual(m.readGroup("?by=model"), { by: "model", fallback: false });
  assert.deepEqual(m.readGroup("?by=harness"), { by: "harness", fallback: false });
  assert.deepEqual(m.readGroup("?by=session"), { by: "day", fallback: true });
  assert.deepEqual(m.groupQuery("day"), {});
  assert.deepEqual(m.groupQuery("model"), { by: "model" });
});

test("the window is the 30 UTC days that end today", () => {
  assert.equal(m.dayOf(Date.parse("2026-12-15T23:59:59Z")), "2026-12-15");
  assert.equal(m.firstDay("2026-12-15", 1), "2026-12-15");
  assert.equal(m.firstDay("2026-12-15", 7), "2026-12-09");
  assert.equal(m.firstDay("2026-03-01", 2), "2026-02-28");
  assert.equal(m.sinceOf("2026-12-15"), "2026-11-16T00:00:00Z");
});

test("a harness with no cost is unknown, never 0", () => {
  assert.equal(m.costText(null, false), "unknown");
  assert.equal(m.costText(0, false), "unknown");
  assert.equal(m.costText(undefined, true), "unknown");
  assert.equal(m.costText(3.5, false), "at least $3.50");
  assert.equal(m.costText(12.4, true), "$12.40");
  assert.equal(m.costText(0, true), "$0.00", "a known cost of zero is shown");
  const rows = m.cleanRows([row("codex", 4, null, false, [null, null, null])]);
  assert.equal(m.costText(m.totalOf(rows).cost, m.totalOf(rows).known), "unknown");
  assert.equal(m.tokensText(m.totalOf(rows).input), "unknown");
});

test("cleanRows keeps the figures that are numbers and makes the rest unknown", () => {
  const [one] = m.cleanRows([{ key: "a", turns: 2, input_tokens: "5", output_tokens: 3, cache_tokens: null, cost_usd: NaN, cost_known: true }]);
  assert.deepEqual(one, { key: "a", turns: 2, input_tokens: null, output_tokens: 3, cache_tokens: null, cost_usd: null, cost_known: false });
  assert.deepEqual(m.cleanRows(null), []);
  assert.deepEqual(m.cleanRows([null, { key: 5 }]), []);
});

test("totals: turns add up, a token column with unknown cells says at least, a cost with an unknown turn says at least", () => {
  const rows = m.cleanRows([row("claude", 3, 1.25, true), row("codex", 2, null, false, [100, null, null])]);
  const total = m.totalOf(rows);
  assert.equal(total.turns, 5);
  assert.equal(m.tokensText(total.input), "110");
  assert.equal(m.tokensText(total.output), "at least 20");
  assert.equal(m.costText(total.cost, total.known), "at least $1.25");
  const known = m.totalOf(m.cleanRows([row("a", 1, 1, true), row("b", 1, 2, true)]));
  assert.equal(m.costText(known.cost, known.known), "$3.00");
});

test("today, 7 and 30 days are summed from the by-day rows by date", () => {
  const days = m.cleanRows([row("2026-11-10", 9, 9, true), row("2026-11-20", 3, 3, true), row("2026-12-10", 2, 2, true), row("2026-12-15", 1, 0.5, true)]);
  assert.equal(m.periodTotal(days, 1, "2026-12-15").turns, 1);
  assert.equal(m.periodTotal(days, 7, "2026-12-15").turns, 3);
  assert.equal(m.periodTotal(days, 30, "2026-12-15").turns, 6);
  assert.equal(m.statusOf(days, "2026-12-15"), "Today $0.50, 1 turn.");
  assert.equal(m.statusOf([], "2026-12-15"), "Today $0.00, 0 turns.");
});

test("the day chart has 30 bars ending today; a day without turns is an empty bar", () => {
  const bars = m.dayBars(m.cleanRows([row("2026-12-14", 2, 1, true)]), "2026-12-15");
  assert.equal(bars.length, 30);
  assert.equal(bars[0].key, "2026-11-16");
  assert.equal(bars[29].key, "2026-12-15");
  assert.equal(bars[28].turns, 2);
  assert.equal(bars[29].turns, 0);
  assert.equal(m.dayText(bars[28]), "Dec 14: $1.00, 2 turns");
});

test("labels, fresh rows and the order of a table", () => {
  assert.equal(m.keyLabel("day", "2026-12-05"), "Dec 05");
  assert.equal(m.keyLabel("model", "2026-12-05"), "2026-12-05");
  assert.equal(m.keyLabel("model", "claude-opus-5-5"), "claude-opus-5-5");
  assert.deepEqual(m.freshKeys([row("a", 1, 1, true)], [row("a", 2, 1, true), row("b", 1, 1, true), row("c", 0, 0, true)]), ["a", "b"]);
  const days = m.tableRows("day", [row("2026-12-01", 1, 1, true), row("2026-12-03", 1, 1, true)]);
  assert.deepEqual(days.map((r) => r.key), ["2026-12-03", "2026-12-01"]);
  const models = m.tableRows("model", m.cleanRows([row("x", 9, null, false), row("y", 1, 5, true), row("z", 3, 5, true)]));
  assert.deepEqual(models.map((r) => r.key), ["z", "y", "x"]);
  assert.equal(m.tokensText(3200000), "3.2M");
  assert.equal(m.tokensText(1204), "1,204");
});

test("UNAVAILABLE and PERMISSION are clear states", () => {
  assert.equal(m.refusal({ code: "UNAVAILABLE", message: "x" }).kind, "unavailable");
  assert.equal(m.refusal({ code: "PERMISSION", message: "x" }).kind, "refused");
  assert.equal(m.refusal(new Error("x")).kind, "error");
});
