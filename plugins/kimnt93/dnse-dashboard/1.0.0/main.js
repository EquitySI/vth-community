"use strict";
// DNSE dashboard: one dense page over the VN30 futures. A candle chart of VN30F1M with its volume; the basis (VN30F1M
// close minus the VN30 index close, in points, and the premium in percent of the index); the calendar spread (VN30F2M
// minus VN30F1M); the touch (best bid and ask with sizes) of the two contracts; and a compact strip of a connected DNSE
// account (positions and open orders). The basis and the spread are drawn only at the times both series have a bar.
// It reads through the host only (vth.hello, vth.market.*, vth.broker.* of host API 3, vth.ui.*) and has no call that
// places, changes or removes anything. The manifest's `connect` is empty, so nothing leaves the machine. The top half is
// the model (pure, and the controller over a `vth` object), tested with `node --test`; the bottom half draws it.

const Chart = typeof module !== "undefined" ? require("./chart.js") : window.DnseChart;

const FRONT = "VN30F1M";
const NEXT = "VN30F2M";
const INDEX = "VN30";
const NEEDED = [FRONT, NEXT, INDEX];
const READ_LIMIT = 5000;
const DRAWN = 400;
const DEFAULT_INTERVAL = "1m";
const CALL_GAP_MS = 1100;
const EVERY_MS = 2000;
const SILENT_MS = 3 * EVERY_MS + 2000;
const DNSE = /^dnse(-|$)/;
/** The commands that download what the dashboard needs, shown when a series is missing. */
const COMMANDS = {
  recipe: "vth plugins install equitysi/vn30-basis-1m",
  futures: "vth data download --id dnse-futures-1m -s dnse -m futures --symbols VN30F1M,VN30F2M --interval 1m",
  index: "vth data download --id dnse-index-1m -s dnse -m index --symbols VN30 --interval 1m",
};

// ---- the market side ----

/** Where each needed symbol is in the `dnse` datasets of `vth.market.datasets()`: `{symbol: {dataset, base}}`, a
 * 1-minute dataset before a daily one. A symbol no dataset has is absent. */
function sourcesOf(datasets) {
  const out = {};
  for (const dataset of Array.isArray(datasets) ? datasets : []) {
    if (String(dataset.source || "").toLowerCase() !== "dnse") continue;
    if (dataset.interval !== "1m" && dataset.interval !== "1d") continue;
    for (const symbol of dataset.symbols || []) {
      if (!NEEDED.includes(symbol)) continue;
      const had = out[symbol];
      if (!had || (had.base === "1d" && dataset.interval === "1m")) out[symbol] = { dataset: dataset.id, base: dataset.interval };
    }
  }
  return out;
}

/** The needed symbols that no dataset has. */
const missingOf = (sources) => NEEDED.filter((symbol) => !sources[symbol]);

/** The intervals all of `symbols` can be drawn at. */
function commonIntervals(sources, symbols) {
  return Chart.INTERVALS.filter((interval) => symbols.every((symbol) => sources[symbol] && Chart.intervalsFor(sources[symbol].base).includes(interval)));
}

/** The key two series join on: the bar's end, or its Vietnam date for daily bars (a day ends at its last bar, which
 * differs between a future and the index). */
function joinKey(interval) {
  return interval === "1D" ? (bar) => Math.floor((bar.end - 1 + Chart.ICT_MS) / 86400000) : (bar) => bar.end;
}

/** `{points, used, total}`: `value(a, b)` at every bar of `a` whose key `b` has too; a time only one series has is
 * left out, never filled in. `total` is the bars of `a`. */
function join(a, b, interval, value) {
  const key = joinKey(interval);
  const other = new Map(b.map((bar) => [key(bar), bar]));
  const points = [];
  for (const bar of a) {
    const match = other.get(key(bar));
    if (!match) continue;
    const result = value(bar, match);
    if (result !== null) points.push({ end: bar.end, ...result });
  }
  return { points, used: points.length, total: a.length };
}

/** The basis of the future against the index: close minus close in points, and the premium as a fraction of the
 * index's close. Both series are in index points here (a future stored in VND per contract is divided first). */
