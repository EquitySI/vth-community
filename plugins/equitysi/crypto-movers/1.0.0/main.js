"use strict";
// Crypto movers: the 24 h top gainers and losers of Binance's spot USDT pairs and the 20 most active, live from
// Binance's public all-market mini-ticker stream. The only network path is one WebSocket to STREAM_URL; the plugin
// never sends a message on it, so what reaches Binance is the stream name in the address (!miniTicker@arr) and what any
// websocket shows (the IP address and the user agent). No symbol list, account, key or vth data. The page's policy (the
// manifest's `connect`) allows nothing else. It draws at most twice a second and retries a lost stream with back-off.
// The top half of this file is pure and is tested with `node --test`; the bottom half runs only in the host's frame.

const ORIGIN = "wss://stream.binance.com:9443";
const STREAM = "!miniTicker@arr";
const STREAM_URL = `${ORIGIN}/ws/${STREAM}`;
const TOP = 20;
const RENDER_MIN_MS = 500;
const BACKOFF_BASE_MS = 1000;
const BACKOFF_CAP_MS = 30000;
// An open stream that says nothing for this long is treated as lost (Binance sends about one message a second).
const SILENCE_MS = 30000;
const MAX_MESSAGE_CHARS = 2000000;
const UNKNOWN = "unknown";

const isNumber = (value) => typeof value === "number" && Number.isFinite(value);

/** Only spot USDT pairs count: BTCUSDT, not BTCUSDC or USDTTRY. */
const isSpotUsdt = (symbol) => typeof symbol === "string" && /^[A-Z0-9]{1,20}USDT$/.test(symbol);

/** One mini-ticker `{e, E, s, c, o, h, l, v, q}` as a pair `{symbol, price, open, high, low, change, volume, quote_volume, at}`, or null. */
function pairOf(ticker) {
  if (!ticker || ticker.e !== "24hrMiniTicker" || !isSpotUsdt(ticker.s)) return null;
  const [price, open, high, low, volume, quote] = [ticker.c, ticker.o, ticker.h, ticker.l, ticker.v, ticker.q].map(Number);
  if (![price, open, volume, quote].every(isNumber) || price <= 0 || open <= 0) return null;
  return {
    symbol: ticker.s,
    price,
    open,
    high: isNumber(high) ? high : null,
    low: isNumber(low) ? low : null,
    change: (price - open) / open,
    volume,
    quote_volume: quote,
    at: isNumber(ticker.E) ? ticker.E : null,
  };
}

/** The pairs of one stream message (a JSON array of mini-tickers), or null when it is not one. */
function parseMessage(text) {
  if (typeof text !== "string" || text.length > MAX_MESSAGE_CHARS) return null;
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    return null;
  }
  if (!Array.isArray(data)) return null;
  const out = [];
  for (const ticker of data) {
    const pair = pairOf(ticker);
    if (pair) out.push(pair);
  }
  return out;
}

/** Merge a message into the map of pairs: the stream sends only the pairs that changed, so the others are kept. */
function mergePairs(map, pairs) {
  for (const pair of pairs) map.set(pair.symbol, pair);
  return map;
}

/** The three tables: the 20 largest gains, the 20 largest losses, and the 20 largest 24 h traded values in USDT. */
function moversOf(pairs) {
  const list = [...pairs];
  const byChange = [...list].sort((a, b) => b.change - a.change || a.symbol.localeCompare(b.symbol));
  return {
    gainers: byChange.filter((pair) => pair.change > 0).slice(0, TOP),
    losers: byChange.filter((pair) => pair.change < 0).reverse().slice(0, TOP),
    active: [...list].sort((a, b) => b.quote_volume - a.quote_volume || a.symbol.localeCompare(b.symbol)).slice(0, TOP),
  };
}

/** BTCUSDT is BTC. */
const baseOf = (symbol) => (symbol.length > 4 && symbol.endsWith("USDT") ? symbol.slice(0, -4) : symbol);

function formatPrice(value) {
  if (!isNumber(value)) return UNKNOWN;
  const decimals = value >= 1000 ? 2 : value >= 1 ? 3 : value >= 0.01 ? 5 : 8;
  return value.toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
}

