"use strict";
// The page over a host in the shape of the dataset equitysi/vn30-basis-1m (host.js): what a person sees at the first draw, when bars
// arrive, when something is missing or refused, over the roll of 17/18 December 2026 and through a day. All bars are made up.
const test = require("node:test");
const assert = require("node:assert/strict");

const { FRONT, INDEX, NEXT, SESSIONS, at } = require("./bars.js");
const { liveHost } = require("./host.js");
const { openPage } = require("./page.js");

const PANELS = ["candles", "basis", "zscore", "calendar_spread", "volume"];
/** What each panel draws: the candles, the line or the bars. */
const SHAPES = { candles: { class: "candle" }, basis: { "data-series": "basis" }, zscore: { "data-series": "zscore" }, calendar_spread: { "data-series": "calendar-spread" }, volume: { class: "bars", "data-series": "volume" } };
const today = (clock) => at(`2026-12-24 ${clock}`);
const shapes = (page) => PANELS.map((id) => page.shape(id, SHAPES[id]));
const reading = (page, id) => page.panel(id).one({ class: "reading" }).seen;
const button = (page, text) => page.root.all({ tag: "button" }).find((element) => element.seen === text);

async function open(clock, options, view) {
  const host = liveHost({ now: typeof clock === "number" ? clock : today(clock), ...options });
  return { host, page: await openPage(host, view) };
}

test("the first draw: the figures, the five panels and the state", async () => {
  const { host, page } = await open("10:42:24");
  assert.equal(page.chip(), "Live, last bar 10:42 24 s ago");
  assert.equal(page.tile("last"), "Last price 1,852.4 pts Last bar 10:42");
  assert.equal(page.tile("change"), "Change +6.3 (+0.34%) since the previous close");
  assert.equal(page.tile("basis"), "Basis +7.20 pts Premium +0.39%");
  assert.equal(page.tile("zscore"), "z-score +2.27 60 bars of 1 minute");
  assert.equal(page.tile("calendar_spread"), "Calendar spread −2.70 pts VN30F2M minus VN30F1M");
  assert.equal(page.tile("volume"), "Volume today 146,160 contracts 1.4× usual");
  for (const [n, shape] of shapes(page).entries()) assert.ok(shape.length > 100, `${PANELS[n]} draws nothing`);
  assert.match(page.panel("volume").seen, /1\.4× usual today to 10:42/);
  assert.match(page.panel("basis").seen, /Uses 340 of 341 bars/);
  assert.equal(page.root.one({ class: "source" }).seen, "Data: VN30F1M, VN30F2M and VN30 from vth, dataset vn30-basis-1m. Times are Vietnam time.");
  assert.deepEqual(host.status, [{ state: "running", detail: "Reading the bars." }, { state: "running", detail: "Live, last bar 10:42" }]);
  assert.equal(page.document.documentElement.getAttribute("data-theme"), "dark");
  host.theme("light");
  assert.equal(page.document.documentElement.getAttribute("data-theme"), "light");
});

test("before the first answer the page says that it reads, and after ten seconds that it still does", async () => {
  const host = liveHost({ now: today("10:42:24") });
  host.vth.market.datasets = () => new Promise(() => {});
  const page = await openPage(host);
  assert.equal(page.chip(), "Reading the bars.");
  assert.doesNotMatch(page.root.seen, /Still working/);
  await page.moveTo(today("10:42:35"), { check: false });
  assert.match(page.root.seen, /Still working\.\.\./);
});

test("a new bar moves all five panels, and reads nothing", async () => {
  const { host, page } = await open("10:42:24");
  const before = shapes(page);
  const control = page.panel("basis").one({ role: "slider" });
  const calls = host.calls.length;
  await page.moveTo(today("10:43:22"));
  const after = shapes(page);
  // VN30F2M trades in this minute too, so each of the five has one bar more.
  for (const [n, id] of PANELS.entries()) assert.notEqual(after[n], before[n], id);
  assert.equal(page.chip(), "Live, last bar 10:43 22 s ago");
  assert.equal(page.tile("last"), "Last price 1,851.7 pts Last bar 10:43");
  assert.equal(host.calls.length, calls);
  assert.equal(page.panel("basis").one({ role: "slider" }), control, "the keyboard keeps its place");
});

