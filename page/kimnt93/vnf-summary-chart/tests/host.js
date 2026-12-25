"use strict";
// `window.vth` of host API 1 as vth serves it to a page, over the made-up bars of bars.js, with a clock the test moves. It has what
// matters for the rule VN-R6: a check of the host reads two rows of each symbol, sends those that are newer than the last one it
// sent and forgets the rest, and it never sends a corrected bar again. Used by main.test.js and page.functional.test.js.

const { FRONT, INDEX, NEXT, SESSIONS, TODAY, at, clocks, sessionRows } = require("./bars.js");

const DATASET = "vn30-basis-1m";
/** A bar is in the dataset this long after it ended. */
const DELAY = 20 * 1000;

/** The rows of a whole session: those of bars.js, and for today the same rule up to the auction. */
function wholeSession(date) {
  const rows = sessionRows(date);
  if (date !== TODAY) return rows;
  const rest = [...clocks("10:43", "11:30"), ...clocks("13:01", "14:30"), "14:45"];
  return rows.concat(rest.map((clock) => ({ clock, front: 1851.7, next: 1848.7, index: 1845.2, volume: 1260 })));
}

/** Every row of the market, by symbol: `{end, close, volume}` with a future stored as the value of one contract in VND. */
function marketRows(sessions) {
  const out = { [FRONT]: [], [NEXT]: [], [INDEX]: [] };
  for (const date of sessions) {
    for (const row of wholeSession(date)) {
      const end = at(`${date} ${row.clock}`);
      if (row.front !== null) out[FRONT].push({ end, close: Math.round(row.front * 100) * 1000, volume: row.volume });
      if (row.next !== null) out[NEXT].push({ end, close: Math.round(row.next * 100) * 1000, volume: 10 });
      if (row.index !== null) out[INDEX].push({ end, close: row.index, volume: 0 });
    }
  }
  return out;
}

const iso = (ms) => new Date(ms).toISOString().replace(".000Z", "Z");

/** `now`: the time to start at. `without`: symbols no dataset has. `sessions`: the dates that have bars. `datasets` replaces the list
 * of datasets. Set `refusal` to a reason and every read is refused. */
function liveHost({ now, without = [], sessions = SESSIONS, datasets }) {
  const rows = marketRows(sessions);
  const symbols = [FRONT, NEXT, INDEX].filter((symbol) => !without.includes(symbol));
  const subscriptions = [];
  const callbacks = { theme: [], retry: [] };
  const host = { now, refusal: null, calls: [], status: [], queries: [], rows };
  const known = (symbol) => rows[symbol].filter((row) => row.end + DELAY <= host.now);
  const answer = (name, query, result) => {
    // As the real host does, it gets a copy of what the page sent.
    host.calls.push(structuredClone({ name, ...query }));
    if (host.refusal !== null) return Promise.reject(Object.assign(new Error(host.refusal), { code: "PERMISSION" }));
    return Promise.resolve(result());
  };

  host.vth = {
    hello: async () => ({ host_api: 1, theme: "dark", owner: "kimnt93", name: "vnf-summary-chart", version: "2.0.0" }),
    market: {
      datasets: () => answer("datasets", {}, () => datasets || (symbols.length > 0 ? [{ id: DATASET, source: "composite", market: "multi", interval: "1m", symbols }] : [])),
      history: (query) =>
        answer("history", query, () => {
          const [from, to] = [query.start ? Date.parse(query.start) : -Infinity, query.end ? Date.parse(query.end) : Infinity];
          const found = query.symbols.flatMap((symbol) => known(symbol).filter((row) => row.end >= from && row.end <= to).map((row) => ({ symbol, ...row }))).slice(-query.limit);
          const price = found.map((row) => row.close);
          return { datetime: found.map((row) => iso(row.end)), symbol: found.map((row) => row.symbol), open: price, high: price, low: price, close: price, volume: found.map((row) => row.volume) };
        }),
      subscribe: (query, callback) =>
        answer("subscribe", query, () => {
          const sent = new Map(query.symbols.map((symbol) => [symbol, known(symbol).reduce((last, row) => Math.max(last, row.end), 0)]));
          subscriptions.push({ sent, callback });
          return `s${subscriptions.length}`;
        }),
    },
    ui: {
      setStatus: async (status) => (host.status.push(structuredClone(status)), null),
      setQuery: async (params) => (host.queries.push(structuredClone(params)), null),
      onTheme: (callback) => callbacks.theme.push(callback),
      onRetry: (callback) => callbacks.retry.push(callback),
    },
  };
  /** One check of the host: the two newest rows of each symbol, and an event for each that is new. */
  host.check = () => {
    for (const { sent, callback } of subscriptions) {
      for (const [symbol, last] of sent) {
        for (const row of known(symbol).slice(-2)) {
          if (row.end <= last) continue;
          sent.set(symbol, row.end);
          callback({ symbol, interval: "1m", end: iso(row.end), open: row.close, high: row.close, low: row.close, close: row.close, volume: row.volume });
        }
      }
    }
  };
  host.theme = (name) => callbacks.theme.forEach((callback) => callback(name));
  host.retry = () => callbacks.retry.forEach((callback) => callback());
  host.reads = (symbol) => host.calls.filter((call) => call.name === "history" && call.symbols[0] === symbol);
  return host;
}

module.exports = { DATASET, liveHost };
