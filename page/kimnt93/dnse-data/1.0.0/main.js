"use strict";
// DNSE data: an explorer of the datasets of the core's `dnse` source (coverage, last bar, feed state) and a candle chart
// with the volume of one symbol, live from the source's bars. It reads through the host only (vth.hello, vth.market.*,
// vth.ui.*); the manifest's `connect` is empty, so the page's policy blocks every request and nothing leaves the machine.
// The top half is the model (pure, and the controller over a `vth` object), tested with `node --test`; the bottom half
// draws it in the host's frame.

const Chart = typeof module !== "undefined" ? require("./chart.js") : window.DnseChart;

/** Bars read per symbol: the host's most. Coverage and the bar count are of these. */
const READ_LIMIT = 5000;
/** Candles drawn at most: the newest. */
const DRAWN = 400;
/** A 1-minute dataset with fewer bars than this says where its history starts. */
const THIN_UNDER = 600;
const KINDS = ["stock", "index", "future"];
const KIND_LABEL = { stock: "Stock", index: "Index", future: "Future" };
const KIND_CHIP = { stock: "Stocks", index: "Indices", future: "Futures" };
const KIND_ORDER = ["future", "index", "stock"];
const DEFAULT_SYMBOL = "VN30F1M";
const DEFAULT_INTERVAL = "5m";
const SYMBOL = /^[A-Z0-9][A-Z0-9.^-]{0,39}$/;
const INDEX = /^(VNINDEX|VN30|VN100|VNMID|VNSML|VNALL|VNXALL|VNX50|HNX30|HNXINDEX|UPCOMINDEX|HNXUPCOMINDEX)$|INDEX$/;
const FUTURE = /^[A-Z0-9]+F(\d[MQ]|\d{4})$/;
/** The commands that download DNSE datasets, shown when there is none. */
const DOWNLOADS = [
  ["VN30 futures", "vth data download --id dnse-futures-1m -s dnse -m futures --symbols VN30F1M,VN30F2M --interval 1m"],
  ["Indices", "vth data download --id dnse-index-1m -s dnse -m index --symbols VN30,VNINDEX --interval 1m"],
  ["HOSE stocks", "vth data download --id dnse-hose-1m -s dnse -m hose --symbols FPT,HPG,VNM --interval 1m"],
];

/** The kind of a symbol of a `dnse` dataset: by its name first (a panel dataset mixes markets), then by the market. */
function kindOf(symbol, market) {
  if (FUTURE.test(symbol)) return "future";
  if (INDEX.test(symbol)) return "index";
  const m = String(market || "").toLowerCase();
  if (m === "futures" || m === "future") return "future";
  if (m === "index") return "index";
  return "stock";
}

/** One row per symbol of the `dnse` datasets, from `vth.market.datasets()`: a symbol in a 1-minute and a daily dataset
 * is read from the 1-minute one, which makes every interval. Sorted futures, indices, stocks, then by symbol. */
function rowsOf(datasets) {
  const found = new Map();
  for (const dataset of Array.isArray(datasets) ? datasets : []) {
    if (String(dataset.source || "").toLowerCase() !== "dnse") continue;
    if (dataset.interval !== "1m" && dataset.interval !== "1d") continue;
    for (const symbol of dataset.symbols || []) {
      const had = found.get(symbol);
      if (had && !(had.base === "1d" && dataset.interval === "1m")) continue;
      found.set(symbol, { symbol, kind: kindOf(symbol, dataset.market), dataset: dataset.id, base: dataset.interval, scale: null, first: null, last: null, count: null });
    }
  }
  return [...found.values()].sort((a, b) => KIND_ORDER.indexOf(a.kind) - KIND_ORDER.indexOf(b.kind) || a.symbol.localeCompare(b.symbol));
}

/** The view of the address: `symbol`, `interval` and `kind`. A part that is missing is the default and says nothing; a
 * part that is there and wrong is the default too, and `wrong` names it. */