/** A change with its sign and arrow, so that colour is never the only signal. */
function formatChange(value) {
  if (!isNumber(value)) return UNKNOWN;
  const percent = (value * 100).toFixed(2);
  return value > 0 ? `▲ +${percent} %` : value < 0 ? `▼ ${percent} %` : `${percent} %`;
}

const formatValue = (value) => (isNumber(value) ? new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(value) : UNKNOWN);

/** The hover text of a row: every figure of the pair. */
function pairText(pair) {
  return `${pair.symbol}: last ${formatPrice(pair.price)}, 24 h open ${formatPrice(pair.open)}, high ${formatPrice(pair.high)}, low ${formatPrice(pair.low)}, ${formatChange(pair.change)}, volume ${formatValue(pair.volume)} ${baseOf(pair.symbol)}, value ${formatValue(pair.quote_volume)} USDT`;
}

/** Whether a draw may happen now: the last one was at least 500 ms ago (at most two a second). */
const mayRender = (lastAt, now) => lastAt === null || now - lastAt >= RENDER_MIN_MS;

/** The wait before retry number `attempt` (0, 1, 2 ...): 1 s, 2 s, 4 s ... at most 30 s, with up to 20 % jitter. */
function backoffMs(attempt, random = Math.random) {
  const base = Math.min(BACKOFF_CAP_MS, BACKOFF_BASE_MS * 2 ** Math.min(attempt, 10));
  return Math.round(Math.min(BACKOFF_CAP_MS, base * (0.8 + 0.4 * random())));
}

/**
 * The one stream. `start()` connects, `retryNow()` tries again at once, `close()` stops for good. A lost connection
 * (an error, a close, a socket that cannot be made, or 30 s of silence) is reported as `disconnected` and retried with
 * back-off; the first message after a connection resets the back-off. The plugin never calls `send` on the socket.
 * The environment is passed in so that a test can use a fake socket and clock.
 */
function createStream(options) {
  const { url, onPairs, onStatus } = options;
  const Socket = options.WebSocket;
  const later = options.setTimeout;
  const stopTimer = options.clearTimeout;
  const random = options.random ?? Math.random;
  const now = options.now ?? Date.now;
  let socket = null;
  let retry = null;
  let watchdog = null;
  let attempt = 0;
  let closed = false;
  let lastStatus = "";

  const status = (state, detail) => {
    const key = `${state}|${detail}`;
    if (key === lastStatus) return;
    lastStatus = key;
    onStatus({ state, detail });
  };
  const clear = () => {
    if (retry !== null) stopTimer(retry);
    if (watchdog !== null) stopTimer(watchdog);
    retry = watchdog = null;
  };
  const drop = () => {
    const old = socket;
    socket = null;
    if (old) {
      old.onopen = old.onmessage = old.onclose = old.onerror = null;
      try {
        old.close();
      } catch {
        // already closed
      }
    }
  };
  const lost = (why) => {
    clear();
    drop();
    if (closed) return;
    const wait = backoffMs(attempt, random);
    attempt += 1;
    status("disconnected", `${why}. Retrying in ${Math.round(wait / 1000)} s (attempt ${attempt}).`);
    retry = later(open, wait);
  };
  const guard = (mine) => {
    if (watchdog !== null) stopTimer(watchdog);
    watchdog = later(() => {
      if (socket === mine) lost("The Binance stream went silent");
    }, SILENCE_MS);
  };
  function open() {
    clear();
    drop();
    if (closed) return;
    let mine;
    try {
      mine = new Socket(url);
    } catch {
      lost("Could not open the Binance stream");
      return;
    }
    socket = mine;
    status("running", "Connecting to the Binance stream.");
    guard(mine);
    mine.onopen = () => {
      if (socket !== mine) return;
      status("running", "Connected, waiting for the first tickers.");
    };
    mine.onmessage = (event) => {
      if (socket !== mine) return;
      guard(mine);
      const pairs = parseMessage(event.data);
      if (pairs === null) return;
      attempt = 0;
      status("running", "Live: Binance spot USDT pairs, 24 h.");
      onPairs(pairs, now());
    };
    mine.onerror = () => {
      if (socket === mine) lost("The Binance stream failed");
    };
    mine.onclose = () => {
      if (socket === mine) lost("The Binance stream closed");
    };
  }

  return {
    start() {
      if (!closed && socket === null && retry === null) open();
    },
    retryNow() {
      if (closed) return;
      attempt = 0;
      if (socket && socket.readyState === 1) return;
      open();
    },
    close() {
      closed = true;
      clear();
      drop();
    },
  };
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    ORIGIN, STREAM, STREAM_URL, TOP, UNKNOWN, SILENCE_MS, isSpotUsdt, pairOf, parseMessage, mergePairs, moversOf, baseOf, formatPrice, formatChange,
    formatValue, pairText, mayRender, backoffMs, createStream,
  };
}

