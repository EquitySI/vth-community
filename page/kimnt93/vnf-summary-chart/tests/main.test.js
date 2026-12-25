"use strict";
// The reader and the words of the page (src/main.js): which bars it asks the host for, and every text of the tables of
// EquitySI/vth-community#54 for the case it belongs to. All bars are made up.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const F = require(path.join(__dirname, "..", "src", "figures.js"));
const P = require(path.join(__dirname, "..", "src", "main.js"));
const { FRONT, INDEX, NEXT, at, bar, clocks, day } = require("./bars.js");
const { DATASET, liveHost } = require("./host.js");

const settled = async () => {
  for (let turn = 0; turn < 5; turn += 1) await new Promise((resolve) => setImmediate(resolve));
};
const event = (symbol, time, close = 1850) => ({ symbol, interval: "1m", end: new Date(at(time)).toISOString(), open: close, high: close, low: close, close, volume: 1 });
const columns = (symbol, bars) => ({
  datetime: bars.map((b) => new Date(b.end).toISOString()),
  symbol: bars.map(() => symbol),
  open: bars.map((b) => b.open),
  high: bars.map((b) => b.high),
  low: bars.map((b) => b.low),
  close: bars.map((b) => b.close),
  volume: bars.map((b) => b.volume),
});

// ---- the reader ----

/** A reader of VN30F1M alone, over a host whose dataset is `stored` and whose reads are answered when the test says so. */
async function readerOf(stored, now) {
  const clock = { now: at(now) };
  const reads = [];
  let send = null;
  let hold = false;
  const waiting = [];
  const answer = (query) => {
    const [from, to] = [query.start ? Date.parse(query.start) : -Infinity, query.end ? Date.parse(query.end) : Infinity];
    return columns(FRONT, stored.filter((b) => b.end >= from && b.end <= to).slice(-query.limit));
  };
  const vth = {
    market: {
      datasets: async () => [{ id: DATASET, source: "dnse", interval: "1m", symbols: [FRONT] }],
      history: (query) => {
        reads.push(query);
        return hold ? new Promise((resolve) => waiting.push(() => resolve(answer(query)))) : Promise.resolve(answer(query));
      },
      subscribe: async (_query, callback) => {
        send = callback;
        return "s1";
      },
    },
  };
  const reader = P.createReader({ vth, now: () => clock.now, changed: () => {} });
  await reader.start();
  reads.length = 0;
  return {
    reader,
    reads,
    clock,
    send: (...events) => events.forEach((e) => send(e)),
    holdReads: () => (hold = true),
    release: async () => {
      for (const run of waiting.splice(0)) run();
      await settled();
    },
    ends: () => reader.state().front.map((b) => b.end),
  };
}

test("VN-R6: bars that came between two events are read again, once, from the last bar on", async () => {
  const stored = [bar("2026-12-24 09:01", 1850)];
  const page = await readerOf(stored, "2026-12-24 09:01");
  stored.push(...day("2026-12-24", [["09:02", 1851], ["09:03", 1852], ["09:04", 1853], ["09:05", 1854]]));
  page.send(event(FRONT, "2026-12-24 09:04", 1853), event(FRONT, "2026-12-24 09:05", 1854));
  await settled();
  assert.deepEqual(page.ends(), ["09:01", "09:02", "09:03", "09:04", "09:05"].map((clock) => at(`2026-12-24 ${clock}`)));
  assert.equal(page.reads.length, 1);
  assert.equal(Date.parse(page.reads[0].start), at("2026-12-24 09:01"));
  assert.deepEqual([page.reads[0].dataset, page.reads[0].symbols, page.reads[0].end], [DATASET, [FRONT], undefined]);
});

test("VN-R6: an event one minute after the last bar reads nothing", async () => {
  const page = await readerOf([bar("2026-12-24 09:01", 1850)], "2026-12-24 09:01");
  page.send(event(FRONT, "2026-12-24 09:02"));
  await settled();
  assert.equal(page.reads.length, 0);
  assert.deepEqual(page.ends(), [at("2026-12-24 09:01"), at("2026-12-24 09:02")]);
});