const basisJoin = (future, index, interval) =>
  join(future, index, interval, (f, i) => (i.close === 0 ? null : { value: f.close - i.close, premium: (f.close - i.close) / i.close }));

/** The calendar spread: the far contract's close minus the near one's. */
const spreadJoin = (far, near, interval) => join(far, near, interval, (f, n) => ({ value: f.close - n.close }));

/** "Basis uses 412 of 440 bars: ...", or null when every bar was used. */
function usedNote(joined, what) {
  return joined.used === joined.total ? null : `${what} uses ${joined.used} of ${joined.total} bars: it is drawn only where both series have a bar.`;
}

/** What the panels draw at `interval`, from the bars read: the candles of the front contract, the basis and the spread,
 * each null when a series it needs is missing or cannot be made at that interval. */
function panelsOf(sources, raw, interval) {
  const series = (symbol) => (sources[symbol] && raw[symbol] ? Chart.resample(raw[symbol], interval, sources[symbol].base) : null);
  const front = series(FRONT);
  const next = series(NEXT);
  const index = series(INDEX);
  return {
    candles: front,
    basis: front && index ? basisJoin(front, index, interval) : null,
    spread: front && next ? spreadJoin(next, front, interval) : null,
  };
}

function readQuery(text) {
  const params = new URLSearchParams(String(text || "").replace(/^\?/, ""));
  const interval = (params.get("interval") || "").trim();
  const symbol = (params.get("symbol") || "").trim().toUpperCase();
  const wrong = [];
  if (interval !== "" && !Chart.INTERVALS.includes(interval)) wrong.push("interval");
  if (symbol !== "" && symbol !== FRONT) wrong.push("symbol");
  return { interval: Chart.INTERVALS.includes(interval) ? interval : DEFAULT_INTERVAL, account: (params.get("account") || "").trim(), wrong };
}

// ---- the account side ----

/** A decimal string with its digits kept and separators added; null or empty is `unknown`. */
function decimal(value) {
  if (value === null || value === undefined || value === "") return "unknown";
  const text = String(value).trim();
  const match = /^([+-]?)(\d+)(\.\d+)?$/.exec(text);
  if (!match) return text;
  return `${match[1] === "-" ? "-" : ""}${match[2].replace(/\B(?=(\d{3})+(?!\d))/g, ",")}${match[3] || ""}`;
}

const sideText = (side) => (/^b/i.test(String(side)) ? "Buy ↑" : /^s/i.test(String(side)) ? "Sell ↓" : String(side || "unknown"));

function pacer(gap, now) {
  let next = 0;
  let chain = Promise.resolve();
  return (call) => {
    const run = chain.then(async () => {
      const wait = next - now();
      if (wait > 0) await new Promise((resolve) => setTimeout(resolve, wait));
      next = now() + gap;
      return call();
    });
    chain = run.catch(() => {});
    return run;
  };
}

/** The controller: the market side through vth.market, the account side through vth.broker, one state, and
 * `view.render(state)` after every change. */
