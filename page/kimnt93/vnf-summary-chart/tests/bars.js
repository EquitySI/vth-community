"use strict";
// The bars of the tests, all made up by a rule (no market data), and a host that answers with them in the shape of the
// dataset equitysi/vn30-basis-1m. Used by figures.test.js, figures.functional.test.js and check-page.mjs.

const MINUTE = 60 * 1000;
const FRONT = "VN30F1M";
const NEXT = "VN30F2M";
const INDEX = "VN30";

/** `at("2026-12-18 09:01")`: a Vietnam time in milliseconds. */
const at = (text) => Date.parse(`${text.replace(" ", "T")}${text.length === 16 ? ":00" : ""}+07:00`);
/** A bar whose four prices are its close. */
const bar = (time, close, volume = 1) => ({ end: at(time), open: close, high: close, low: close, close, volume });
/** Bars of one date from `[clock, close, volume]` rows. */
const day = (date, rows) => rows.map(([clock, close, volume]) => bar(`${date} ${clock}`, close, volume));
/** `clocks("09:01", "11:30")`: every minute from the first to the last, both included. */
function clocks(first, last) {
  const of = (text) => Number(text.slice(0, 2)) * 60 + Number(text.slice(3));
  const two = (n) => String(n).padStart(2, "0");
  const out = [];
  for (let n = of(first); n <= of(last); n += 1) out.push(`${two(Math.floor(n / 60))}:${two(n % 60)}`);
  return out;
}