function readQuery(text) {
  const params = new URLSearchParams(String(text || "").replace(/^\?/, ""));
  const wrong = [];
  const symbolText = (params.get("symbol") || "").trim().toUpperCase();
  const intervalText = (params.get("interval") || "").trim();
  const kindText = (params.get("kind") || "").trim();
  let symbol = DEFAULT_SYMBOL;
  if (symbolText !== "") {
    if (SYMBOL.test(symbolText)) symbol = symbolText;
    else wrong.push("symbol");
  }
  let interval = DEFAULT_INTERVAL;
  if (intervalText !== "") {
    if (Chart.INTERVALS.includes(intervalText)) interval = intervalText;
    else wrong.push("interval");
  }
  let kind = null;
  if (kindText !== "") {
    if (KINDS.includes(kindText)) kind = kindText;
    else wrong.push("kind");
  }
  return { query: { symbol, interval, kind }, wrong };
}

/** The query the plugin writes for its view: the defaults are left out. */
function queryRecord(query) {
  const out = {};
  if (query.symbol !== DEFAULT_SYMBOL) out.symbol = query.symbol;
  if (query.interval !== DEFAULT_INTERVAL) out.interval = query.interval;
  if (query.kind) out.kind = query.kind;
  return out;
}

/** The feed of a row at `now`: `closed` outside the session, `live` when its last bar is recent, `stale` when not, and
 * `none` before a bar was read. */
function feedOf(row, now) {
  if (row.last === null) return { state: "none", text: "Not read yet" };
  if (!Chart.sessionOpen(now)) return { state: "closed", text: "Closed" };
  const age = (now - row.last) / 1000;
  const fresh = row.base === "1m" ? 180 : 2 * 86400;
  return age <= fresh ? { state: "live", text: "Live" } : { state: "stale", text: Chart.ago(age) };
}

const isThin = (row) => row.base === "1m" && row.count !== null && row.count < THIN_UNDER;

/** The pointed bar's read-out: time, prices, volume and the change from the bar before. */
function readout(bars, index) {
  const bar = bars[index];
  if (!bar) return null;
  const before = bars[index - 1];
  const change = before && before.close !== 0 ? (bar.close - before.close) / before.close : null;
  return {
    time: Chart.dateTimeOf(bar.end),
    open: Chart.price(bar.open),
    high: Chart.price(bar.high),
    low: Chart.price(bar.low),
    close: Chart.price(bar.close),
    volume: Chart.volume(bar.volume),
    change: change === null ? null : Chart.percent(change),
    rising: change === null ? null : change >= 0,
  };
}

/** The controller: it reads through `vth`, keeps the state and calls `view.render(state)` after every change.
 * `options.query` is the address's query; `options.now` the clock. */