test("VN-R6: four bars at once are all there after one read a symbol", async () => {
  const { host, page } = await open("10:42:24");
  const calls = host.calls.length;
  await page.moveTo(today("10:46:25"));
  const reads = host.calls.slice(calls);
  assert.deepEqual(reads.map((call) => [call.symbols[0], call.start]).sort(), [FRONT, INDEX, NEXT].sort().map((symbol) => [symbol, new Date(today("10:42")).toISOString()]));
  assert.match(page.panel("volume").seen, /today to 10:46/);
  // 116 bars to 10:42 and four more of 1,260 contracts.
  assert.equal(page.tile("volume"), "Volume today 151,200 contracts 1.4× usual");
  const bars = page.panel("candles").one({ role: "slider" });
  assert.equal(bars.getAttribute("aria-valuemax"), String(255 + 116 + 4));
});

test("the age of the last bar moves every five seconds without a new bar, and the state follows the clock", async () => {
  const { page } = await open("10:42:24");
  assert.deepEqual(page.ticks.map((tick) => tick.ms), [5000]);
  await page.moveTo(today("10:42:29"), { check: false });
  assert.equal(page.chip(), "Live, last bar 10:42 29 s ago");
  await page.moveTo(today("10:45:01"), { check: false });
  assert.equal(page.chip(), "Stopped 3 min ago");
  assert.equal(page.root.one({ class: "follow" }).seen, "No new bars since 10:42. To keep the data current: vth data follow vn30-basis-1m Copy");
  await page.moveTo(today("10:46:25"));
  assert.equal(page.chip(), "Live, last bar 10:46 25 s ago");
  assert.equal(page.root.one({ class: "follow" }).seen, "");
});

test("without VN30F2M its panel has the command, and the four others draw", async () => {
  const { host, page } = await open("10:42:24", { without: [NEXT] });
  assert.equal(host.reads(NEXT).length, 0);
  assert.equal(page.tile("calendar_spread"), "Calendar spread – The calendar spread needs VN30F2M.");
  assert.match(page.panel("calendar_spread").seen, /The calendar spread needs VN30F2M\. Get it with: vth plugins install equitysi\/vn30-basis-1m Copy$/);
  const drawn = shapes(page).map((shape) => shape.length > 0);
  assert.deepEqual(drawn, [true, true, true, false, true]);
  assert.equal(page.tile("basis"), "Basis +7.20 pts Premium +0.39%");
});

test("without any dataset the page says what is missing and how to get it, and reads nothing", async () => {
  const { host, page } = await open("10:42:24", { without: [FRONT, NEXT, INDEX] });
  assert.match(page.root.seen, /^No dataset No VN30F1M bars yet\. VN30F1M is in no dataset on this PC\. .* Get it with: vth plugins install equitysi\/vn30-basis-1m Copy$/);
  assert.deepEqual(host.calls.map((call) => call.name), ["datasets"]);
  assert.deepEqual(host.status.at(-1), { state: "running", detail: "No VN30F1M bars yet." });
});

test("a dataset without a bar: the command to follow it, and the page draws when bars come", async () => {
  const { host, page } = await open("09:20:24", { sessions: [] });
  assert.match(page.root.seen, /^No bars No time yet No VN30F1M bars yet\. .* To keep the data current: vth data follow vn30-basis-1m Copy$/);
  const { rows } = liveHost({ now: host.now, sessions: ["2026-12-24"] });
  Object.assign(host.rows, rows);
  await page.moveTo(today("09:21:24"));
  assert.equal(page.tile("last"), "Last price 1,850.7 pts Last bar 09:21");
  assert.equal(page.tile("change"), "Change – No earlier session to compare with.");
});

test("a refused first read: the reason, and Retry reads again", async () => {
  const host = liveHost({ now: today("10:42:24") });
  host.refusal = "market.read is not granted for vn30-basis-1m";
  const page = await openPage(host);
  assert.equal(page.root.seen, "Refused vth refused the read: market.read is not granted for vn30-basis-1m Retry");
  assert.deepEqual(host.status.at(-1), { state: "running", detail: "vth refused the read: market.read is not granted for vn30-basis-1m" });
  host.refusal = null;
  button(page, "Retry").send("click");
  await page.settle();
  assert.equal(page.chip(), "Live, last bar 10:42 24 s ago");
  assert.deepEqual(host.status.at(-1), { state: "running", detail: "Live, last bar 10:42" });
});