test("VN-R6: one read at a time for a symbol, and another one when the answer still leaves a gap", async () => {
  const stored = [bar("2026-12-24 09:01", 1850)];
  const page = await readerOf(stored, "2026-12-24 09:01");
  page.holdReads();
  stored.push(bar("2026-12-24 09:03", 1852));
  page.send(event(FRONT, "2026-12-24 09:03"));
  page.send(event(FRONT, "2026-12-24 09:09"), event(FRONT, "2026-12-24 09:10"));
  assert.equal(page.reads.length, 1);
  stored.push(...day("2026-12-24", clocks("09:04", "09:10").map((clock) => [clock, 1853])));
  await page.release();
  // The answer holds every bar by the time it arrives: no second read.
  assert.equal(page.reads.length, 1);
  assert.equal(page.ends().length, 9);

  page.send(event(FRONT, "2026-12-24 09:15"));
  assert.equal(page.reads.length, 2);
  page.send(event(FRONT, "2026-12-24 09:20"));
  // The dataset has nothing newer than 09:10 yet, so what lies between 09:15 and 09:20 is asked for in a second read.
  await page.release();
  assert.equal(page.reads.length, 3);
  assert.equal(Date.parse(page.reads[2].start), at("2026-12-24 09:15"));
});

test("the first read: the datasets once, one read a symbol, a second one of VN30F1M, one subscription a dataset", async () => {
  const datasets = [
    { id: "futures", source: "dnse", interval: "1m", symbols: [FRONT, NEXT, "VN30F1Q"] },
    { id: "index", source: "DNSE", interval: "1m", symbols: [INDEX] },
    { id: "daily", source: "dnse", interval: "1d", symbols: [FRONT] },
    { id: "other", source: "yahoo", interval: "1m", symbols: [FRONT] },
  ];
  const host = liveHost({ now: at("2026-12-24 10:42:24"), datasets });
  const reader = P.createReader({ vth: host.vth, now: () => host.now, changed: () => {} });
  assert.equal(reader.state().phase, "reading");
  await reader.start();
  assert.equal(host.calls.filter((call) => call.name === "datasets").length, 1);
  const [first, second, ...more] = host.reads(FRONT);
  assert.deepEqual(first, { name: "history", dataset: "futures", symbols: [FRONT], limit: 5000 });
  const oldest = host.rows[FRONT].filter((row) => row.end <= host.now).slice(-5000)[0].end;
  assert.deepEqual([second.limit, Date.parse(second.end)], [5000, oldest]);
  assert.equal(more.length, 0);
  assert.equal(host.reads(NEXT).length, 1);
  assert.deepEqual(host.reads(INDEX).map((call) => call.dataset), ["index"]);
  assert.deepEqual(
    host.calls.filter((call) => call.name === "subscribe").map(({ dataset, symbols }) => ({ dataset, symbols })),
    [{ dataset: "futures", symbols: [FRONT, NEXT] }, { dataset: "index", symbols: [INDEX] }],
  );
  // Both reads together: every bar there is, and none twice, though the oldest one of the first is in the second too.
  const { front } = reader.state();
  assert.deepEqual(front.map((b) => b.end), host.rows[FRONT].filter((row) => row.end + 20000 <= host.now).map((row) => row.end));
  assert.ok(front.length > 5000);
});

test("the last day is read again when a part of the session ends and on Retry, and a corrected bar is taken over", async () => {
  const stored = [bar("2026-12-23 14:45", 1840), bar("2026-12-24 11:29", 1850), bar("2026-12-24 11:30", 1851)];
  const page = await readerOf(stored, "2026-12-24 11:29:50");
  page.reader.tick();
  assert.equal(page.reads.length, 0);
  stored[1] = bar("2026-12-24 11:29", 1849);
  page.clock.now = at("2026-12-24 11:30:03");
  page.reader.tick();
  page.reader.tick();
  await settled();
  assert.deepEqual(page.reads.map((query) => Date.parse(query.start)), [at("2026-12-24 00:00")]);
  assert.deepEqual(page.reader.state().front.map((b) => b.close), [1840, 1849, 1851]);
  page.clock.now = at("2026-12-24 14:45:02");
  page.reader.tick();
  await settled();
  assert.equal(page.reads.length, 2);
  page.reader.retry();
  await settled();
  assert.equal(page.reads.length, 3);
});