function createExplorer(vth, view, options) {
  const now = (options && options.now) || Date.now;
  const read = readQuery(options && options.query);
  const state = {
    phase: "loading",
    error: null,
    rows: [],
    query: read.query,
    wrong: read.wrong,
    raw: new Map(),
    series: null,
    busy: false,
    point: -1,
    now: now(),
  };
  const subscriptions = [];
  let serial = 0;
  const render = () => {
    state.now = now();
    view.render(state);
  };
  const say = (kind, detail) => vth.ui.setStatus({ state: kind, detail: String(detail).slice(0, 200) }).catch(() => {});
  const rowOf = (symbol) => state.rows.find((row) => row.symbol === symbol);

  const cover = (row, bars) => {
    row.first = bars.length > 0 ? bars[0].end : null;
    row.last = bars.length > 0 ? bars[bars.length - 1].end : null;
    row.count = bars.length;
  };

  /** The bars of `row` in index points for a future the core stored in VND per contract; the scale is read once. */
  const inPoints = (row, bars) => {
    if (row.scale === null && bars.length > 0) row.scale = Chart.pointsScale(row.kind, bars);
    return Chart.scaled(bars, row.scale || 1);
  };

  const remake = () => {
    const row = rowOf(state.query.symbol);
    const bars = row ? state.raw.get(row.symbol) : undefined;
    state.series = row && bars ? Chart.resample(bars, state.query.interval, row.base) : null;
  };

  const writeQuery = () => vth.ui.setQuery(queryRecord(state.query)).catch(() => {});

  const charted = () => {
    const row = rowOf(state.query.symbol);
    const series = state.series;
    if (!row || !series || series.length === 0) return `No bars for ${state.query.symbol}`;
    return `${row.symbol} ${state.query.interval}, last bar ${Chart.minuteOf(series[series.length - 1].end)} (Vietnam time)`;
  };

  async function loadSymbol(symbol) {
    const row = rowOf(symbol);
    if (!row) return;
    const mine = ++serial;
    state.busy = true;
    render();
    const history = await vth.market.history({ dataset: row.dataset, symbols: [symbol], limit: READ_LIMIT });
    if (mine !== serial) return;
    const bars = inPoints(row, Chart.barsOf(history, symbol));
    state.raw.set(symbol, bars);
    cover(row, bars);
    state.busy = false;
    state.point = -1;
    remake();
    render();
    say("running", charted());
  }

  async function coverRest() {
    for (const row of state.rows) {
      if (state.raw.has(row.symbol)) continue;
      const history = await vth.market.history({ dataset: row.dataset, symbols: [row.symbol], limit: READ_LIMIT });
      const bars = inPoints(row, Chart.barsOf(history, row.symbol));
      if (!state.raw.has(row.symbol)) {
        state.raw.set(row.symbol, bars);
        cover(row, bars);
      }
      render();
    }
  }

  function onBar(event) {
    const bar = Chart.barOfEvent(event);
    const row = bar && rowOf(event.symbol);
    if (!row) return;
    const bars = Chart.upsert(state.raw.get(row.symbol) || [], inPoints(row, [bar])[0], READ_LIMIT);
    state.raw.set(row.symbol, bars);
    cover(row, bars);
    if (row.symbol === state.query.symbol) remake();
    render();
  }

  async function follow() {
    const datasets = [...new Set(state.rows.map((row) => row.dataset))];
    for (const dataset of datasets.slice(0, 8)) {
      const symbols = state.rows.filter((row) => row.dataset === dataset).map((row) => row.symbol);
      subscriptions.push(await vth.market.subscribe({ dataset, symbols }, onBar));
    }
  }

  function fail(error) {
    state.phase = "error";
    state.busy = false;
    state.error = error && error.message ? error.message : String(error);
    render();
    say("disconnected", `The host refused a read: ${state.error}`);
  }

  async function start() {
    state.phase = "loading";
    state.error = null;
    render();
    try {
      const rows = rowsOf(await vth.market.datasets());
      state.rows = rows;
      if (rows.length === 0) {
        state.phase = "empty";
        render();
        say("disconnected", "No DNSE dataset yet: download one with vth data download -s dnse.");
        return;
      }
      if (!rowOf(state.query.symbol)) {
        if (state.query.symbol !== DEFAULT_SYMBOL || state.wrong.length > 0) state.wrong.push("symbol");
        state.query.symbol = (rows.find((row) => row.kind === "future") || rows[0]).symbol;
      }
      const row = rowOf(state.query.symbol);
      if (!Chart.intervalsFor(row.base).includes(state.query.interval)) state.query.interval = Chart.intervalsFor(row.base)[0];
      state.phase = "ready";
      await loadSymbol(state.query.symbol);
      await follow();
      await coverRest();
    } catch (error) {
      fail(error);
    }
  }

  return {
    state,
    start,
    onBar,
    /** Chart another symbol. */
    pickSymbol(symbol) {
      const row = rowOf(symbol);
      if (!row || symbol === state.query.symbol) return Promise.resolve();
      state.query.symbol = symbol;
      if (!Chart.intervalsFor(row.base).includes(state.query.interval)) state.query.interval = Chart.intervalsFor(row.base)[0];
      writeQuery();
      if (state.raw.has(symbol)) {
        state.point = -1;
        remake();
        render();
        say("running", charted());
        return Promise.resolve();
      }
      return loadSymbol(symbol).catch(fail);
    },
    /** Draw the charted symbol at another interval: made from the bars already read. */
    pickInterval(interval) {
      const row = rowOf(state.query.symbol);
      if (!row || !Chart.intervalsFor(row.base).includes(interval)) return;
      state.query.interval = interval;
      state.point = -1;
      writeQuery();
      remake();
      render();
      say("running", charted());
    },
    /** Filter the table by kind; null is every kind. */
    pickKind(kind) {
      state.query.kind = KINDS.includes(kind) ? kind : null;
      writeQuery();
      render();
    },
    /** Point the read-out at a candle (an index of the drawn candles), or -1 for the newest. */
    pointAt(index) {
      state.point = index;
      view.point(state);
    },
    /** The clock moved: the feed states and the ages are counted again. */
    tick: render,
    retry() {
      for (const id of subscriptions.splice(0)) vth.market.unsubscribe(id).catch(() => {});
      serial += 1;
      state.raw.clear();
      return start();
    },
  };
}

// ---- the page ----