test("a refused later read keeps what is drawn, and Retry of the page or of the tab takes the notice away", async () => {
  const { host, page } = await open("10:42:24");
  const drawn = shapes(page);
  for (const again of [() => button(page, "Retry").send("click"), host.retry]) {
    host.refusal = "the main does not answer";
    host.retry();
    await page.settle();
    assert.match(page.root.seen, /vth refused the read: the main does not answer Retry/);
    assert.deepEqual(shapes(page), drawn);
    host.refusal = null;
    again();
    await page.settle();
    assert.doesNotMatch(page.root.seen, /refused/);
  }
  assert.equal(host.calls.filter((call) => call.name === "subscribe").length, 1);
});

test("the roll of 17/18 December 2026: the mark, the new contract, and the z-score that collects", async () => {
  const sessions = SESSIONS.filter((date) => date <= "2026-12-18");
  const { page } = await open(at("2026-12-18 09:12:24"), { sessions });
  assert.equal(page.tile("change"), "Change – New contract, no earlier close.");
  assert.equal(page.tile("zscore"), "z-score – Collecting: 12 of 60 bars since the roll.");
  for (const id of ["candles", "basis", "zscore", "calendar_spread"]) assert.match(page.panel(id).seen, /Roll 18 Dec/, id);
  assert.doesNotMatch(page.panel("volume").seen, /Roll/);
  assert.equal(page.panel("zscore").one({ role: "progressbar" }).getAttribute("aria-valuenow"), "20");
  // The line of the basis breaks at the roll: one move more than the gaps have.
  const moves = page.shape("basis", SHAPES.basis).split("M").length - 1;
  assert.equal(moves, 2);
  assert.match(page.panel("zscore").seen, /The line restarts at the roll\./);
});

test("through a day: what the page says at each time of the clock", async () => {
  const cases = [
    ["08:50:24", "Live, last bar 08:50 24 s ago", "Basis – Starts at 09:00, when the index has its first bar"],
    ["09:05:24", "Live, last bar 09:05 24 s ago", "Basis +5.50 pts Premium +0.30%"],
    ["12:10", "Closed. Last bar 11:30, Thu 24 Dec 40 min ago", "Basis +6.50 pts Premium +0.35%"],
    ["13:02", "Live, last bar 13:01 1 min ago", "Basis +6.50 pts Premium +0.35%"],
    ["14:40", "Closing auction Last bar 14:30, 10 min ago", "Basis +6.50 pts Premium +0.35%"],
    ["15:00", "Closed. Last bar 14:45, Thu 24 Dec 15 min ago", "Basis +6.50 pts Premium +0.35%"],
  ];
  const { page } = await open("08:49:24");
  for (const [clock, chip, basis] of cases) {
    // The same words when the page was open all day and when it opens at that time.
    await page.moveTo(today(clock));
    const fresh = (await open(clock)).page;
    for (const one of [page, fresh]) {
      assert.equal(one.chip(), chip, clock);
      assert.equal(one.tile("basis"), basis, clock);
    }
    assert.deepEqual(shapes(page), shapes(fresh), clock);
  }
});

test("a weekend and the morning before the opening: no volume of today, and the last session stays drawn", async () => {
  for (const now of [at("2026-12-26 11:00"), at("2026-12-25 08:30")]) {
    const { page } = await open(now);
    assert.equal(page.tile("volume"), "Volume today – No trades today.");
    assert.match(page.chip(), /^Closed\. Last bar 14:45, Thu 24 Dec/);
    assert.match(page.panel("volume").seen, /No trades today\./);
    assert.ok(page.shape("volume", { "data-faint": "" }).length > 100);
    assert.equal(page.shape("volume", SHAPES.volume), "");
  }
});

test("a holiday: the notice with the command, and yesterday's charts under it", async () => {
  const { page } = await open(at("2026-12-25 10:42:24"));
  assert.match(page.root.seen, /No bars today The last bar is 14:45, Thu 24 Dec\. .* vth data follow vn30-basis-1m Copy/);
  assert.equal(page.chip(), "Last bar 14:45, Thu 24 Dec 19 h ago");
  for (const id of PANELS.slice(0, 4)) assert.ok(page.shape(id, SHAPES[id]).length > 100, id);
});