test("lastPartEnd: 11:30 and 14:45 of a weekday; a weekend has none", () => {
  const cases = [
    ["2026-12-24 11:29:59", "2026-12-23 14:45"],
    ["2026-12-24 11:30", "2026-12-24 11:30"],
    ["2026-12-24 14:45", "2026-12-24 14:45"],
    ["2026-12-27 15:00", "2026-12-25 14:45"],
    ["2026-12-28 09:00", "2026-12-25 14:45"],
  ];
  for (const [now, end] of cases) assert.equal(P.lastPartEnd(at(now)), at(end), now);
});

test("a symbol whose dataset is empty is read whole when its first bar arrives", async () => {
  const stored = [];
  const page = await readerOf(stored, "2026-12-24 09:02");
  assert.deepEqual([page.reader.state().phase, page.ends()], ["ready", []]);
  stored.push(...day("2026-12-24", [["09:01", 1850], ["09:02", 1851]]));
  page.send(event(FRONT, "2026-12-24 09:02", 1851));
  await settled();
  assert.deepEqual(page.reads, [{ dataset: DATASET, symbols: [FRONT], limit: 5000 }]);
  assert.equal(page.ends().length, 2);
});

test("a refused read keeps the bars and says the host's reason, and the next good read takes it away", async () => {
  const host = liveHost({ now: at("2026-12-24 10:42:24") });
  const reader = P.createReader({ vth: host.vth, now: () => host.now, changed: () => {} });
  await reader.start();
  const { length } = reader.state().front;
  host.refusal = "market.read is not granted";
  reader.retry();
  await settled();
  assert.equal(reader.state().refusal, "market.read is not granted");
  assert.equal(reader.state().front.length, length);
  host.refusal = null;
  reader.retry();
  await settled();
  assert.equal(reader.state().refusal, null);
});

// ---- the words ----

const SESSIONS = ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18", "2026-12-21"];
/** Bars of one symbol for some dates, each at every clock time, with a price that moves by the minute. */
const series = (dates, minutes, price, volume = 100) => dates.flatMap((date) => day(date, minutes.map((clock, n) => [clock, price + (n % 3) / 2, volume])));
const MORNING = clocks("08:46", "10:42");
const WITH_INDEX = clocks("09:01", "10:42");
const NOW = "2026-12-21 10:42:24";

/** The figures over a small market: six sessions to 10:42, the last one today. `input` replaces a part. */
function figuresOf(input = {}, now = NOW) {
  return F.figuresOf({
    front: series(SESSIONS, MORNING, 1850),
    next: series(SESSIONS, MORNING, 1847),
    index: series(SESSIONS, WITH_INDEX, 1845),
    now: at(now),
    ...input,
  });
}
const tileOf = (figures, id, now = NOW) => P.tilesOf(figures, at(now)).find((tile) => tile.id === id);
const panelOf = (figures, id) => P.panelsOf(figures, "1m").panels[id];

