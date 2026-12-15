"use strict";
// Market board: a watchlist of every symbol of every dataset on this machine, with the last price, the change against
// the previous bar's close, the last bar's volume and a sparkline of the last closes, updating live. It reads only
// through host API 1 (vth.market.datasets, history and subscribe, permission market.read); the manifest's `connect` is
// empty, so the page's policy lets nothing leave the browser. A streaming dataset moves its rows as bars arrive; a
// polled one moves at its feed's pace. The top half of this file is pure and is tested with `node --test`; the bottom
// half (the page) runs only inside the host's frame.

const SPARK = 30;
const HISTORY_MAX = 5000;
const SYMBOLS_PER_CALL = 160; // 160 symbols x 30 bars stays under the host's 5000 rows of one history read
const SUBSCRIBE_SYMBOLS = 200; // the host takes at most 200 symbols in one subscription
const MAX_SUBSCRIPTIONS = 8; // and at most 8 subscriptions per plugin
const RENDER_MIN_MS = 500;
const SORTS = ["symbol", "change", "volume"];
const UNKNOWN = "unknown";

const isNumber = (value) => typeof value === "number" && Number.isFinite(value);

/** `?sort=change&dataset=x`. A sort the plugin does not have is "symbol" and says so; a dataset is checked later. */
function readView(query) {
  const params = new URLSearchParams(query || "");
  const sort = params.get("sort");
  const dataset = params.get("dataset");
  return {
    sort: sort !== null && SORTS.includes(sort) ? sort : "symbol",
    dataset: dataset === null || dataset === "" ? null : dataset,
    badSort: sort !== null && sort !== "" && !SORTS.includes(sort),
  };
}

/** The address query of a view: the defaults write nothing. */
function viewQuery(view) {
  const out = {};
  if (view.sort !== "symbol") out.sort = view.sort;
  if (view.dataset !== null) out.dataset = view.dataset;
  return out;
}

/** `list` cut into pieces of at most `size`. */
function chunks(list, size) {
  const out = [];
  for (let at = 0; at < list.length; at += size) out.push(list.slice(at, at + size));
  return out;
}

/** The history reads of a dataset: [{symbols, limit}], each within the host's limits. */
function historyCalls(symbols) {
  return chunks(symbols, SYMBOLS_PER_CALL).map((part) => ({ symbols: part, limit: Math.min(HISTORY_MAX, part.length * SPARK) }));
}

/** The subscriptions to open: [{dataset, symbols}], at most `max`, the datasets in their order. `skipped` counts the rest. */
function subscribePlan(datasets, max = MAX_SUBSCRIPTIONS) {
  const all = [];
  for (const dataset of datasets) {
    for (const part of chunks(dataset.symbols || [], SUBSCRIBE_SYMBOLS)) all.push({ dataset: dataset.id, symbols: part });
  }
  return { calls: all.slice(0, max), skipped: all.slice(max).reduce((n, call) => n + call.symbols.length, 0) };
}

const rowId = (dataset, symbol) => `${dataset}\u0000${symbol}`;

/** The bars `{end, close, volume}` of each symbol in a columnar vth.market.history answer, oldest first, at most SPARK. */
function barsBySymbol(columns) {
  const out = new Map();
  const count = columns && Array.isArray(columns.datetime) ? columns.datetime.length : 0;
  for (let i = 0; i < count; i += 1) {
    const symbol = columns.symbol && columns.symbol[i];
    const close = columns.close && columns.close[i];
    const end = columns.datetime[i];
    if (typeof symbol !== "string" || typeof end !== "string" || !Number.isFinite(Date.parse(end)) || !isNumber(close)) continue;
    const volume = columns.volume && isNumber(columns.volume[i]) ? columns.volume[i] : null;
    if (!out.has(symbol)) out.set(symbol, []);
    out.get(symbol).push({ end, close, volume });
  }
  for (const [symbol, bars] of out) out.set(symbol, bars.sort((a, b) => a.end.localeCompare(b.end)).slice(-SPARK));
  return out;
}

/** A bar event of vth.market.subscribe as `{symbol, end, close, volume}`, or null. It takes the flat shape
 *  `{symbol, end, close, volume}` and the nested one `{symbol, bar: {datetime, close, volume}}`. */
function barOf(data) {
  if (!data || typeof data.symbol !== "string") return null;
  const bar = data.bar && typeof data.bar === "object" ? data.bar : data;
  const end = bar.end ?? bar.datetime;
  if (typeof end !== "string" || !isNumber(bar.close)) return null;
  return { symbol: data.symbol, end, close: bar.close, volume: isNumber(bar.volume) ? bar.volume : null };
}