// ---- the page (runs only in the host's frame, where `window.vth` exists) ------------------------------------------

function startPage() {
  const vth = window.vth;
  const $ = (id) => document.getElementById(id);
  const quiet = (promise) => Promise.resolve(promise).catch(() => undefined);
  const state = { pairs: new Map(), updatedAt: null, live: false, lastDraw: null, drawTimer: null };

  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };

  const fill = (id, rows, last) => {
    const tbody = el("tbody");
    for (const pair of rows) {
      const tr = el("tr");
      tr.title = pairText(pair);
      const change = el("td", `n num ${pair.change > 0 ? "up" : pair.change < 0 ? "down" : ""}`, formatChange(pair.change));
      tr.append(el("td", "sym", baseOf(pair.symbol)), el("td", "n num", formatPrice(pair.price)), last === "value" ? el("td", "n num", formatValue(pair.quote_volume)) : change);
      tbody.append(tr);
    }
    if (rows.length === 0) {
      const tr = el("tr");
      const td = el("td", "muted", "None yet.");
      td.colSpan = 3;
      tr.append(td);
      tbody.append(tr);
    }
    $(id).querySelector("tbody").replaceWith(tbody);
  };

  const draw = () => {
    state.drawTimer = null;
    state.lastDraw = Date.now();
    const movers = moversOf(state.pairs.values());
    fill("gainers", movers.gainers, "change");
    fill("losers", movers.losers, "change");
    fill("active", movers.active, "value");
    $("count").textContent = `${state.pairs.size} spot USDT pairs`;
    $("updated").textContent = state.updatedAt === null ? "No message yet" : `Last update ${new Date(state.updatedAt).toLocaleTimeString()}`;
    $("tables").hidden = state.pairs.size === 0;
    $("waiting").hidden = state.pairs.size > 0;
  };

  // At most two draws a second, however fast the stream sends.
  const schedule = () => {
    if (state.drawTimer !== null) return;
    const wait = mayRender(state.lastDraw, Date.now()) ? 0 : 500 - (Date.now() - state.lastDraw);
    state.drawTimer = setTimeout(draw, wait);
  };

  const setLive = (live) => {
    state.live = live;
    $("live").textContent = live ? "Live" : "Not live";
    $("live").classList.toggle("off", !live);
    document.body.classList.toggle("stale", !live);
  };

  const stream = createStream({
    url: STREAM_URL,
    WebSocket: window.WebSocket,
    setTimeout: window.setTimeout.bind(window),
    clearTimeout: window.clearTimeout.bind(window),
    onStatus: ({ state: kind, detail }) => {
      $("state").textContent = detail;
      $("state").dataset.state = kind;
      setLive(kind === "running" && state.updatedAt !== null && detail.startsWith("Live"));
      quiet(vth.ui.setStatus({ state: kind, detail: String(detail).slice(0, 200) }));
    },
    onPairs: (pairs, at) => {
      mergePairs(state.pairs, pairs);
      state.updatedAt = at;
      if (!state.live) setLive(true);
      schedule();
    },
  });

  $("source").textContent = `${ORIGIN}, stream ${STREAM}`;
  vth.ui.onRetry(() => stream.retryNow());
  vth.ui.onTheme((theme) => {
    document.documentElement.dataset.theme = theme === "dark" ? "dark" : "light";
  });
  draw();
  stream.start();
  quiet(vth.hello()).then((hello) => {
    if (hello && hello.theme) document.documentElement.dataset.theme = hello.theme === "dark" ? "dark" : "light";
  });
}

if (typeof window !== "undefined" && window.vth) startPage();