test("the figures of now, as they are written", async () => {
  const host = liveHost({ now: at("2026-12-24 10:42:24") });
  const reader = P.createReader({ vth: host.vth, now: () => host.now, changed: () => {} });
  await reader.start();
  const figures = F.figuresOf({ ...reader.state(), now: host.now });
  // The numbers are those of figures.functional.test.js, which worked them out by hand.
  assert.deepEqual(
    P.tilesOf(figures, host.now).map(({ id, value, unit, sub }) => [id, value, unit, sub]),
    [
      ["last", "1,852.4", "pts", "Last bar 10:42"],
      ["change", "+6.3 (+0.34%)", undefined, "since the previous close"],
      ["basis", "+7.20", "pts", "Premium +0.39%"],
      ["zscore", "+2.27", undefined, "60 bars of 1 minute"],
      ["calendar_spread", "−2.70", "pts", "VN30F2M minus VN30F1M"],
      ["volume", "146,160", "contracts", "1.4× usual"],
    ],
  );
  assert.equal(P.spokenTile(P.tilesOf(figures, host.now)[2]), "Basis, plus 7.20 points, premium plus 0.39 percent, above the index");
  assert.equal(P.spokenTile(P.tilesOf(figures, host.now)[1]), "Change, plus 6.3 points, plus 0.34 percent, since the previous close");
});

test("a figure without a value has a dash and its reason, word for word", () => {
  const oneSession = { front: series(["2026-12-21"], MORNING, 1850), index: series(["2026-12-21"], WITH_INDEX, 1845) };
  const thirteen = clocks("09:01", "09:12");
  const cases = [
    ["change", figuresOf(oneSession), "No earlier session to compare with."],
    ["change", figuresOf({ front: series(["2026-12-17", "2026-12-18"], MORNING, 1850) }, "2026-12-18 10:42:24"), "New contract, no earlier close."],
    ["basis", figuresOf({ index: null }), "The basis needs the VN30 index."],
    ["zscore", figuresOf({ index: null }), "The basis needs the VN30 index."],
    ["basis", figuresOf({ index: [] }), "No common minute of VN30F1M and VN30."],
    ["basis", figuresOf({ front: series(SESSIONS, clocks("08:46", "08:50"), 1850) }, "2026-12-21 08:50:24"), "Starts at 09:00, when the index has its first bar"],
    ["zscore", figuresOf({ front: series(SESSIONS.slice(0, 5), thirteen, 1850), index: series(SESSIONS.slice(0, 5), thirteen, 1845) }, "2026-12-18 09:12:24"), "Collecting: 12 of 60 bars since the roll."],
    ["zscore", figuresOf({ front: series(["2026-12-21"], thirteen, 1850), index: series(["2026-12-21"], thirteen, 1845) }, "2026-12-21 09:12:24"), "Collecting: 12 of 60 bars."],
    ["zscore", figuresOf(), "The basis did not move."],
    ["calendar_spread", figuresOf({ next: null }), "The calendar spread needs VN30F2M."],
    ["calendar_spread", figuresOf({ next: [] }), "No common minute of VN30F2M and VN30F1M."],
    ["volume", figuresOf({}, "2026-12-22 08:46:10"), "No trades today."],
  ];
  for (const [id, figures, text] of cases) {
    const { value, sub } = tileOf(figures, id);
    assert.deepEqual([value, sub], [null, text]);
    assert.match(P.spokenTile(tileOf(figures, id)), /, no figure\. /);
  }
});

test("the volume of today is never that of an earlier session: a weekend and the time before the opening say so", () => {
  // Thursday's session is the last one; Saturday and Friday 08:30 have none of their own.
  for (const now of ["2026-12-26 11:00", "2026-12-25 08:30"]) {
    const figures = figuresOf({ front: series([...SESSIONS, "2026-12-24"], MORNING, 1850) }, now);
    assert.deepEqual([tileOf(figures, "volume", now).value, tileOf(figures, "volume", now).sub], [null, "No trades today."]);
    const panel = panelOf(figures, "volume");
    assert.equal(panel.text, "No trades today.");
    assert.equal(panel.aside, null);
    const { bars } = panel.chart({ start: 0, count: figures.candles.length }).panes[0];
    assert.equal(bars.values.length, figures.candles.length);
    assert.equal(bars.strongFrom, figures.candles.length, "the last session is drawn faint");
  }
});