function element(tag, attributes, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attributes || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(typeof child === "string" ? document.createTextNode(child) : child);
  }
  return node;
}

function notice(tone, title, ...body) {
  return element("div", { class: `notice ${tone}`, role: tone === "warning" ? "alert" : "status" }, element("strong", { text: title }), ...body.map((text) => element("p", { text })));
}

function chips(label, options, value, onPick, available) {
  const group = element("div", { class: "chips", role: "group", "aria-label": label });
  for (const [key, text] of options) {
    const off = available ? !available.includes(key) : false;
    const button = element("button", { type: "button", class: key === value ? "chip on" : "chip", "aria-pressed": key === value ? "true" : "false", disabled: off, title: off ? "This dataset has daily bars only" : null, text });
    button.addEventListener("click", () => onPick(key));
    group.append(button);
  }
  return group;
}

function createPage(root, app) {
  const notes = element("div", { class: "notes" });
  const symbolSelect = element("select", { id: "symbol", "aria-label": "Symbol" });
  const intervalBox = element("div");
  const kindBox = element("div");
  const countText = element("span", { class: "muted" });
  const tbody = element("tbody");
  const table = element(
    "table",
    { class: "grid", "aria-label": "DNSE datasets" },
    element("thead", {}, element("tr", {}, element("th", { text: "Symbol" }), element("th", { text: "Kind" }), element("th", { class: "num", text: "Bars" }), element("th", { text: "Feed" }))),
    tbody,
  );
  const head = element("div", { class: "chart-head" });
  const readoutLine = element("div", { class: "readout", "aria-live": "polite" });
  const thinBox = element("div");
  const canvas = element("canvas", { class: "candles", tabindex: "0", role: "img" });
  const chartEmpty = element("div", { class: "chart-empty", hidden: true });
  const legend = element("p", { class: "muted small", text: "Hollow candle: closed at or above its open. Filled: closed below it. Bars under it: volume. Times are Vietnam time (UTC+7)." });
  const body = element(
    "div",
    { class: "body" },
    notes,
    element("div", { class: "toolbar" }, element("label", { class: "pick" }, "Symbol ", symbolSelect), intervalBox),
    element(
      "div",
      { class: "columns" },
      element("section", { class: "list" }, element("div", { class: "list-head" }, kindBox, countText), element("div", { class: "scroll" }, table), element("p", { class: "muted small", text: `Coverage and bars: the newest ${Chart.count(READ_LIMIT)} bars of each symbol at most.` })),
      element("section", { class: "chart" }, head, readoutLine, thinBox, canvas, chartEmpty, legend),
    ),
    element("p", { class: "muted small foot", text: "Data: OHLCV bars of the dnse source through vth, in Vietnam time (UTC+7). VN30 futures are shown in index points (a dataset that stores them in VND per contract is divided by 100,000). Order book: the touch only (best bid and ask, with sizes), which this plugin does not read. Depth is not available." }),
  );
  const empty = element("div", { class: "empty" });
  const loading = element("p", { class: "muted", role: "status", text: "Reading the DNSE datasets." });
  root.replaceChildren(loading, empty, body);
  let optionsKey = "";
  let drawn = [];
  let place = null;

  symbolSelect.addEventListener("change", () => app().pickSymbol(symbolSelect.value));
  canvas.addEventListener("mousemove", (event) => {
    if (!place || drawn.length === 0) return;
    const box = canvas.getBoundingClientRect();
    app().pointAt(place.index(event.clientX - box.left));
  });
  canvas.addEventListener("mouseleave", () => app().pointAt(-1));
  canvas.addEventListener("keydown", (event) => {
    if (drawn.length === 0) return;
    const at = app().state.point < 0 ? drawn.length - 1 : app().state.point;
    if (event.key === "ArrowLeft") app().pointAt(Math.max(0, at - 1));
    else if (event.key === "ArrowRight") app().pointAt(Math.min(drawn.length - 1, at + 1));
    else if (event.key === "Home") app().pointAt(0);
    else if (event.key === "End" || event.key === "Escape") app().pointAt(-1);
    else return;
    event.preventDefault();
  });

  const showReadout = (state) => {
    const index = state.point < 0 ? drawn.length - 1 : state.point;
    const r = readout(drawn, index);
    readoutLine.replaceChildren();
    if (!r) return;
    const pair = (label, value) => element("span", {}, `${label} `, element("b", { text: value }));
    readoutLine.append(element("span", { class: "muted", text: r.time }), pair("Open", r.open), pair("High", r.high), pair("Low", r.low), pair("Close", r.close), pair("Volume", r.volume));
    if (r.change !== null) readoutLine.append(element("span", {}, "Change ", element("b", { class: r.rising ? "up" : "down", text: `${r.rising ? "↑" : "↓"} ${r.change}` })));
    place = Chart.drawCandles(canvas, drawn, state.point);
  };

  const view = {
    render(state) {
      loading.hidden = state.phase !== "loading";
      empty.hidden = state.phase !== "empty" && state.phase !== "error";
      body.hidden = state.phase !== "ready";
      if (state.phase === "error") {
        const retry = element("button", { type: "button", class: "button", text: "Try again" });
        retry.addEventListener("click", () => app().retry());
        empty.replaceChildren(notice("warning", "The host refused a read", state.error, "Nothing is shown until vth answers. Press Try again, or Retry now in the tab."), retry);
        return;
      }
      if (state.phase === "empty") {
        empty.replaceChildren(
          element("h2", { text: "No DNSE dataset yet" }),
          element("p", { class: "muted", text: "The explorer lists the datasets of the DNSE source. Download one in a terminal on this machine, or with the Datasets page, and it appears here." }),
          ...DOWNLOADS.map(([label, command]) => element("div", { class: "command" }, element("span", { class: "muted", text: label }), element("code", { text: command }))),
          element("p", { class: "muted small", text: "Or install the dataset recipe equitysi/vn30-basis-1m (futures and the VN30 index). Select a command to copy it." }),
        );
        return;
      }
      if (state.phase !== "ready") return;
      const { query } = state;
      const row = state.rows.find((r) => r.symbol === query.symbol);
      const key = state.rows.map((r) => r.symbol).join(",");
      if (key !== optionsKey) {
        optionsKey = key;
        symbolSelect.replaceChildren(
          ...KIND_ORDER.filter((kind) => state.rows.some((r) => r.kind === kind)).map((kind) =>
            element("optgroup", { label: KIND_CHIP[kind] }, ...state.rows.filter((r) => r.kind === kind).map((r) => element("option", { value: r.symbol, text: r.symbol }))),
          ),
        );
      }
      symbolSelect.value = query.symbol;
      intervalBox.replaceChildren(chips("Interval", Chart.INTERVALS.map((i) => [i, i]), query.interval, (i) => app().pickInterval(i), row ? Chart.intervalsFor(row.base) : []));
      const kinds = KINDS.filter((kind) => state.rows.some((r) => r.kind === kind));
      kindBox.replaceChildren(chips("Kind", [["", "All"], ...kinds.map((kind) => [kind, KIND_CHIP[kind]])], query.kind || "", (k) => app().pickKind(k || null)));
      const shown = state.rows.filter((r) => query.kind === null || r.kind === query.kind);
      countText.textContent = `${shown.length} ${shown.length === 1 ? "dataset" : "datasets"}`;
      tbody.replaceChildren(
        ...shown.map((r) => {
          const feed = feedOf(r, state.now);
          const pick = element("button", { type: "button", class: "link", text: r.symbol, "aria-label": `Chart ${r.symbol}` });
          pick.addEventListener("click", () => app().pickSymbol(r.symbol));
          return element(
            "tr",
            { class: r.symbol === query.symbol ? "on" : null },
            element(
              "td",
              {},
              element("div", { class: "sym" }, pick, r.symbol === query.symbol ? element("span", { class: "badge", text: "Charted" }) : null),
              element("div", { class: "muted small", text: r.first === null ? `${r.base} bars, ${r.dataset}` : `${Chart.shortOf(r.first)} – ${Chart.shortOf(r.last)} · ${r.base}` }),
            ),
            element("td", { text: KIND_LABEL[r.kind] }),
            element("td", { class: "num", text: r.count === null ? "…" : Chart.count(r.count) }),
            element("td", {}, element("span", { class: `feed ${feed.state}`, text: feed.text })),
          );
        }),
      );
      const stale = state.rows.filter((r) => feedOf(r, state.now).state === "stale");
      const lines = [];
      if (state.wrong.length > 0) {
        lines.push(notice("info", `Showing ${query.symbol} at ${query.interval}: the address had ${state.wrong.map((w) => (w === "symbol" ? "a symbol no DNSE dataset has" : w === "interval" ? "an interval the plugin does not have" : "a kind it does not have")).join(" and ")}.`, "Change the symbol or the interval to write them into the address."));
      }
      if (stale.length > 0) {
        lines.push(notice("warning", stale.length === state.rows.length ? "The DNSE feed is not sending" : "A dataset has not been updated for a while", ...stale.slice(0, 3).map((r) => `${r.symbol}: ${feedOf(r, state.now).text}, last bar ${Chart.dateTimeOf(r.last)}.`), "The bars keep what they had; a live dataset follows the feed while the exchange trades."));
      }
      notes.replaceChildren(...lines);
      head.replaceChildren();
      thinBox.replaceChildren();
      const series = state.series || [];
      drawn = series.slice(-DRAWN);
      if (state.busy) {
        canvas.hidden = true;
        chartEmpty.hidden = false;
        chartEmpty.replaceChildren(element("p", { class: "muted", role: "status", text: `Reading the bars of ${query.symbol}.` }));
        readoutLine.replaceChildren();
        return;
      }
      if (drawn.length === 0) {
        canvas.hidden = true;
        chartEmpty.hidden = false;
        chartEmpty.replaceChildren(element("h3", { text: `No bars for ${query.symbol} in the DNSE source` }), element("p", { class: "muted", text: "Pick another symbol, or download a dataset that has it." }));
        readoutLine.replaceChildren();
        return;
      }
      canvas.hidden = false;
      chartEmpty.hidden = true;
      const last = drawn[drawn.length - 1];
      const feed = row ? feedOf(row, state.now) : { state: "none", text: "" };
      head.append(
        element("strong", { class: "big-sym", text: query.symbol }),
        element("span", { class: "big", text: Chart.price(last.close) }),
        element("span", { class: "muted", text: row ? KIND_LABEL[row.kind] : "" }),
        element("span", { class: `feed ${feed.state}`, text: feed.state === "live" ? "Live" : feed.state === "closed" ? "Closed" : feed.state === "stale" ? "Not live" : "" }),
        element("span", { class: "muted small", text: feed.state === "closed" ? `Closed, last bar ${Chart.dateTimeOf(last.end)}` : `Last bar ${Chart.minuteOf(last.end)}${feed.state === "live" && query.interval !== "1m" ? ", forming" : ""}` }),
      );
      if (row && isThin(row)) thinBox.append(notice("info", `History of ${row.symbol} starts at ${Chart.dateTimeOf(row.first)}: ${row.count} 1-minute bars.`, "The chart draws what the source has. A longer range needs a download of more history."));
      canvas.setAttribute("aria-label", `${query.symbol} ${query.interval} candles with volume: ${drawn.length} bars from ${Chart.dateTimeOf(drawn[0].end)} to ${Chart.dateTimeOf(last.end)}. Arrow keys move the read-out.`);
      showReadout(state);
    },
    point(state) {
      showReadout(state);
    },
  };
  // A new width redraws the chart on the next frame, never inside the observer (which would loop).
  let width = 0;
  let queued = false;
  if (typeof ResizeObserver !== "undefined") {
    new ResizeObserver((entries) => {
      const now = Math.round(entries[0].contentRect.width);
      if (now === width || queued) return;
      width = now;
      queued = true;
      requestAnimationFrame(() => {
        queued = false;
        if (drawn.length > 0) showReadout(app().state);
      });
    }).observe(canvas);
  }
  return view;
}

function startPage() {
  let app = null;
  const view = createPage(document.getElementById("app"), () => app);
  vth
    .hello()
    .then((hello) => {
      document.documentElement.dataset.theme = hello && hello.theme === "dark" ? "dark" : "light";
    })
    .catch(() => {});
  vth.ui.onTheme((theme) => {
    document.documentElement.dataset.theme = theme === "dark" ? "dark" : "light";
    if (app) view.render(app.state);
  });
  app = createExplorer(vth, view, { query: window.vthQuery || window.location.search });
  vth.ui.onRetry(() => app.retry());
  setInterval(() => app.tick(), 5000);
  app.start();
}

if (typeof module !== "undefined") module.exports = { createExplorer, feedOf, kindOf, queryRecord, readQuery, readout, rowsOf, isThin, READ_LIMIT };
if (typeof window !== "undefined" && window.vth) startPage();
