"use strict";
// The pure half of main.js, with node's own test runner.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const m = require(path.join(__dirname, "..", "1.0.0", "main.js"));

test("the interval comes from the address: 1, 2, 5 or 10 s, default 2 s", () => {
  assert.deepEqual(m.readInterval(""), { interval: 2, fallback: false });
  assert.deepEqual(m.readInterval(undefined), { interval: 2, fallback: false });
  assert.deepEqual(m.readInterval("?interval="), { interval: 2, fallback: false });
  for (const s of [1, 2, 5, 10]) assert.deepEqual(m.readInterval(`?interval=${s}`), { interval: s, fallback: false });
  for (const bad of ["3", "05", "1.0", "x", "-1", "60"]) assert.deepEqual(m.readInterval(`?interval=${bad}`), { interval: 2, fallback: true }, bad);
  assert.deepEqual(m.intervalQuery(2), {});
  assert.deepEqual(m.intervalQuery(5), { interval: "5" });
});

test("a missing figure is unknown, never 0", () => {
  for (const format of [m.formatBytes, m.formatRate, m.formatLoad, m.formatUptime]) {
    for (const missing of [null, undefined, Number.NaN, Infinity, "12"]) assert.equal(format(missing), "unknown");
  }
  assert.equal(m.formatBytes(0), "0 B");
  assert.equal(m.formatLoad(0), "0.0 %");
});

test("bytes, rates, loads and uptimes read as a person reads them", () => {
  assert.equal(m.formatBytes(1023), "1023 B");
  assert.equal(m.formatBytes(1536), "1.5 KiB");
  assert.equal(m.formatBytes(16 * 1024 ** 3), "16.0 GiB");
  assert.equal(m.formatRate(2.5 * 1024 ** 2), "2.5 MiB/s");
  assert.equal(m.formatLoad(37.44), "37.4 %");
  assert.equal(m.formatUptime(9), "9 s");
  assert.equal(m.formatUptime(729), "12 min 9 s");
  assert.equal(m.formatUptime(4 * 3600 + 12 * 60), "4 h 12 min");
  assert.equal(m.formatUptime(3 * 86400 + 4 * 3600 + 5), "3 d 4 h");
  assert.equal(m.coreText(3, 41.23), "Core 3: 41.2 %");
});

test("disks: the percent of a disk, the fullest first, none for a disk with no size", () => {
  const disks = [
    { mount: "/", fs: "ext4", used: 50, total: 100 },
    { mount: "/data", fs: "xfs", used: 90, total: 100 },
    { mount: "/empty", fs: "ext4", used: 0, total: 0 },
  ];
  assert.equal(m.diskPercent(disks[1]), 90);
  assert.equal(m.diskPercent(disks[2]), null);
  assert.deepEqual(m.disksByFill(disks).map((d) => d.mount), ["/data", "/", "/empty"]);
});

test("the history keeps the last readings only and skips a missing one", () => {
  let list = [];
  for (let n = 0; n < 70; n += 1) list = m.pushHistory(list, n);
  assert.equal(list.length, 60);
  assert.equal(list[0], 10);
  assert.equal(m.pushHistory([1], null).length, 1);
  assert.equal(m.pushHistory([1, 2, 3], 4, 3).join(), "2,3,4");
});

test("sparkPoints spans the box from 0 to the top", () => {
  assert.equal(m.sparkPoints([0, 100], 10, 10, 100), "0.0,10.0 10.0,0.0");
  assert.equal(m.sparkPoints([50], 10, 10, 100), "0.0,5.0");
  assert.equal(m.sparkPoints([], 10, 10, 100), "");
  assert.equal(m.sparkPoints([0, 0], 10, 10), "0.0,10.0 10.0,10.0");
});

test("UNAVAILABLE is a clear state of its own; other refusals say what the host said", () => {
  const unavailable = m.refusal(Object.assign(new Error("this build cannot sample"), { code: "UNAVAILABLE" }));
  assert.equal(unavailable.kind, "unavailable");
  assert.match(unavailable.title, /cannot read system numbers/);
  assert.match(unavailable.text, /UNAVAILABLE: this build cannot sample/);
  assert.equal(m.refusal({ code: "PERMISSION", message: "no" }).kind, "refused");
  assert.equal(m.refusal({ code: "RATE_LIMITED", message: "slow" }).kind, "busy");
  assert.equal(m.refusal(new Error("boom")).kind, "error");
  assert.equal(m.refusal(undefined).kind, "error");
});

test("the status line says the CPU and memory, within 200 characters", () => {
  assert.equal(m.statusOf(null, 2), "Waiting for the first reading (every 2 s).");
  assert.equal(m.statusOf({ cpu: { percent: 12.34 }, memory: { percent: 50 } }, 5), "CPU 12.3 %, memory 50.0 %, every 5 s.");
  assert.equal(m.statusOf({ cpu: { percent: 1 } }, 1), "CPU 1.0 %, every 1 s.");
});