/** Numbers from 0 up to 1, the same ones for the same seed (mulberry32). */
function random(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// ---- 22 sessions over the roll of 17/18 December 2026 ----

/** Wednesday 25 November to Thursday 24 December 2026, Monday to Friday. The last one is "today". */
const SESSIONS = [
  "2026-11-25", "2026-11-26", "2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04",
  "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16",
  "2026-12-17", "2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24",
];
const TODAY = "2026-12-24";
/** 20 seconds after the bar of 10:42 ended. */
const NOW = at(`${TODAY} 10:42:20`);

/** The rows of a session: `{clock, front, next, index, volume}` in points; a symbol without a bar at that minute is null.
 *
 * - VN30F1M: 08:46 to 11:30, 13:01 to 14:30 and the auction at 14:45, 256 bars; today to 10:42. No bar at 10:15 on
 *   23 December and none at 09:30 today.
 * - VN30: from 09:01, 1,845.2 today and 1,840.0 before. No bar at 10:30 today.
 * - VN30F2M: only at even minutes.
 * - The basis is 6.5 at an even minute and 5.5 at an odd one, 20 more before the roll, 7.2 at the last minute.
 * - The volume of a minute is 1,260 today; before, 800 and 1,000 in turn, from 800 on 26 November. */
function sessionRows(date) {
  const n = SESSIONS.indexOf(date);
  const today = date === TODAY;
  const all = today ? clocks("08:46", "10:42") : [...clocks("08:46", "11:30"), ...clocks("13:01", "14:30"), "14:45"];
  return all.map((clock) => {
    const even = Number(clock.slice(3)) % 2 === 0;
    const last = today && clock === "10:42";
    const index = today ? 1845.2 : 1840;
    let front = index + (last ? 7.2 : even ? 6.5 : 5.5) + (date <= "2026-12-17" ? 20 : 0);
    if (date === "2026-12-23" && clock === "14:45") front = 1846.1;
    const gap = (date === "2026-12-23" && clock === "10:15") || (today && clock === "09:30");
    return {
      clock,
      front: gap ? null : front,
      next: even ? front - (last ? 2.7 : 3) : null,
      index: clock <= "09:00" || (today && clock === "10:30") ? null : index,
      volume: today ? 1260 : n % 2 === 1 ? 800 : 1000,
    };
  });
}

/** The rows of the dataset, by symbol and time. A future is stored as the value of one contract in VND. */
function datasetRows() {
  const rows = [];
  for (const symbol of [FRONT, NEXT, INDEX]) {
    for (const date of SESSIONS) {
      for (const row of sessionRows(date)) {
        const close = { [FRONT]: row.front, [NEXT]: row.next, [INDEX]: row.index }[symbol];
        if (close === null) continue;
        const stored = symbol === INDEX ? Number(close.toFixed(2)) : Math.round(close * 100) * 1000;
        rows.push({ symbol, end: at(`${date} ${row.clock}`), close: stored, volume: symbol === INDEX ? 0 : row.volume });
      }
    }
  }
  return rows;
}

const refuse = (code, message) => Promise.reject(Object.assign(new Error(message), { code }));

/** `window.vth` of host API 1 over the dataset, without the symbols of `without`: at most 5,000 rows for each answer, the
 * newest ones, with a bar at `end` included. `calls` lists the reads. */
function fakeHost(options = {}) {
  const symbols = [FRONT, NEXT, INDEX].filter((symbol) => !(options.without || []).includes(symbol));
  const rows = datasetRows();
  const calls = [];
  const status = [];
  const vth = {
    hello: async () => ({ host_api: 1, theme: "light", owner: "kimnt93", name: "figures-check", version: "1.0.0" }),
    market: {
      datasets: async () => {
        calls.push({ method: "market.datasets" });
        return [{ id: "vn30-basis-1m", source: "dnse", market: "futures", interval: "1m", symbols }];
      },
      history: (q) => {
        calls.push({ method: "market.history", ...q });
        if (q.dataset !== "vn30-basis-1m") return refuse("NOT_FOUND", "no such dataset");
        if (!(q.limit >= 1 && q.limit <= 5000) || !q.symbols.every((symbol) => symbols.includes(symbol))) return refuse("INVALID", "not a read of this dataset");
        const until = q.end === undefined ? Infinity : Date.parse(q.end);
        const found = rows.filter((row) => q.symbols.includes(row.symbol) && row.end <= until).slice(-q.limit);
        const column = (value) => found.map(value);
        const price = column((row) => row.close);
        return Promise.resolve({
          datetime: column((row) => new Date(row.end).toISOString().replace(".000Z", "Z")),
          symbol: column((row) => row.symbol),
          open: price,
          high: price,
          low: price,
          close: price,
          volume: column((row) => row.volume),
        });
      },
    },
    ui: { setStatus: async (state) => (status.push(state), null) },
  };
  return { vth, calls, status };
}

/** What a page does before `figuresOf`: the datasets, one read for each symbol and a second one for VN30F1M, in points. The
 * page of check-page.mjs holds this same function as text, so it names nothing but its two arguments. */
async function readBars(vth, figures) {
  const sources = figures.sourcesOf(await vth.market.datasets());
  const read = async (symbol, end) => {
    const query = { dataset: sources[symbol].dataset, symbols: [symbol], limit: figures.READ_ROWS };
    return figures.barsOf(await vth.market.history(end === undefined ? query : { ...query, end }), symbol);
  };
  const out = { front: null, next: null, index: null };
  for (const [name, symbol] of [["front", figures.FRONT], ["next", figures.NEXT], ["index", figures.INDEX]]) {
    if (!sources[symbol]) continue;
    let bars = await read(symbol);
    if (name === "front" && bars.length === figures.READ_ROWS) {
      const older = await read(symbol, new Date(bars[0].end).toISOString());
      bars = older.filter((bar) => bar.end < bars[0].end).concat(bars);
    }
    out[name] = figures.scaled(bars, figures.pointsScale(name === "index" ? "index" : "future", bars));
  }
  return out;
}

/** The figures of now as text, each with the decimals of the worked example, or its reason. */
function shown(result) {
  const text = (name, decimals) => (result[name] === null ? result.reasons[name].reason : result[name].toFixed(decimals));
  return {
    last: text("last", 2),
    change: text("change", 2),
    change_pct: text("change_pct", 2),
    basis: text("basis", 2),
    premium: text("premium", 2),
    zscore: text("zscore", 2),
    calendar_spread: text("calendar_spread", 2),
    volume_today: text("volume_today", 0),
    volume_ratio: text("volume_ratio", 2),
    state: result.state,
  };
}

/** The figures of now of the dataset above at NOW; figures.functional.test.js works them out. */
const EXPECTED = {
  last: "1852.40",
  change: "6.30",
  change_pct: "0.34",
  basis: "7.20",
  premium: "0.39",
  zscore: "2.27",
  calendar_spread: "-2.70",
  volume_today: "146160",
  volume_ratio: "1.39",
  state: "live",
};

module.exports = { EXPECTED, FRONT, INDEX, MINUTE, NEXT, NOW, SESSIONS, TODAY, at, bar, clocks, day, fakeHost, random, readBars, sessionRows, shown };
