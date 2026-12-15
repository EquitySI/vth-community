"use strict";
// DNSE account: a live, read-only view of a DNSE account the person already connected in vth: the cash, the positions,
// the open orders, the newest fills and the touch (best bid and ask with sizes) of each symbol held or worked. It reads
// through the host only (vth.hello, vth.broker.* of host API 3, vth.ui.*). There is no call here that places, changes or
// removes anything: host API 3 has none, and tests/readonly.test.js fails on one. The manifest's `connect` is empty, so
// the page's policy blocks every request and nothing leaves the machine. The top half is the model (pure, and the
// controller over a `vth` object), tested with `node --test`; the bottom half draws it in the host's frame.

/** The host answers one broker call per second per plugin; the calls here keep a little more apart. */
const CALL_GAP_MS = 1100;
/** How often the host sends a snapshot (the least it allows). */
const EVERY_MS = 2000;
/** A snapshot older than this, with the tab shown, means the connector is not answering. */
const SILENT_MS = 3 * EVERY_MS + 2000;
/** The touch of at most this many symbols is read, one per call. */
const WATCH_MAX = 8;
const FILLS_MAX = 200;
const DNSE = /^dnse(-|$)/;
const ICT_MS = 7 * 3600 * 1000;

const two = (value) => String(value).padStart(2, "0");

/** `14:31:07` in Vietnam time (UTC+7); the date first when it is not the day of `today`. */
function timeOf(iso, today) {
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return "unknown";
  const at = new Date(ms + ICT_MS);
  const clock = `${two(at.getUTCHours())}:${two(at.getUTCMinutes())}:${two(at.getUTCSeconds())}`;
  const date = `${at.getUTCFullYear()}-${two(at.getUTCMonth() + 1)}-${two(at.getUTCDate())}`;
  if (today === undefined) return clock;
  const now = new Date(today + ICT_MS);
  const day = `${now.getUTCFullYear()}-${two(now.getUTCMonth() + 1)}-${two(now.getUTCDate())}`;
  return date === day ? clock : `${date} ${clock}`;
}

/** A decimal string of the broker with its digits kept and thousands separators added: `2480000000` is
 * `2,480,000,000`, `-1851.30` is `-1,851.30`. Null or empty is `unknown`; anything that is not a decimal is shown as it
 * came. Never rounded through a number. */
function decimal(value) {
  if (value === null || value === undefined || value === "") return "unknown";
  const text = String(value).trim();
  const match = /^([+-]?)(\d+)(\.\d+)?$/.exec(text);
  if (!match) return text;
  return `${match[1] === "-" ? "-" : ""}${match[2].replace(/\B(?=(\d{3})+(?!\d))/g, ",")}${match[3] || ""}`;
}

const sideText = (side) => (/^b/i.test(String(side)) ? "↑ Buy" : /^s/i.test(String(side)) ? "↓ Sell" : String(side || "unknown"));
const statusText = (status) => {
  const known = { NEW: "New", PARTIALLY_FILLED: "Partly filled", PENDING: "Pending", PENDING_NEW: "Pending", ACCEPTED: "Accepted" };
  const text = String(status || "unknown");
  return known[text.toUpperCase()] || text.charAt(0).toUpperCase() + text.slice(1).toLowerCase().replace(/_/g, " ");
};
const typeText = (type) => {
  const text = String(type || "unknown").toLowerCase().replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
};

/** The DNSE accounts of `vth.broker.accounts()`, in the host's order. */
const dnseAccounts = (rows) => (Array.isArray(rows) ? rows : []).filter((row) => DNSE.test(String(row.connector || "")));

/** The symbols whose touch the page reads: those held, then those of the open orders, each once. */
function watchedOf(snapshot) {
  if (!snapshot) return [];
  const out = [];
  for (const row of [...(snapshot.positions || []), ...(snapshot.open_orders || [])]) {
    if (typeof row.symbol === "string" && !out.includes(row.symbol)) out.push(row.symbol);
  }
  return out.slice(0, WATCH_MAX);
}