function createDashboard(vth, view, options) {
  const now = (options && options.now) || Date.now;
  const hidden = (options && options.hidden) || (() => false);
  const read = readQuery(options && options.query);
  const state = {
    market: { phase: "loading", message: null, sources: {}, missing: [], raw: {}, scale: {}, last: {} },
    interval: read.interval,
    wrong: read.wrong,
    panels: { candles: null, basis: null, spread: null },
    point: -1,
    broker: { phase: "loading", message: null, accounts: [], chosen: null, snapshot: null, quotes: {}, health: "ok", receivedAt: null },
    now: now(),
  };
  const paced = pacer(CALL_GAP_MS, now);
  let subscription = null;
  let serial = 0;
  let quoteAt = 0;
  let probing = false;
  let timer = null;
  const marketSubs = [];
  const render = () => {
    state.now = now();
    view.render(state);
  };
  const say = () => {
    const m = state.market;
    const b = state.broker;
    if (m.phase === "error") return vth.ui.setStatus({ state: "disconnected", detail: `The host refused a market read: ${m.message}`.slice(0, 200) }).catch(() => {});
    if (m.phase === "ready" && m.missing.length === NEEDED.length) return vth.ui.setStatus({ state: "disconnected", detail: "No VN30F1M, VN30F2M or VN30 dataset yet: download them first." }).catch(() => {});
    if (m.phase !== "ready") return Promise.resolve();
    const basis = state.panels.basis && state.panels.basis.points.length > 0 ? state.panels.basis.points[state.panels.basis.points.length - 1] : null;
    const account = b.phase === "ready" && b.chosen ? `account ${b.chosen.name}` : b.phase === "refused" ? "account refused by the host" : b.phase === "empty" ? "no DNSE account" : "no account read";
    const parts = [`${FRONT} ${state.interval}`, basis ? `basis ${Chart.signed(basis.value)}` : "basis needs VN30", account];
    return vth.ui.setStatus({ state: "running", detail: parts.join("; ").slice(0, 200) }).catch(() => {});
  };

  const remake = () => {
    state.panels = panelsOf(state.market.sources, state.market.raw, state.interval);
  };

  function onBar(event) {
    const bar = Chart.barOfEvent(event);
    if (!bar || !NEEDED.includes(event.symbol) || !state.market.sources[event.symbol]) return;
    const m = state.market;
    if (!m.scale[event.symbol]) m.scale[event.symbol] = Chart.pointsScale(event.symbol === INDEX ? "index" : "future", [bar]);
    m.raw[event.symbol] = Chart.upsert(m.raw[event.symbol] || [], Chart.scaled([bar], m.scale[event.symbol])[0], READ_LIMIT);
    state.market.last[event.symbol] = state.market.raw[event.symbol][state.market.raw[event.symbol].length - 1].end;
    remake();
    render();
  }

  async function startMarket() {
    const m = state.market;
    m.phase = "loading";
    render();
    try {
      m.sources = sourcesOf(await vth.market.datasets());
      m.missing = missingOf(m.sources);
      const usable = commonIntervals(m.sources, NEEDED.filter((symbol) => m.sources[symbol]));
      if (usable.length > 0 && !usable.includes(state.interval)) state.interval = usable[0];
      for (const symbol of NEEDED) {
        const source = m.sources[symbol];
        if (!source) continue;
        const history = await vth.market.history({ dataset: source.dataset, symbols: [symbol], limit: READ_LIMIT });
        const got = Chart.barsOf(history, symbol);
        m.scale[symbol] = Chart.pointsScale(symbol === INDEX ? "index" : "future", got);
        m.raw[symbol] = Chart.scaled(got, m.scale[symbol]);
        const bars = m.raw[symbol];
        m.last[symbol] = bars.length > 0 ? bars[bars.length - 1].end : null;
      }
      m.phase = "ready";
      remake();
      render();
      say();
      const datasets = [...new Set(NEEDED.filter((symbol) => m.sources[symbol]).map((symbol) => m.sources[symbol].dataset))];
      for (const dataset of datasets) {
        const symbols = NEEDED.filter((symbol) => m.sources[symbol] && m.sources[symbol].dataset === dataset);
        marketSubs.push(await vth.market.subscribe({ dataset, symbols }, onBar));
      }
    } catch (error) {
      m.phase = "error";
      m.message = error && error.message ? error.message : String(error);
      render();
      say();
    }
  }

  function take(snapshot, mine) {
    const b = state.broker;
    if (mine !== serial || !snapshot) return;
    b.snapshot = snapshot;
    b.receivedAt = now();
    if (b.health !== "ok") b.health = "ok";
    render();
  }

  async function open(account) {
    const b = state.broker;
    const mine = ++serial;
    if (subscription !== null) {
      const old = subscription;
      subscription = null;
      paced(() => vth.broker.unsubscribe(old)).catch(() => {});
    }
    b.chosen = account;
    b.snapshot = null;
    b.quotes = {};
    b.health = "ok";
    render();
    take(await paced(() => vth.broker.snapshot({ account_id: account.account_id })), mine);
    if (mine !== serial) return;
    say();
    const id = await paced(() => vth.broker.subscribe({ account_id: account.account_id, interval_ms: EVERY_MS }, (snapshot) => take(snapshot, mine)));
    if (mine === serial) subscription = id;
    else paced(() => vth.broker.unsubscribe(id)).catch(() => {});
  }

  async function beat() {
    const b = state.broker;
    const mine = serial;
    if (b.phase !== "ready" || !b.chosen) return;
    if (hidden()) {
      if (b.health !== "paused") {
        b.health = "paused";
        render();
      }
      return;
    }
    if (b.health === "paused") b.health = "ok";
    if (b.receivedAt !== null && now() - b.receivedAt > SILENT_MS && !probing) {
      probing = true;
      try {
        take(await paced(() => vth.broker.snapshot({ account_id: b.chosen.account_id })), mine);
      } catch (error) {
        if (mine === serial) {
          b.health = "unavailable";
          b.message = error && error.message ? error.message : "the host did not answer";
          render();
        }
      } finally {
        probing = false;
      }
      return;
    }
    const symbol = [FRONT, NEXT][quoteAt % 2];
    quoteAt += 1;
    try {
      const touch = await paced(() => vth.broker.quote({ account_id: b.chosen.account_id, symbol }));
      if (mine === serial) {
        b.quotes[symbol] = touch || null;
        render();
      }
    } catch (error) {
      if (mine === serial && !(error && error.code === "RATE_LIMITED")) {
        b.quotes[symbol] = null;
        render();
      }
    }
  }

  async function startBroker(hello) {
    const b = state.broker;
    if (!vth.broker || !hello || !(hello.host_api >= 3)) {
      b.phase = "noapi";
      render();
      return;
    }
    try {
      const rows = (await paced(() => vth.broker.accounts())).filter((row) => DNSE.test(String(row.connector || "")));
      b.accounts = rows;
      if (rows.length === 0) {
        b.phase = "empty";
        render();
        say();
        return;
      }
      b.phase = "ready";
      if (timer === null) timer = setInterval(() => beat().catch(() => {}), CALL_GAP_MS);
      await open(rows.find((row) => row.account_id === read.account) || rows[0]);
    } catch (error) {
      b.phase = error && error.code === "PERMISSION" ? "refused" : "error";
      b.message = error && error.message ? error.message : String(error);
      render();
      say();
    }
  }

  async function start() {
    let hello = null;
    try {
      hello = await vth.hello();
    } catch (error) {
      hello = null;
    }
    await Promise.all([startMarket(), startBroker(hello)]);
  }

  return {
    state,
    start,
    beat,
    onBar,
    pickInterval(interval) {
      const usable = commonIntervals(state.market.sources, [FRONT].filter((symbol) => state.market.sources[symbol]));
      if (!usable.includes(interval)) return;
      state.interval = interval;
      state.point = -1;
      const record = interval === DEFAULT_INTERVAL ? {} : { interval };
      if (state.broker.chosen && state.broker.accounts[0] && state.broker.chosen.account_id !== state.broker.accounts[0].account_id) record.account = state.broker.chosen.account_id;
      vth.ui.setQuery(record).catch(() => {});
      remake();
      render();
      say();
    },
    pickAccount(accountId) {
      const account = state.broker.accounts.find((row) => row.account_id === accountId);
      if (!account || (state.broker.chosen && state.broker.chosen.account_id === accountId)) return Promise.resolve();
      const record = state.interval === DEFAULT_INTERVAL ? {} : { interval: state.interval };
      if (account.account_id !== state.broker.accounts[0].account_id) record.account = account.account_id;
      vth.ui.setQuery(record).catch(() => {});
      return open(account).catch(() => {});
    },
    pointAt(index) {
      state.point = index;
      view.point(state);
    },
    tick: render,
    retry() {
      for (const id of marketSubs.splice(0)) vth.market.unsubscribe(id).catch(() => {});
      if (subscription !== null) {
        const old = subscription;
        subscription = null;
        paced(() => vth.broker.unsubscribe(old)).catch(() => {});
      }
      serial += 1;
      state.market.raw = {};
      state.broker.phase = "loading";
      return start();
    },
    stop() {
      if (timer !== null) clearInterval(timer);
      timer = null;
      serial += 1;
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
  return element("div", { class: `notice ${tone}`, role: tone === "info" ? "status" : "alert" }, element("strong", { text: title }), ...body.map((text) => element("p", { text })));
}

function grid(label, columns, rows, empty, stale) {
  const head = element("tr", {}, ...columns.map(([text, numeric]) => element("th", { class: numeric ? "num" : null, text })));
  const body = rows.length > 0 ? rows.map((cells) => element("tr", {}, ...cells.map((cell, n) => element("td", { class: columns[n][1] ? "num" : null }, cell)))) : [element("tr", {}, element("td", { colspan: String(columns.length), class: "muted", text: empty }))];
  return element("table", { class: stale ? "grid stale" : "grid", "aria-label": label }, element("thead", {}, head), element("tbody", {}, ...body));
}

/** A heading with its count: `Positions (4)`. */
const counted = (label, n) => `${label} (${n})`;

function missingPanel(missing, what) {
  return element(
    "div",
    { class: "missing" },
    element("strong", { text: `${what} needs ${missing.join(" and ")}` }),
    element("p", { class: "muted", text: `No DNSE dataset on this machine has ${missing.join(" or ")}. Download it in a terminal, then reload this tab:` }),
    element("code", { text: COMMANDS.recipe }),
    element("p", { class: "muted small", text: "or, one by one:" }),
    ...(missing.some((symbol) => symbol !== INDEX) ? [element("code", { text: COMMANDS.futures })] : []),
    ...(missing.includes(INDEX) ? [element("code", { text: COMMANDS.index })] : []),
  );
}

function createPage(root, app) {
  const accountBox = element("div", { class: "toolbar start" });
  const intervalBox = element("div");
  const notes = element("div", { class: "notes" });
  const candleHead = element("h3");
  const readoutLine = element("div", { class: "readout", "aria-live": "polite" });
  const candles = element("canvas", { class: "candles", tabindex: "0", role: "img" });
  const candleEmpty = element("div", { hidden: true });
  const basisHead = element("div", { class: "list-head" });
  const basisCanvas = element("canvas", { class: "line", role: "img" });
  const basisNote = element("p", { class: "muted small" });
  const basisEmpty = element("div", { hidden: true });
  const spreadHead = element("div", { class: "list-head" });
  const spreadCanvas = element("canvas", { class: "line", role: "img" });
  const spreadNote = element("p", { class: "muted small" });
  const spreadEmpty = element("div", { hidden: true });
  const touchBox = element("section", { class: "panel" });
  const accountPanel = element("section", { class: "panel" });
  root.replaceChildren(
    element(
      "div",
      { class: "body" },
      element("div", { class: "toolbar" }, accountBox, intervalBox),
      notes,
      element(
        "div",
        { class: "dash" },
        element(
          "div",
          { class: "charts" },
          element("section", {}, candleHead, readoutLine, candles, candleEmpty, element("p", { class: "muted small", text: "Hollow candle: closed at or above its open. Filled: closed below it. Bars under it: volume." })),
          element("section", {}, basisHead, basisCanvas, basisEmpty, basisNote),
          element("section", {}, spreadHead, spreadCanvas, spreadEmpty, spreadNote),
        ),
        element("div", { class: "side" }, touchBox, accountPanel),
      ),
      element("p", { class: "muted small foot", text: "Data: OHLCV bars of the dnse source through vth, in Vietnam time (UTC+7); futures in index points (a dataset in VND per contract is divided by 100,000); the account and the touch are read through vth, read only. Nothing leaves this computer." }),
    ),
  );
  let drawn = [];
  let place = null;

  candles.addEventListener("mousemove", (event) => {
    if (!place || drawn.length === 0) return;
    const box = candles.getBoundingClientRect();
    app().pointAt(place.index(event.clientX - box.left));
  });
  candles.addEventListener("mouseleave", () => app().pointAt(-1));
  candles.addEventListener("keydown", (event) => {
    if (drawn.length === 0) return;
    const at = app().state.point < 0 ? drawn.length - 1 : app().state.point;
    if (event.key === "ArrowLeft") app().pointAt(Math.max(0, at - 1));
    else if (event.key === "ArrowRight") app().pointAt(Math.min(drawn.length - 1, at + 1));
    else if (event.key === "End" || event.key === "Escape") app().pointAt(-1);
    else return;
    event.preventDefault();
  });

  const showCandles = (state) => {
    readoutLine.replaceChildren();
    const index = state.point < 0 ? drawn.length - 1 : state.point;
    const bar = drawn[index];
    if (!bar) return;
    const before = drawn[index - 1];
    const pair = (label, value) => element("span", {}, `${label} `, element("b", { text: value }));
    readoutLine.append(element("span", { class: "muted", text: Chart.dateTimeOf(bar.end) }), pair("Open", Chart.price(bar.open)), pair("High", Chart.price(bar.high)), pair("Low", Chart.price(bar.low)), pair("Close", Chart.price(bar.close)), pair("Volume", Chart.volume(bar.volume)));
    if (before && before.close !== 0) {
      const change = (bar.close - before.close) / before.close;
      readoutLine.append(element("span", {}, "Change ", element("b", { class: change >= 0 ? "up" : "down", text: `${change >= 0 ? "↑" : "↓"} ${Chart.percent(change)}` })));
    }
    place = Chart.drawCandles(candles, drawn, state.point);
  };

  const showLine = (canvas, empty, note, joined, colour, label, missingText) => {
    if (missingText) {
      canvas.hidden = true;
      empty.hidden = false;
      empty.replaceChildren(missingText);
      note.textContent = "";
      return;
    }
    const points = joined.points.slice(-DRAWN);
    if (points.length === 0) {
      canvas.hidden = true;
      empty.hidden = false;
      empty.replaceChildren(element("p", { class: "muted", text: "No common bar: the two series have no time in common at this interval." }));
      note.textContent = "";
      return;
    }
    canvas.hidden = false;
    empty.hidden = true;
    canvas.setAttribute("aria-label", `${label}: ${points.length} points from ${Chart.dateTimeOf(points[0].end)} to ${Chart.dateTimeOf(points[points.length - 1].end)}`);
    Chart.drawLine(canvas, points, colour, -1);
  };

  const view = {
    render(state) {
      const m = state.market;
      const b = state.broker;
      const usable = commonIntervals(m.sources, [FRONT].filter((symbol) => m.sources[symbol]));
      const group = element("div", { class: "chips", role: "group", "aria-label": "Interval" });
      for (const interval of Chart.INTERVALS) {
        const off = m.phase === "ready" && !usable.includes(interval);
        const button = element("button", { type: "button", class: interval === state.interval ? "chip on" : "chip", "aria-pressed": interval === state.interval ? "true" : "false", disabled: off, text: interval });
        button.addEventListener("click", () => app().pickInterval(interval));
        group.append(button);
      }
      intervalBox.replaceChildren(group);

      const feed = m.last[FRONT] ? (Chart.sessionOpen(state.now) ? (state.now - m.last[FRONT] <= 180000 ? "live" : "stale") : "closed") : "none";
      const feedMark = element("span", { class: `feed ${feed}`, text: feed === "live" ? "Live" : feed === "closed" ? "Closed" : feed === "stale" ? "Not live" : "" });
      if (b.phase === "ready" && b.chosen) {
        const select = element("select", { "aria-label": "Account" }, ...b.accounts.map((row) => element("option", { value: row.account_id, text: `${row.name} (${row.environment})` })));
        select.value = b.chosen.account_id;
        select.addEventListener("change", () => app().pickAccount(select.value));
        accountBox.replaceChildren(element("label", { class: "pick" }, "Account ", select), element("span", { class: `chip-env ${b.chosen.environment === "LIVE" ? "live" : "sandbox"}`, text: b.chosen.environment === "LIVE" ? "LIVE" : "SANDBOX" }), feedMark);
      } else {
        accountBox.replaceChildren(element("span", { class: "muted", text: "No account read" }), feedMark);
      }

      const lines = [];
      if (state.wrong.length > 0) lines.push(notice("info", `Showing ${FRONT} at ${state.interval}: the address had ${state.wrong.map((w) => (w === "symbol" ? "a symbol the dashboard does not chart" : "an interval it does not have")).join(" and ")}.`));
      if (m.phase === "error") lines.push(notice("warning", "The host refused a market read", m.message));
      if (m.phase === "ready" && m.missing.length > 0) lines.push(notice("info", `Missing dataset: ${m.missing.join(", ")}`, `The panels that need ${m.missing.length === 1 ? "it show" : "them show"} the command to download ${m.missing.length === 1 ? "it" : "them"}.`));
      notes.replaceChildren(...lines);

      candleHead.textContent = `${FRONT} candles`;
      const panels = state.panels;
      drawn = panels.candles ? panels.candles.slice(-DRAWN) : [];
      if (m.phase !== "ready") {
        candles.hidden = true;
        candleEmpty.hidden = false;
        candleEmpty.replaceChildren(element("p", { class: "muted", role: "status", text: m.phase === "loading" ? "Reading the DNSE datasets." : "" }));
        readoutLine.replaceChildren();
      } else if (!m.sources[FRONT]) {
        candles.hidden = true;
        candleEmpty.hidden = false;
        candleEmpty.replaceChildren(missingPanel([FRONT], "The chart"));
        readoutLine.replaceChildren();
      } else if (drawn.length === 0) {
        candles.hidden = true;
        candleEmpty.hidden = false;
        candleEmpty.replaceChildren(element("p", { class: "muted", text: `No bars of ${FRONT} at ${state.interval}.` }));
        readoutLine.replaceChildren();
      } else {
        candles.hidden = false;
        candleEmpty.hidden = true;
        candles.setAttribute("aria-label", `${FRONT} ${state.interval} candles with volume, ${drawn.length} bars. Arrow keys move the read-out.`);
        showCandles(state);
      }

      const basis = panels.basis;
      const lastBasis = basis && basis.points.length > 0 ? basis.points[basis.points.length - 1] : null;
      basisHead.replaceChildren(element("h3", { text: "Basis and premium" }), element("span", { class: "muted small", text: lastBasis ? `${FRONT} minus ${INDEX}, latest ${Chart.signed(lastBasis.value)} points, premium ${Chart.percent(lastBasis.premium)}` : `${FRONT} minus ${INDEX}` }));
      const basisMissing = m.phase === "ready" ? [FRONT, INDEX].filter((symbol) => !m.sources[symbol]) : [];
      showLine(basisCanvas, basisEmpty, basisNote, basis || { points: [] }, "line", "Basis in points", m.phase !== "ready" ? element("p", { class: "muted", text: "Reading." }) : basisMissing.length > 0 ? missingPanel(basisMissing, "The basis") : null);
      if (basis) basisNote.textContent = usedNote(basis, "Basis") || "";

      const spread = panels.spread;
      const lastSpread = spread && spread.points.length > 0 ? spread.points[spread.points.length - 1] : null;
      spreadHead.replaceChildren(element("h3", { text: "Calendar spread" }), element("span", { class: "muted small", text: lastSpread ? `${NEXT} minus ${FRONT}, latest ${Chart.signed(lastSpread.value)} points` : `${NEXT} minus ${FRONT}` }));
      const spreadMissing = m.phase === "ready" ? [FRONT, NEXT].filter((symbol) => !m.sources[symbol]) : [];
      showLine(spreadCanvas, spreadEmpty, spreadNote, spread || { points: [] }, "line2", "Calendar spread in points", m.phase !== "ready" ? element("p", { class: "muted", text: "Reading." }) : spreadMissing.length > 0 ? missingPanel(spreadMissing, "The spread") : null);
      if (spread) spreadNote.textContent = usedNote(spread, "Spread") || "";

      const brokerNote = () => {
        if (b.phase === "loading") return element("p", { class: "muted", role: "status", text: "Reading the account through vth." });
        if (b.phase === "noapi") return notice("warning", "Account data is not available in this vth", "This vth has no account read API (host API 3). The charts work; the touch and the account need it.");
        if (b.phase === "refused") return notice("danger", "The host refused: PERMISSION", `vth answered: ${b.message}.`, "For now vth gives account data and the touch only to official plugins (owner equitysi). Nothing was read. The charts work without it.");
        if (b.phase === "empty") return notice("info", "No DNSE account connected", "Connect one in vth (Connections) to see the touch and the account here. The charts work without it.");
        if (b.phase === "error") return notice("warning", "The account could not be read", b.message);
        return null;
      };
      const stale = b.health !== "ok";
      const healthNote = b.health === "unavailable" ? notice("warning", "The DNSE connector is not answering", `The last snapshot stays, in grey. ${b.message || ""}`) : b.health === "paused" ? notice("info", "Paused: this tab is hidden", "The host sends nothing while a tab is hidden.") : null;
      const touchCell = (q, price, size) => (q ? element("span", {}, decimal(q[price]), element("span", { class: "muted small", text: ` x ${decimal(q[size])}` })) : q === null ? element("span", { class: "muted", text: price === "bid" ? "No quote" : "unknown" }) : "…");
      touchBox.replaceChildren(
        element("h3", { text: "Touch" }),
        brokerNote() ||
          element(
            "div",
            {},
            healthNote,
            grid("Touch", [["Symbol"], ["Bid", true], ["Ask", true]], [FRONT, NEXT].map((symbol) => [element("b", { text: symbol }), touchCell(b.quotes[symbol], "bid", "bid_size"), touchCell(b.quotes[symbol], "ask", "ask_size")]), "", stale),
          ),
        element("p", { class: "muted small", text: "Touch only: depth is not available." }),
      );
      const s = b.snapshot;
      const positions = s ? s.positions || [] : [];
      const working = s ? s.open_orders || [] : [];
      accountPanel.replaceChildren(
        element("h3", { text: "Account" }),
        brokerNote() ||
          (s
            ? element(
                "div",
                {},
                element("h4", { text: counted("Positions", positions.length) }),
                grid("Positions", [["Symbol"], ["Quantity", true], ["Average", true]], positions.map((p) => [element("b", { text: p.symbol }), decimal(p.qty), decimal(p.avg_price)]), "No position.", stale),
                element("h4", { text: counted("Open orders", working.length) }),
                grid("Open orders", [["Symbol"], ["Side"], ["Filled", true], ["Price", true]], working.map((o) => [element("b", { text: o.symbol }), sideText(o.side), `${decimal(o.filled)} / ${decimal(o.qty)}`, o.price === null || o.price === undefined ? "Market" : decimal(o.price)]), "No open order.", stale),
                element("p", { class: "muted small", text: `As of ${Chart.clockOf(Date.parse(s.at))}. Read only: nothing here places or changes an order.` }),
              )
            : element("p", { class: "muted", role: "status", text: "No snapshot of this account yet." })),
      );
    },
    point(state) {
      showCandles(state);
    },
  };
  // A new width redraws the charts on the next frame, never inside the observer (which would loop).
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
        if (app()) view.render(app().state);
      });
    }).observe(candles.parentElement.parentElement);
  }
  return view;
}

function startPage() {
  let app = null;
  const view = createPage(document.getElementById("app"), () => app);
  const theme = (value) => {
    document.documentElement.dataset.theme = value === "dark" ? "dark" : "light";
    if (app) view.render(app.state);
  };
  vth.ui.onTheme(theme);
  app = createDashboard(vth, view, { query: window.vthQuery || window.location.search, hidden: () => document.visibilityState === "hidden" });
  vth.ui.onRetry(() => app.retry());
  setInterval(() => app.tick(), 5000);
  vth
    .hello()
    .then((hello) => theme(hello && hello.theme))
    .catch(() => {});
  app.start();
}

if (typeof module !== "undefined") {
  module.exports = { basisJoin, commonIntervals, createDashboard, decimal, joinKey, missingOf, panelsOf, readQuery, sourcesOf, spreadJoin, usedNote, COMMANDS, NEEDED };
}
if (typeof window !== "undefined" && window.vth) startPage();