test("the size and the window are chosen by click and by key, and the address keeps them", async () => {
  const { host, page } = await open("10:42:24");
  const calls = host.calls.length;
  button(page, "5m").send("click");
  assert.match(page.panel("candles").seen, /5-minute candles in points/);
  const chosen = () => page.root.all({ role: "radio", "aria-checked": "true" }).map((one) => one.seen);
  assert.deepEqual(chosen(), ["5m", "60"]);
  button(page, "60").send("keydown", { key: "ArrowRight" });
  assert.deepEqual(chosen(), ["5m", "120"]);
  assert.equal(page.document.activeElement.seen, "120");
  assert.match(page.tile("zscore"), /120 bars of 1 minute$/);
  assert.deepEqual(host.queries, [{ interval: "5m" }, { interval: "5m", window: "120" }]);
  assert.equal(host.calls.length, calls, "the same bars are drawn again, none is read");
  const again = await openPage(host, { query: "interval=5m&window=120" });
  assert.deepEqual(again.root.all({ role: "radio", "aria-checked": "true" }).map((one) => one.seen), ["5m", "120"]);
});

test("a wrong address: the defaults and a notice, until the person chooses", async () => {
  const { page } = await open("10:42:24", {}, { query: "interval=1D&window=50" });
  const note = /Showing 1m bars and a window of 60: the address had an interval and a window the page does not have/;
  assert.match(page.root.seen, note);
  button(page, "15m").send("click");
  assert.doesNotMatch(page.root.seen, note);
});

test("the pointer and the keys on one chart read the same bar in all five", async () => {
  const { page } = await open("10:42:24");
  const plot = page.panel("basis").one({ role: "slider" });
  plot.send("pointermove", { pointerType: "mouse", clientX: 0 });
  for (const id of PANELS) assert.match(reading(page, id), /^23 Dec 08:46/, id);
  assert.match(reading(page, "basis"), /VN30 starts at 09:00$/);
  assert.equal(page.root.all({ class: "crosshair" }).length, 5);
  plot.send("pointerleave", { pointerType: "mouse" });
  assert.match(reading(page, "basis"), /^24 Dec 10:42 Basis \+7\.20 points above the index Premium \+0\.39%$/);
  assert.equal(page.root.all({ class: "crosshair" }).length, 0);
  assert.ok(plot.send("keydown", { key: "ArrowLeft" }).stopped);
  plot.send("keydown", { key: "ArrowLeft" });
  assert.match(plot.getAttribute("aria-valuetext"), /^24 Dec 10:41\. Basis \+5\.50 points above the index; Premium/);
  assert.match(reading(page, "calendar_spread"), /no VN30F2M bar at this time$/);
  plot.send("blur", { relatedTarget: page.panel("volume").one({ role: "slider" }) });
  assert.match(reading(page, "volume"), /^24 Dec 10:41/);
  plot.send("keydown", { key: "Escape" });
  assert.match(reading(page, "volume"), /^24 Dec 10:42/);
});

test("a finger reads a bar when it rests, and a swipe does not", async () => {
  const { page } = await open("10:42:24");
  const plot = page.panel("candles").one({ role: "slider" });
  const crossed = () => page.root.all({ class: "crosshair" }).length;
  plot.send("pointerdown", { pointerType: "touch", clientX: 500, clientY: 10 });
  plot.send("pointermove", { pointerType: "touch", clientX: 500, clientY: 40 });
  await page.settle(400);
  assert.equal(crossed(), 0);
  plot.send("pointerdown", { pointerType: "touch", clientX: 500, clientY: 10 });
  await page.settle(400);
  assert.equal(crossed(), 5);
  plot.send("pointerup", { pointerType: "touch" });
  await page.settle(1900);
  assert.equal(crossed(), 5);
  await page.settle(200);
  assert.equal(crossed(), 0);
});

test("Copy says what it did: copied, or selected where the browser refuses", async () => {
  for (const [copies, word] of [[true, "Copied"], [false, "Selected"]]) {
    const { page } = await open("10:42:24", { without: [NEXT] }, { copies });
    const box = page.panel("calendar_spread").one({ class: "command-box" });
    box.one({ tag: "button" }).send("click");
    assert.equal(box.seen, `vth plugins install equitysi/vn30-basis-1m ${word}`);
  }
});