/** A fill's key: the same fill in two snapshots has the same key. */
const fillKey = (fill) => [fill.client_order_id, fill.symbol, fill.side, fill.qty, fill.price, fill.at].join("|");

/** The account the address names (`?account=<account_id>`), else the first. */
function readAccount(text) {
  const params = new URLSearchParams(String(text || "").replace(/^\?/, ""));
  return (params.get("account") || "").trim();
}

/** One broker call at a time, at least `gap` ms apart. */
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

/** The controller: it reads through `vth`, keeps the state and calls `view.render(state)` after every change.
 * `options.query` is the address's query, `options.now` the clock, `options.hidden()` whether the tab is hidden. */
function createAccount(vth, view, options) {
  const now = (options && options.now) || Date.now;
  const hidden = (options && options.hidden) || (() => false);
  const state = {
    phase: "loading",
    message: null,
    accounts: [],
    chosen: null,
    snapshot: null,
    quotes: {},
    watched: [],
    health: { state: "ok", message: null },
    receivedAt: null,
    fresh: new Set(),
    now: now(),
  };
  const paced = pacer(CALL_GAP_MS, now);
  let subscription = null;
  let serial = 0;
  let quoteAt = 0;
  let probing = false;
  let timer = null;
  const render = () => {
    state.now = now();
    view.render(state);
  };
  const say = (kind, detail) => vth.ui.setStatus({ state: kind, detail: String(detail).slice(0, 200) }).catch(() => {});
  const summary = () => {
    const s = state.snapshot;
    const a = state.chosen;
    return s && a ? `${a.name} (${a.environment}): ${(s.positions || []).length} positions, ${(s.open_orders || []).length} open, as of ${timeOf(s.at)}` : "Reading the account.";
  };

  function take(snapshot, mine) {
    if (mine !== serial || !snapshot) return;
    const before = state.snapshot ? new Set((state.snapshot.fills || []).map(fillKey)) : null;
    state.fresh = new Set(before ? (snapshot.fills || []).map(fillKey).filter((key) => !before.has(key)) : []);
    state.snapshot = snapshot;
    state.receivedAt = now();
    state.watched = watchedOf(snapshot);
    if (state.health.state !== "ok") {
      state.health = { state: "ok", message: null };
      say("running", summary());
    }
    render();
  }

  async function open(account) {
    const mine = ++serial;
    if (subscription !== null) {
      const old = subscription;
      subscription = null;
      paced(() => vth.broker.unsubscribe(old)).catch(() => {});
    }
    state.chosen = account;
    state.snapshot = null;
    state.quotes = {};
    state.watched = [];
    state.fresh = new Set();
    state.health = { state: "ok", message: null };
    render();
    const first = await paced(() => vth.broker.snapshot({ account_id: account.account_id }));
    take(first, mine);
    if (mine !== serial) return;
    say("running", summary());
    const id = await paced(() => vth.broker.subscribe({ account_id: account.account_id, interval_ms: EVERY_MS }, (snapshot) => take(snapshot, mine)));
    if (mine === serial) subscription = id;
    else paced(() => vth.broker.unsubscribe(id)).catch(() => {});
  }

  /** Once a second: the touch of the next watched symbol, and the health of the account. */
  async function beat() {
    const mine = serial;
    if (state.phase !== "ready" || !state.chosen) return;
    if (hidden()) {
      if (state.health.state !== "paused") {
        state.health = { state: "paused", message: null };
        render();
      }
      return;
    }
    if (state.health.state === "paused") state.health = { state: "ok", message: null };
    const silent = state.receivedAt !== null && now() - state.receivedAt > SILENT_MS;
    if (silent && !probing) {
      probing = true;
      try {
        take(await paced(() => vth.broker.snapshot({ account_id: state.chosen.account_id })), mine);
      } catch (error) {
        if (mine === serial) {
          state.health = { state: "unavailable", message: error && error.message ? error.message : "the host did not answer" };
          render();
          say("disconnected", `The DNSE connector is not answering: ${state.health.message}`);
        }
      } finally {
        probing = false;
      }
      return;
    }
    if (state.watched.length === 0) return;
    const symbol = state.watched[quoteAt % state.watched.length];
    quoteAt += 1;
    try {
      const touch = await paced(() => vth.broker.quote({ account_id: state.chosen.account_id, symbol }));
      if (mine !== serial) return;
      state.quotes[symbol] = touch || null;
      render();
    } catch (error) {
      if (error && error.code === "RATE_LIMITED") return;
      if (mine === serial) {
        state.quotes[symbol] = null;
        render();
      }
    }
  }

  function stopped(error) {
    const code = error && error.code;
    state.message = error && error.message ? error.message : String(error);
    state.phase = code === "PERMISSION" ? "refused" : "error";
    render();
    say("disconnected", code === "PERMISSION" ? `The host refused: PERMISSION. ${state.message}` : `The host could not read the account: ${state.message}`);
  }

  async function start() {
    serial += 1;
    state.phase = "loading";
    state.message = null;
    render();
    let hello = null;
    try {
      hello = await vth.hello();
    } catch (error) {
      hello = null;
    }
    if (!vth.broker || !hello || !(hello.host_api >= 3)) {
      state.phase = "noapi";
      render();
      say("disconnected", "This vth has no account read API (host API 3): nothing is read.");
      return;
    }
    try {
      const rows = dnseAccounts(await paced(() => vth.broker.accounts()));
      state.accounts = rows;
      if (rows.length === 0) {
        state.phase = "empty";
        render();
        say("disconnected", "No DNSE account connected.");
        return;
      }
      const wanted = readAccount(options && options.query);
      state.phase = "ready";
      if (timer === null) timer = setInterval(() => beat().catch(() => {}), CALL_GAP_MS);
      await open(rows.find((row) => row.account_id === wanted) || rows[0]);
    } catch (error) {
      stopped(error);
    }
  }

  return {
    state,
    start,
    beat,
    /** Read another account of the list. */
    pick(accountId) {
      const account = state.accounts.find((row) => row.account_id === accountId);
      if (!account || (state.chosen && account.account_id === state.chosen.account_id)) return Promise.resolve();
      vth.ui.setQuery(account.account_id === state.accounts[0].account_id ? {} : { account: account.account_id }).catch(() => {});
      return open(account).catch(stopped);
    },
    tick: render,
    retry() {
      if (subscription !== null) {
        const old = subscription;
        subscription = null;
        paced(() => vth.broker.unsubscribe(old)).catch(() => {});
      }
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

/** A table with a header row; `columns` is `[header, numeric?]`, `rows` arrays of cells (text or a node). */
function grid(label, columns, rows, empty, stale) {
  const head = element("tr", {}, ...columns.map(([text, numeric]) => element("th", { class: numeric ? "num" : null, text })));
  const body = rows.length > 0 ? rows.map(([cells, marked]) => element("tr", { class: marked ? "on" : null }, ...cells.map((cell, n) => element("td", { class: columns[n][1] ? "num" : null }, cell)))) : [element("tr", {}, element("td", { colspan: String(columns.length), class: "muted", text: empty }))];
  return element("div", { class: "scroll" }, element("table", { class: stale ? "grid stale" : "grid", "aria-label": label }, element("thead", {}, head), element("tbody", {}, ...body)));
}

function section(title, note, ...content) {
  return element("section", { class: "part" }, element("div", { class: "list-head" }, element("h3", { text: title }), note ? element("span", { class: "muted small", text: note }) : null), ...content);
}

function createPage(root, app) {
  const view = {
    render(state) {
      if (state.phase === "loading") {
        root.replaceChildren(element("p", { class: "muted", role: "status", text: "Reading the accounts through vth." }));
        return;
      }
      if (state.phase === "noapi") {
        root.replaceChildren(notice("warning", "Account data is not available in this vth", "This vth does not offer the account read API (host API 3), so the plugin reads nothing. Update vth to a version with host API 3 to see the account here."));
        return;
      }
      if (state.phase === "refused") {
        root.replaceChildren(
          element(
            "div",
            { class: "empty" },
            element("h2", { text: "Account data is not available to this plugin" }),
            notice("danger", "The host refused: PERMISSION", `vth answered: ${state.message}.`, "For now vth gives account data only to the official plugins (owner equitysi). Nothing was read and nothing was sent."),
            element("p", { class: "muted", text: "Once vth allows this plugin to read the account, this tab shows, for a DNSE account you connected: the cash, the positions with the touch, the open orders, the newest 200 fills and the touch (best bid and ask with sizes) of each symbol held or worked, updated every 2 seconds." }),
            element("p", { class: "muted small", text: "Read only: this plugin cannot place, change or cancel an order, whatever vth allows." }),
          ),
        );
        return;
      }
      if (state.phase === "error") {
        const retry = element("button", { type: "button", class: "button", text: "Try again" });
        retry.addEventListener("click", () => app().retry());
        root.replaceChildren(element("div", { class: "empty" }, notice("warning", "The account could not be read", state.message, "Press Try again, or Retry now in the tab."), retry));
        return;
      }
      if (state.phase === "empty") {
        root.replaceChildren(
          element(
            "div",
            { class: "empty" },
            element("h2", { text: "No DNSE account connected" }),
            element("p", { class: "muted", text: "Connect a DNSE account in vth (Connections), as a sandbox or a live one. This plugin reads it through vth, read only, and sends nothing anywhere." }),
          ),
        );
        return;
      }
      const chosen = state.chosen;
      const select = element("select", { "aria-label": "Account" }, ...state.accounts.map((row) => element("option", { value: row.account_id, text: `${row.name} (${row.environment})` })));
      select.value = chosen.account_id;
      select.addEventListener("change", () => app().pick(select.value));
      const top = element(
        "div",
        { class: "toolbar start" },
        element("label", { class: "pick" }, "Account ", select),
        element("span", { class: `chip-env ${chosen.environment === "LIVE" ? "live" : "sandbox"}`, text: chosen.environment === "LIVE" ? "LIVE" : "SANDBOX" }),
        element("span", { class: "muted", text: `${chosen.name}, connector ${chosen.connector}` }),
      );
      const s = state.snapshot;
      if (!s) {
        root.replaceChildren(top, notice("info", "No snapshot of this account yet", "The host has not read it yet."));
        return;
      }
      const stale = state.health.state !== "ok";
      const health =
        state.health.state === "unavailable"
          ? notice("warning", "The DNSE connector is not answering", `${state.receivedAt === null ? "" : `Updated ${Math.round((state.now - state.receivedAt) / 1000)} s ago. `}The last snapshot stays, in grey, and the page keeps trying. ${state.health.message}.`)
          : state.health.state === "paused"
            ? notice("info", "Paused: this tab is hidden", "The host sends nothing while a tab is hidden. The numbers are the last ones and come back when the tab is shown.")
            : null;
      const positions = s.positions || [];
      const working = s.open_orders || [];
      const fills = (s.fills || []).slice(0, FILLS_MAX);
      const touch = (symbol) => {
        const q = state.quotes[symbol];
        return q ? `${decimal(q.bid)} / ${decimal(q.ask)}` : q === null ? "No quote" : "…";
      };
      const metric = (label, value, note) => element("div", { class: "metric" }, element("span", { class: "muted small", text: label }), element("b", { text: value }), note ? element("span", { class: "muted small", text: note }) : null);
      const nothing = positions.length === 0 && working.length === 0 && fills.length === 0;
      const silent = state.watched.some((symbol) => state.quotes[symbol] === null);
      root.replaceChildren(
        element(
          "div",
          { class: "body" },
          top,
          health,
          element("div", { class: stale ? "metrics stale" : "metrics" }, metric("Cash", `${decimal(s.cash)} VND`), metric("Open orders", String(working.length)), metric("Positions", String(positions.length)), metric("As of", timeOf(s.at), `every ${EVERY_MS / 1000} s`)),
          nothing ? notice("info", "Nothing on this account yet", "No position, no open order and no fill. The cash is all there is. A new order or fill shows here within a few seconds.") : null,
          section("Positions", null, grid("Positions", [["Symbol"], ["Quantity", true], ["Average price", true], ["Touch bid / ask", true]], positions.map((p) => [[element("b", { text: p.symbol }), decimal(p.qty), decimal(p.avg_price), touch(p.symbol)]]), "No position.", stale)),
          section(
            "Open orders",
            null,
            grid(
              "Open orders",
              [["Order id"], ["Symbol"], ["Side"], ["Type"], ["Quantity", true], ["Filled", true], ["Price", true], ["Status"], ["Time", true]],
              working.map((o) => [[element("code", { text: String(o.client_order_id) }), element("b", { text: o.symbol }), sideText(o.side), typeText(o.type), decimal(o.qty), decimal(o.filled), o.price === null || o.price === undefined ? "Market" : decimal(o.price), statusText(o.status), timeOf(o.at, state.now)]]),
              "No open order.",
              stale,
            ),
          ),
          section("Fills", fills.length >= FILLS_MAX ? `Showing the newest ${FILLS_MAX}` : fills.length > 0 ? "Newest first" : null, grid("Fills", [["Time"], ["Symbol"], ["Side"], ["Quantity", true], ["Price", true]], fills.map((f) => [[timeOf(f.at, state.now), f.symbol, sideText(f.side), decimal(f.qty), decimal(f.price)], state.fresh.has(fillKey(f))]), "No fill yet.", stale)),
          section(
            "Touch",
            "Touch only: depth is not available",
            grid(
              "Touch",
              [["Symbol"], ["Bid", true], ["Bid size", true], ["Ask", true], ["Ask size", true], ["At", true]],
              state.watched.map((symbol) => {
                const q = state.quotes[symbol];
                return [[element("b", { text: symbol }), q ? decimal(q.bid) : q === null ? "No quote" : "…", q ? decimal(q.bid_size) : "unknown", q ? decimal(q.ask) : "unknown", q ? decimal(q.ask_size) : "unknown", q ? timeOf(q.at) : ""]];
              }),
              "No symbol held or worked: no touch to read.",
              stale,
            ),
            silent ? element("p", { class: "muted small", text: "No quote: the connector cannot prove a touch for that symbol. A missing quote is not a zero." }) : null,
          ),
          element("p", { class: "muted small foot", text: "Read only: this plugin cannot place, change or cancel an order, and nothing on this page acts. There is no profit and loss, because the snapshot has no mark price. Times are Vietnam time (UTC+7)." }),
        ),
      );
    },
  };
  return view;
}

function startPage() {
  let app = null;
  const view = createPage(document.getElementById("app"), () => app);
  const theme = (value) => {
    document.documentElement.dataset.theme = value === "dark" ? "dark" : "light";
  };
  vth.ui.onTheme(theme);
  app = createAccount(vth, view, { query: window.vthQuery || window.location.search, hidden: () => document.visibilityState === "hidden" });
  vth.ui.onRetry(() => app.retry());
  vth
    .hello()
    .then((hello) => theme(hello && hello.theme))
    .catch(() => {});
  setInterval(() => app.tick(), 5000);
  app.start();
}

if (typeof module !== "undefined") module.exports = { createAccount, decimal, dnseAccounts, fillKey, pacer, readAccount, sideText, statusText, timeOf, watchedOf, CALL_GAP_MS, EVERY_MS, SILENT_MS };
if (typeof window !== "undefined" && window.vth) startPage();