/** Put a bar into a row's bars: the same end replaces the last bar, a later end is appended, an older one is dropped.
 *  Returns the way the last price moved: "up", "down", "same" or null when nothing changed. */
function applyBar(bars, bar) {
  const last = bars[bars.length - 1];
  if (last && bar.end < last.end) return null;
  const before = last ? last.close : null;
  if (last && bar.end === last.end) {
    if (last.close === bar.close && last.volume === bar.volume) return null;
    bars[bars.length - 1] = { end: bar.end, close: bar.close, volume: bar.volume };
  } else {
    bars.push({ end: bar.end, close: bar.close, volume: bar.volume });
    if (bars.length > SPARK) bars.splice(0, bars.length - SPARK);
  }
  if (before === null || bar.close === before) return "same";
  return bar.close > before ? "up" : "down";
}

/** The figures of a row: last close, change against the previous bar's close (a fraction), last volume. */
function figures(bars) {
  const last = bars[bars.length - 1];
  const prev = bars[bars.length - 2];
  return {
    last: last ? last.close : null,
    change: last && prev && prev.close !== 0 ? (last.close - prev.close) / prev.close : null,
    volume: last ? last.volume : null,
  };
}

/** A figure that is missing sorts last whichever way the sort runs. */
function byNumber(a, b) {
  if (a === null || b === null) return a === b ? 0 : a === null ? 1 : -1;
  return b - a;
}

/** The rows `{dataset, symbol, last, change, volume}` sorted by symbol, by change (largest first) or by volume. */
function sortRows(rows, sort) {
  const order = {
    symbol: (a, b) => a.symbol.localeCompare(b.symbol) || a.dataset.localeCompare(b.dataset),
    change: (a, b) => byNumber(a.change, b.change) || a.symbol.localeCompare(b.symbol),
    volume: (a, b) => byNumber(a.volume, b.volume) || a.symbol.localeCompare(b.symbol),
  };
  return [...rows].sort(order[sort] ?? order.symbol);
}

/** A price: a few decimals for a small one, none for a big one. */
function formatPrice(value) {
  if (!isNumber(value)) return UNKNOWN;
  const decimals = Math.abs(value) >= 1000 ? 0 : Math.abs(value) >= 100 ? 1 : Math.abs(value) >= 1 ? 2 : Math.abs(value) >= 0.01 ? 4 : 8;
  return value.toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
}

/** A change with its sign and arrow, so that colour is never the only signal: "▲ +0.87 %". */
function formatChange(value) {
  if (!isNumber(value)) return UNKNOWN;
  const percent = (value * 100).toFixed(2);
  return value > 0 ? `▲ +${percent} %` : value < 0 ? `▼ ${percent} %` : `${percent} %`;
}

function formatVolume(value) {
  return isNumber(value) ? new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(value) : UNKNOWN;
}

/** The `points` of the sparkline of `values` in a `width` x `height` box. */
function sparkPoints(values, width, height) {
  if (values.length === 0) return "";
  const low = Math.min(...values);
  const span = Math.max(...values) - low || 1;
  const step = values.length > 1 ? width / (values.length - 1) : 0;
  return values.map((value, n) => `${(n * step).toFixed(1)},${(height - 1 - ((value - low) / span) * (height - 2)).toFixed(1)}`).join(" ");
}

/** The words of a sparkline: its hover text and its name. */
function sparkText(symbol, closes) {
  if (closes.length === 0) return `${symbol}: no closes yet`;
  return `${symbol}, last ${closes.length} closes: low ${formatPrice(Math.min(...closes))}, high ${formatPrice(Math.max(...closes))}, last ${formatPrice(closes[closes.length - 1])}`;
}

/** Whether a draw may happen now: at most two a second. */
const mayRender = (lastAt, now) => lastAt === null || now - lastAt >= RENDER_MIN_MS;

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    SPARK, SORTS, UNKNOWN, MAX_SUBSCRIPTIONS, readView, viewQuery, chunks, historyCalls, subscribePlan, rowId, barsBySymbol, barOf, applyBar, figures,
    sortRows, formatPrice, formatChange, formatVolume, sparkPoints, sparkText, mayRender,
  };
}

// ---- the page (runs only in the host's frame, where `window.vth` exists) ------------------------------------------