test("the volume stands alone with fewer than five earlier sessions", () => {
  const figures = figuresOf({ front: series(SESSIONS.slice(2), MORNING, 1850) });
  assert.deepEqual([tileOf(figures, "volume").value, tileOf(figures, "volume").sub], ["11,700", "Needs 5 sessions. This dataset has 3."]);
  const panel = panelOf(figures, "volume");
  assert.equal(panel.text, "Usual level needs 5 sessions.");
  assert.deepEqual(panel.chart({ start: 0, count: figures.candles.length }).panes[0].lines, []);
  assert.deepEqual(panel.read(0).map((item) => item.label), ["Volume"]);
});

test("no usual volume at this time of the day has its own words", () => {
  const early = SESSIONS.slice(0, 5).flatMap((date) => day(date, [["10:00", 1850, 100]]));
  const figures = figuresOf({ front: [...early, bar("2026-12-21 09:05", 1851, 50)] }, "2026-12-21 09:05:20");
  assert.equal(tileOf(figures, "volume").sub, "No usual volume to compare with.");
});

test("every reason of figures.js has words, and one it does not have is refused", () => {
  const source = require("node:fs").readFileSync(path.join(__dirname, "..", "src", "figures.js"), "utf8");
  const reasons = new Set([...source.matchAll(/reason: "([a-z_]+)"/g)].map(([, reason]) => reason));
  assert.ok(reasons.size >= 11);
  for (const reason of reasons) assert.ok(P.reasonText({ reason, symbol: NEXT, have: 1, need: 5 }, "basis").length > 5, reason);
  assert.throws(() => P.reasonText({ reason: "unknown" }, "basis"), RangeError);
});

test("the panels say how many bars they use, and only when some are left out", () => {
  const all = figuresOf();
  assert.deepEqual(panelOf(all, "basis").notes.filter(Boolean), ["Starts at 09:00, when the index has its first bar"]);
  assert.deepEqual(panelOf(all, "calendar_spread").notes.filter(Boolean), []);
  const index = series(SESSIONS, WITH_INDEX, 1845).filter((b) => b.end !== at("2026-12-21 10:00"));
  const next = series(SESSIONS, MORNING, 1847).filter((b) => b.end !== at("2026-12-21 10:00"));
  const some = figuresOf({ index, next });
  assert.ok(panelOf(some, "basis").notes.includes("Uses 203 of 204 bars"));
  assert.ok(panelOf(some, "calendar_spread").notes.includes("Uses 233 of 234 bars"));
});

test("a panel whose symbol is in no dataset has the command, and one that collects says how far it is", () => {
  const { text, command, chart } = panelOf(figuresOf({ next: null }), "calendar_spread");
  assert.deepEqual([text, command, chart], ["The calendar spread needs VN30F2M.", "vth plugins install equitysi/vn30-basis-1m", null]);
  const minutes = clocks("09:01", "09:12");
  const figures = figuresOf({ front: series(SESSIONS.slice(0, 5), minutes, 1850), index: series(SESSIONS.slice(0, 5), minutes, 1845) }, "2026-12-18 09:12:24");
  const panel = panelOf(figures, "zscore");
  assert.deepEqual([panel.text, panel.progress, panel.command], ["Collecting: 12 of 60 bars since the roll.", 0.2, null]);
  assert.match(panel.notes[0], /The line restarts at the roll\.$/);
  assert.notEqual(panel.chart, null);
});

test("the reading of a bar: values with their side in words, and why there is none", () => {
  const model = P.panelsOf(figuresOf(), "1m");
  const first = model.panels.basis.read(0);
  assert.deepEqual(first, [{ label: "Basis", value: "–", word: "VN30 starts at 09:00" }]);
  const last = model.bars - 1;
  assert.deepEqual(model.panels.basis.read(last).map(({ value, word }) => [value, word]), [["+5.00 points", "above the index"], ["+0.27%", undefined]]);
  assert.deepEqual(model.panels.zscore.read(last).map(({ value, word }) => [value, word]), [["–", "the basis did not move"]]);
  assert.deepEqual(model.panels.calendar_spread.read(last).map(({ value, word }) => [value, word]), [["−3.00 points", "VN30F2M is below"]]);
  assert.equal(model.timeAt(last), "21 Dec 10:42");
  assert.equal(P.panelsOf(figuresOf({ interval: "1h" }), "1h").noteAt(P.panelsOf(figuresOf({ interval: "1h" }), "1h").bars - 1), "Bar not finished");
});

test("the candle of the first bar of a new contract has no change against the old one", () => {
  const model = P.panelsOf(figuresOf({ front: series(["2026-12-17", "2026-12-18"], MORNING, 1850) }, "2026-12-18 10:42:24"), "1m");
  const labels = (n) => model.panels.candles.read(n).map((item) => item.label);
  assert.ok(labels(1).includes("Change"));
  assert.ok(!labels(MORNING.length).includes("Change"));
  assert.equal(model.noteAt(MORNING.length), "Roll 18 Dec");
});

// ---- the states of the page ----

const SOURCES = { [FRONT]: { dataset: DATASET }, [NEXT]: { dataset: DATASET }, [INDEX]: { dataset: DATASET } };
const headOf = (figures, now, state = {}) => P.headOf({ state: { phase: "ready", refusal: null, sources: SOURCES, ...state }, figures, now: at(now) });

test("the states of the page, word for word", () => {
  const until = (clock) => ({ front: series(SESSIONS, clocks("08:46", "14:30").filter((c) => c <= "11:30" || c >= "13:01").filter((c) => c <= clock), 1850) });
  const head = (last, now) => headOf(figuresOf(until(last), now), now);

  assert.equal(headOf(null, NOW, { phase: "reading" }).chip.label, "Reading the bars.");
  const live = head("10:42", "2026-12-21 10:42:24");
  assert.deepEqual([live.chip.label, live.beside, live.follow, live.notice], ["Live, last bar 10:42", "24 s ago", undefined, null]);

  const stopped = head("10:31", "2026-12-21 10:42:24");
  assert.deepEqual([stopped.chip.label, stopped.beside], ["Stopped", "11 min ago"]);
  assert.deepEqual(stopped.follow, { text: "No new bars since 10:31. To keep the data current:", command: "vth data follow vn30-basis-1m" });

  const auction = head("14:30", "2026-12-21 14:36:10");
  assert.deepEqual([auction.chip.label, auction.beside], ["Closing auction", "Last bar 14:30, 6 min ago"]);

  assert.equal(head("14:30", "2026-12-21 15:20").chip.label, "Closed. Last bar 14:30, Mon 21 Dec");
  assert.equal(head("11:30", "2026-12-21 12:10").chip.label, "Closed. Last bar 11:30, Mon 21 Dec");
  assert.equal(head("14:30", "2026-12-26 10:00").beside, "4 days ago");
});

test("with no bar today the page says so with the day of the last bar, and never calls it live", () => {
  const holiday = headOf(figuresOf({}, "2026-12-22 10:42:24"), "2026-12-22 10:42:24");
  assert.deepEqual([holiday.chip.label, holiday.beside], ["Last bar 10:42, Mon 21 Dec", "24 h ago"]);
  assert.equal(holiday.notice.title, "No bars today");
  assert.match(holiday.notice.text, /^The last bar is 10:42, Mon 21 Dec\. .* To keep the data current:$/);
  assert.equal(holiday.notice.command, "vth data follow vn30-basis-1m");
  assert.equal(holiday.covers, undefined);
  // The first minutes of the day: nothing is wrong yet.
  const early = headOf(figuresOf({}, "2026-12-22 08:46:10"), "2026-12-22 08:46:10");
  assert.deepEqual([early.chip.label, early.notice], ["Last bar 10:42, Mon 21 Dec", null]);
});