function startPage() {
  const vth = window.vth;
  const $ = (id) => document.getElementById(id);
  const quiet = (promise) => Promise.resolve(promise).catch(() => undefined);
  const view = readView(window.vthQuery);
  const SVG = $("svg-ns").namespaceURI;
  const wrap = $("wrap");
  const state = { datasets: [], rows: new Map(), moved: new Map(), subs: [], run: 0, lastDraw: null, drawTimer: null, live: 0, skipped: 0, updatedAt: null };

  const sortSelect = $("sort");
  const setSelect = $("dataset");
  sortSelect.value = view.sort;
  if (view.badSort) $("note").textContent = "The address had a sort this plugin does not have: sorted by symbol.";

  let lastStatus = "";
  const status = (kind, detail) => {
    $("state").textContent = detail;
    $("state").dataset.state = kind;
    const key = `${kind}|${detail}`;
    if (key === lastStatus) return;
    lastStatus = key;
    quiet(vth.ui.setStatus({ state: kind, detail: String(detail).slice(0, 200) }));
  };
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const showEmpty = (title, text) => {
    const box = el("div", "empty");
    box.append(el("strong", null, title), el("p", null, text));
    $("body").replaceChildren(box);
  };

  const spark = (row, closes) => {
    const box = document.createElementNS(SVG, "svg");
    box.setAttribute("viewBox", "0 0 100 20");
    box.setAttribute("preserveAspectRatio", "none");
    box.setAttribute("class", "spark");
    box.setAttribute("role", "img");
    const words = sparkText(row.symbol, closes);
    box.setAttribute("aria-label", words);
    const title = document.createElementNS(SVG, "title");
    title.textContent = words;
    const line = document.createElementNS(SVG, "polyline");
    line.setAttribute("points", sparkPoints(closes, 100, 20));
    if (closes.length > 1) line.setAttribute("class", closes[closes.length - 1] >= closes[0] ? "up" : "down");
    box.append(title, line);
    return box;
  };

  const draw = () => {
    state.drawTimer = null;
    state.lastDraw = Date.now();
    if (state.datasets.length === 0) return;
    const filter = state.datasets.some((d) => d.id === view.dataset) ? view.dataset : null;
    const rows = [];
    for (const row of state.rows.values()) {
      if (filter === null || row.dataset === filter) rows.push({ ...row, ...figures(row.bars) });
    }
    const tbody = el("tbody");
    const now = Date.now();
    for (const row of sortRows(rows, view.sort)) {
      const tr = el("tr");
      const moved = state.moved.get(rowId(row.dataset, row.symbol));
      if (moved && now - moved.at < 1500) tr.dataset.moved = moved.way;
      const name = el("td", "sym");
      name.append(el("span", "symbol", row.symbol));
      if (filter === null) name.append(el("span", "set", row.dataset));
      const change = el("td", `n num ${row.change > 0 ? "up" : row.change < 0 ? "down" : ""}`, formatChange(row.change));
      const sparkCell = el("td", "spark-cell");
      sparkCell.append(spark(row, row.bars.map((bar) => bar.close)));
      const last = row.bars[row.bars.length - 1];
      tr.title = last ? `${row.symbol} on ${row.dataset}: last bar ends ${last.end}` : `${row.symbol} on ${row.dataset}: no bar yet`;
      tr.append(name, el("td", "n num", formatPrice(row.last)), change, el("td", "n num", formatVolume(row.volume)), sparkCell);
      tbody.append(tr);
    }
    wrap.querySelector("tbody").replaceWith(tbody);
    $("count").textContent = `${rows.length} ${rows.length === 1 ? "symbol" : "symbols"}`;
    if (state.updatedAt) $("updated").textContent = `Last bar ${new Date(state.updatedAt).toLocaleTimeString()}`;
    if (wrap.parentNode !== $("body")) $("body").replaceChildren(wrap);
  };

  // At most two draws a second, however fast the bars come.
  const schedule = () => {
    if (state.drawTimer !== null) return;
    const wait = mayRender(state.lastDraw, Date.now()) ? 0 : RENDER_MIN_MS - (Date.now() - state.lastDraw);
    state.drawTimer = setTimeout(draw, wait);
  };

  const onBar = (dataset) => (data) => {
    const bar = barOf(data);
    if (!bar) return;
    const id = rowId(dataset, bar.symbol);
    const row = state.rows.get(id);
    if (!row) return;
    const way = applyBar(row.bars, bar);
    if (way === null) return;
    state.updatedAt = Date.now();
    if (way !== "same") state.moved.set(id, { way, at: state.updatedAt });
    schedule();
  };

  const stop = async () => {
    const old = state.subs;
    state.subs = [];
    await Promise.all(old.map((id) => quiet(vth.market.unsubscribe(id))));
  };

  const start = async () => {
    const run = ++state.run;
    await stop();
    status("running", "Reading the datasets.");
    let datasets;
    try {
      datasets = await vth.market.datasets();
    } catch (error) {
      if (run !== state.run) return;
      showEmpty("The host refused to list the datasets", `${(error && error.code) || "Error"}: ${(error && error.message) || error}`);
      status("disconnected", "The host refused to list the datasets.");
      return;
    }
    if (run !== state.run) return;
    state.datasets = Array.isArray(datasets) ? datasets.filter((d) => d && typeof d.id === "string" && Array.isArray(d.symbols)) : [];
    setSelect.replaceChildren(new Option("Every dataset", ""));
    for (const dataset of state.datasets) setSelect.append(new Option(`${dataset.id} · ${dataset.interval || "?"}`, dataset.id));
    if (view.dataset !== null && !state.datasets.some((d) => d.id === view.dataset)) {
      $("note").textContent = `The address names the dataset ${view.dataset}, which is not on this machine: showing every dataset.`;
    }
    setSelect.value = state.datasets.some((d) => d.id === view.dataset) ? view.dataset : "";
    if (state.datasets.length === 0) {
      showEmpty("No dataset yet", "The board lists the symbols of every dataset on this machine. Download one (vth data download) and its symbols appear here.");
      status("running", "No dataset yet.");
      return;
    }
    state.rows = new Map();
    for (const dataset of state.datasets) {
      for (const symbol of dataset.symbols) state.rows.set(rowId(dataset.id, symbol), { dataset: dataset.id, symbol, bars: [] });
    }
    draw();
    let failed = 0;
    for (const dataset of state.datasets) {
      for (const call of historyCalls(dataset.symbols)) {
        try {
          const found = barsBySymbol(await vth.market.history({ dataset: dataset.id, symbols: call.symbols, limit: call.limit }));
          if (run !== state.run) return;
          for (const [symbol, bars] of found) {
            const row = state.rows.get(rowId(dataset.id, symbol));
            if (row) row.bars = bars;
          }
          schedule();
        } catch {
          failed += 1;
        }
      }
    }
    const plan = subscribePlan(state.datasets);
    state.skipped = plan.skipped;
    for (const call of plan.calls) {
      try {
        const id = await vth.market.subscribe({ dataset: call.dataset, symbols: call.symbols }, onBar(call.dataset));
        if (run !== state.run) {
          quiet(vth.market.unsubscribe(id));
          return;
        }
        state.subs.push(id);
      } catch {
        failed += 1;
      }
    }
    if (run !== state.run) return;
    const symbols = state.rows.size;
    const live = state.subs.length === plan.calls.length && plan.skipped === 0 ? "live" : `${plan.skipped} not live (the host allows ${MAX_SUBSCRIPTIONS} subscriptions)`;
    $("note").textContent = failed > 0 ? `${failed} ${failed === 1 ? "read" : "reads"} of the host failed; Retry now reads again.` : $("note").textContent;
    status(failed > 0 && state.subs.length === 0 ? "disconnected" : "running", `${symbols} ${symbols === 1 ? "symbol" : "symbols"} in ${state.datasets.length} ${state.datasets.length === 1 ? "dataset" : "datasets"}, ${live}.`);
    schedule();
  };

  sortSelect.addEventListener("change", () => {
    if (!SORTS.includes(sortSelect.value)) return;
    view.sort = sortSelect.value;
    $("note").textContent = "";
    quiet(vth.ui.setQuery(viewQuery(view)));
    schedule();
  });
  setSelect.addEventListener("change", () => {
    view.dataset = setSelect.value === "" ? null : setSelect.value;
    $("note").textContent = "";
    quiet(vth.ui.setQuery(viewQuery(view)));
    schedule();
  });
  vth.ui.onRetry(() => start());
  vth.ui.onTheme((theme) => {
    document.documentElement.dataset.theme = theme === "dark" ? "dark" : "light";
  });

  (async () => {
    try {
      const hello = await vth.hello();
      document.documentElement.dataset.theme = hello && hello.theme === "dark" ? "dark" : "light";
    } catch {
      // keep the browser's own theme
    }
    await start();
  })();
}

if (typeof window !== "undefined" && window.vth) startPage();