test("nothing to draw: no dataset, no bar, or a refused first read", () => {
  const none = headOf(figuresOf({ front: null, next: null, index: null }), NOW, { sources: {} });
  assert.deepEqual([none.empty.title, none.empty.command, none.covers], ["No VN30F1M bars yet.", "vth plugins install equitysi/vn30-basis-1m", true]);
  const empty = headOf(figuresOf({ front: [], next: [], index: [] }), NOW);
  assert.deepEqual([empty.empty.title, empty.beside, empty.empty.command, empty.covers], ["No VN30F1M bars yet.", "No time yet", "vth data follow vn30-basis-1m", true]);
  const refused = headOf(null, NOW, { phase: "reading", refusal: "market.read is not granted" });
  assert.deepEqual([refused.notice.title, refused.notice.retry, refused.covers], ["vth refused the read: market.read is not granted", true, true]);
  const later = headOf(figuresOf(), NOW, { refusal: "the main does not answer" });
  assert.deepEqual([later.notice.title, later.covers, later.chip.label], ["vth refused the read: the main does not answer", undefined, "Live, last bar 10:42"]);
});

test("the follow command names the dataset the bars are of", () => {
  const own = headOf(figuresOf({ front: [] }), NOW, { sources: { [FRONT]: { dataset: "my-futures" } } });
  assert.equal(own.empty.command, "vth data follow my-futures");
  assert.equal(P.dataLine(SOURCES), "Data: VN30F1M, VN30F2M and VN30 from vth, dataset vn30-basis-1m. Times are Vietnam time.");
  assert.equal(P.dataLine({ [FRONT]: { dataset: "a" }, [INDEX]: { dataset: "b" } }), "Data: VN30F1M and VN30 from vth, datasets a, b. Times are Vietnam time.");
});

test("what the tab of the host says fits its limit, and a page with a refused read still runs", () => {
  assert.deepEqual(P.statusOf(headOf(figuresOf(), NOW)), { state: "running", detail: "Live, last bar 10:42" });
  const long = P.statusOf(headOf(null, NOW, { phase: "reading", refusal: "x".repeat(500) }));
  assert.deepEqual([long.state, long.detail.length], ["running", 200]);
});

test("the age of a bar", () => {
  const [second, minute, hour] = [1000, 60 * 1000, 3600 * 1000];
  const cases = [[-second, "0 s ago"], [24 * second, "24 s ago"], [11 * minute, "11 min ago"], [47 * hour, "47 h ago"], [48 * hour, "2 days ago"]];
  for (const [age, text] of cases) assert.equal(P.ageText(age), text);
});

// ---- the address ----

test("the address keeps the bar size and the window, and leaves the defaults out", () => {
  assert.deepEqual(P.readQuery(""), { interval: "1m", window: 60, wrong: [] });
  assert.deepEqual(P.readQuery("interval=5m&window=240"), { interval: "5m", window: 240, wrong: [] });
  assert.deepEqual(P.readQuery("?interval=1h"), { interval: "1h", window: 60, wrong: [] });
  assert.deepEqual(P.queryOf({ interval: "1m", window: 60 }), {});
  assert.deepEqual(P.queryOf({ interval: "15m", window: 20 }), { interval: "15m", window: "20" });
  assert.equal(P.addressNote(P.readQuery("window=120")), null);
});

test("a wrong value in the address falls back to 1m and 60, and the page says so", () => {
  const note = (text) => P.addressNote(P.readQuery(text));
  assert.deepEqual(P.readQuery("interval=1D&window=50"), { interval: "1m", window: 60, wrong: ["an interval", "a window"] });
  assert.equal(note("interval=1D&window=50"), "Showing 1m bars and a window of 60: the address had an interval and a window the page does not have");
  assert.equal(note("interval=1D&window=20"), "Showing 1m bars and a window of 20: the address had an interval the page does not have");
  assert.equal(note("interval=5m&window=60.0"), "Showing 5m bars and a window of 60: the address had a window the page does not have");
});

test("the window in words", () => {
  assert.deepEqual([20, 60, 120, 240].map(P.windowText), ["20 bars of 1 minute, 20 minutes", "60 bars of 1 minute, 1 hour", "120 bars of 1 minute, 2 hours", "240 bars of 1 minute, 4 hours"]);
});
