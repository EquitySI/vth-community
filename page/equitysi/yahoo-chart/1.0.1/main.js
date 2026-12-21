"use strict";
// Yahoo chart: a dense candlestick chart. The first screen is read from a dataset of the host (vth.market.history);
// then ticks of Yahoo's UNOFFICIAL quote stream move the last bar. The only network path is the one WebSocket to
// STREAM_URL, it sends only the symbol the person typed, and the page's policy (the manifest's `connect`) allows
// nothing else. The top half of this file is pure (decoder, bars, back-off, connection) and is tested with
// `node --test`; the bottom half (the page) runs only inside the host's iframe.

const STREAM_URL = "wss://streamer.finance.yahoo.com/?version=2";
const MAX_BARS = 5000;
const MAX_MESSAGE_CHARS = 16384;
const BACKOFF_BASE_MS = 1000;
const BACKOFF_CAP_MS = 30000;
const SYMBOL = /^[A-Z0-9^][A-Z0-9.=^-]{0,19}$/;

/** The symbol as Yahoo spells it (upper case), or null when it is not a plausible symbol. Nothing else is ever sent. */
function normalizeSymbol(text) {
  const symbol = String(text ?? "").trim().toUpperCase();
  return SYMBOL.test(symbol) ? symbol : null;
}

// ---- the tick decoder: a Yahoo message is {"type":"pricing","message":"<base64 protobuf PricingData>"} ----------

const WIRE_VARINT = 0;
const WIRE_64 = 1;
const WIRE_LEN = 2;
const WIRE_32 = 5;

/** A varint at `at` as a BigInt, or null when it is cut off or longer than 10 bytes. */
function readVarint(bytes, at) {
  let value = 0n;
  for (let shift = 0n, i = at; i < bytes.length && i < at + 10; i += 1, shift += 7n) {
    value |= BigInt(bytes[i] & 0x7f) << shift;
    if ((bytes[i] & 0x80) === 0) return { value, next: i + 1 };
  }
  return null;
}

const zigzag = (value) => Number((value >> 1n) ^ -(value & 1n));

/** The fields of PricingData this chart uses. Unknown fields are skipped; a cut-off or malformed message gives null. */
function decodePricing(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const out = { id: null, price: null, time: null, dayVolume: null, change: null, changePercent: null };
  let at = 0;
  while (at < bytes.length) {
    const head = readVarint(bytes, at);
    if (!head) return null;
    at = head.next;
    const field = Number(head.value >> 3n);
    const wire = Number(head.value & 7n);
    if (field < 1) return null;
    if (wire === WIRE_VARINT) {
      const item = readVarint(bytes, at);
      if (!item) return null;
      at = item.next;
      if (field === 3) out.time = zigzag(item.value);
      else if (field === 9) out.dayVolume = zigzag(item.value);
    } else if (wire === WIRE_32) {
      if (at + 4 > bytes.length) return null;
      const number = view.getFloat32(at, true);
      at += 4;
      if (field === 2) out.price = number;
      else if (field === 8) out.changePercent = number;
      else if (field === 12) out.change = number;
    } else if (wire === WIRE_64) {
      if (at + 8 > bytes.length) return null;
      at += 8;
    } else if (wire === WIRE_LEN) {
      const size = readVarint(bytes, at);
      if (!size || size.value > BigInt(bytes.length - size.next)) return null;
      const end = size.next + Number(size.value);
      if (field === 1) out.id = new TextDecoder("utf-8", { fatal: false }).decode(bytes.subarray(size.next, end));
      at = end;
    } else {
      return null;
    }
  }
  return out;
}

const finite = (value) => (typeof value === "number" && Number.isFinite(value) ? value : null);
// A float32 carries about 7 digits: 189.3000030517578 is shown as 189.3.
const clean = (value) => (value === null ? null : Number(value.toPrecision(7)));

/** One tick `{id, price, time (ms), dayVolume, change, changePercent}` from the base64 `message`, or null. */
function decodeTick(base64, now = Date.now()) {
  if (typeof base64 !== "string" || base64.length === 0 || base64.length > MAX_MESSAGE_CHARS || !/^[A-Za-z0-9+/]+={0,2}$/.test(base64)) return null;
  let bytes;
  try {
    const raw = atob(base64);
    bytes = Uint8Array.from(raw, (char) => char.charCodeAt(0));
  } catch {
    return null;
  }
  const fields = decodePricing(bytes);
  const price = fields && finite(fields.price);
  if (!fields || !fields.id || price === null || price <= 0) return null;
  let time = finite(fields.time);
  // Yahoo sends milliseconds; a value that is only seconds long is read as seconds. No usable time: the receive time.
  if (time !== null && time > 0 && time < 1e11) time *= 1000;
  if (time === null || time <= 0) time = now;
  return {
    id: fields.id,
    price: clean(price),
    time,
    dayVolume: finite(fields.dayVolume),
    change: clean(finite(fields.change)),
    changePercent: clean(finite(fields.changePercent)),
  };
}

/** A tick from one websocket text message, or null (not a pricing message, too long, not JSON, not decodable). */
function parseMessage(text, now = Date.now()) {
  if (typeof text !== "string" || text.length > MAX_MESSAGE_CHARS) return null;
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    return null;
  }
  if (!data || data.type !== "pricing" || typeof data.message !== "string") return null;
  return decodeTick(data.message, now);
}

// ---- bars ----------------------------------------------------------------------------------------------------

const UNIT_MS = { m: 60000, h: 3600000, d: 86400000, w: 604800000 };

/** An interval such as "1m", "5m", "1h", "1d" in milliseconds; one minute when it is not understood. */
function intervalMs(interval) {
  const found = /^(\d{1,4})([mhdw])$/.exec(String(interval ?? ""));
  return found && Number(found[1]) > 0 ? Number(found[1]) * UNIT_MS[found[2]] : UNIT_MS.m;
}

/** The columnar answer of vth.market.history as bars `{t: end ms, o, h, l, c, v}`, oldest first. */
function barsFromColumns(columns) {
  const rows = [];
  const count = columns && Array.isArray(columns.datetime) ? columns.datetime.length : 0;
  for (let i = 0; i < count; i += 1) {
    const t = Date.parse(columns.datetime[i]);
    const [o, h, l, c, v] = ["open", "high", "low", "close", "volume"].map((key) => finite(columns[key] && columns[key][i]));
    if (Number.isFinite(t) && o !== null && h !== null && l !== null && c !== null) rows.push({ t, o, h, l, c, v: v ?? 0 });
  }
  return rows.sort((a, b) => a.t - b.t).slice(-MAX_BARS);
}

/** The bars of the history with the bars the stream built meanwhile: a bar with the same end is combined. */
function mergeBars(history, live) {
  const bars = history.slice();
  for (const bar of live) {
    const same = bars.find((item) => item.t === bar.t);
    if (!same) bars.push({ ...bar });
    else {
      same.h = Math.max(same.h, bar.h);
      same.l = Math.min(same.l, bar.l);
      same.c = bar.c;
      same.v = Math.max(same.v, bar.v);
    }
  }
  return bars.sort((a, b) => a.t - b.t).slice(-MAX_BARS);
}

/** Put a tick into `bars` (they end on the grid of the last bar). Returns true when a bar changed. */
function applyTick(bars, tick, ms, volume = 0) {
  const last = bars[bars.length - 1];
  const phase = last ? ((last.t % ms) + ms) % ms : 0;
  const end = Math.floor((tick.time - phase) / ms) * ms + phase + ms;
  if (last && end < last.t) return false;
  if (last && end === last.t) {
    last.h = Math.max(last.h, tick.price);
    last.l = Math.min(last.l, tick.price);
    last.c = tick.price;
    last.v += volume;
    return true;
  }
  bars.push({ t: end, o: tick.price, h: tick.price, l: tick.price, c: tick.price, v: volume });
  if (bars.length > MAX_BARS) bars.splice(0, bars.length - MAX_BARS);
  return true;
}

// ---- the connection: back-off retry --------------------------------------------------------------------------

/** The wait before retry number `attempt` (0, 1, 2 ...): 1 s, 2 s, 4 s ... at most 30 s, with up to 20 % jitter. */
function backoffMs(attempt, random = Math.random) {
  const base = Math.min(BACKOFF_CAP_MS, BACKOFF_BASE_MS * 2 ** Math.min(attempt, 10));
  return Math.round(Math.min(BACKOFF_CAP_MS, base * (0.8 + 0.4 * random())));
}

/**
 * The one stream. `setSymbol(symbol|null)` subscribes to that symbol (and to nothing else), `retryNow()` tries at once,
 * `close()` stops it. A lost connection is reported as `disconnected` and retried with back-off; the first message
 * after a connection resets the back-off. The environment is passed in so that a test can use a fake socket and clock.
 */
function createStream(options) {
  const { url, onTick, onStatus } = options;
  const Socket = options.WebSocket;
  const later = options.setTimeout;
  const stopTimer = options.clearTimeout;
  const random = options.random ?? Math.random;
  let socket = null;
  let subscribed = null;
  let timer = null;
  let attempt = 0;
  let symbol = null;
  let closed = false;
  let lastStatus = "";

  const status = (state, detail) => {
    const key = `${state}|${detail}`;
    if (key === lastStatus) return;
    lastStatus = key;
    onStatus({ state, detail });
  };
  const send = (message) => {
    if (socket && socket.readyState === 1) socket.send(JSON.stringify(message));
  };
  const follow = () => {
    if (subscribed === symbol) return;
    if (subscribed) send({ unsubscribe: [subscribed] });
    subscribed = symbol;
    if (symbol) send({ subscribe: [symbol] });
  };
  const drop = () => {
    const old = socket;
    socket = null;
    subscribed = null;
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
    drop();
    if (closed || !symbol) return;
    const wait = backoffMs(attempt, random);
    attempt += 1;
    status("disconnected", `${why}. Retrying in ${Math.round(wait / 1000)} s (attempt ${attempt}).`);
    timer = later(open, wait);
  };
  function open() {
    if (timer !== null) stopTimer(timer);
    timer = null;
    drop();
    if (closed || !symbol) return;
    let mine;
    try {
      mine = new Socket(url);
    } catch {
      lost("Could not open the stream");
      return;
    }
    socket = mine;
    status("running", `Connecting to the Yahoo stream for ${symbol}.`);
    mine.onopen = () => {
      if (socket !== mine) return;
      follow();
      status("running", `Connected, waiting for ticks of ${symbol}.`);
    };
    mine.onmessage = (event) => {
      if (socket !== mine) return;
      const tick = parseMessage(event.data, options.now ? options.now() : Date.now());
      attempt = 0;
      if (!tick || tick.id.toUpperCase() !== symbol) return;
      status("running", `Live: ${symbol}.`);
      onTick(tick);
    };
    mine.onerror = () => {
      if (socket === mine) lost("The Yahoo stream failed");
    };
    mine.onclose = () => {
      if (socket === mine) lost("The Yahoo stream closed");
    };
  }

  return {
    setSymbol(next) {
      if (next === symbol) return;
      symbol = next;
      if (!symbol) {
        if (timer !== null) stopTimer(timer);
        timer = null;
        drop();
        status("running", "Type a symbol to start.");
      } else if (socket && socket.readyState === 1) follow();
      else if (!socket) open();
      // A socket that is still connecting subscribes to the current symbol when it opens.
    },
    retryNow() {
      if (closed || !symbol) return;
      attempt = 0;
      if (socket && socket.readyState === 1) return;
      open();
    },
    close() {
      closed = true;
      if (timer !== null) stopTimer(timer);
      timer = null;
      drop();
    },
  };
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    STREAM_URL, normalizeSymbol, decodePricing, decodeTick, parseMessage, intervalMs, barsFromColumns, mergeBars, applyTick, backoffMs, createStream,
  };
}

// ---- the page (runs only in the host's iframe, where `window.vth` exists) ---------------------------------------

function startPage() {
  const vth = window.vth;
  const $ = (id) => document.getElementById(id);
  const input = $("symbol");
  const datasetSelect = $("dataset");
  const countSelect = $("count");
  const stateText = $("state");
  const note = $("note");
  const readout = $("readout");
  const canvas = $("chart");
  const plot = $("plot");
  const ctx = canvas.getContext("2d");
  const quiet = (promise) => Promise.resolve(promise).catch(() => undefined);

  const start = new URLSearchParams(window.vthQuery || "");
  const state = {
    symbol: null,
    datasets: [],
    dataset: null,
    userPickedDataset: start.has("dataset"),
    bars: [],
    ms: UNIT_MS.m,
    count: [60, 120, 240, 500].includes(Number(start.get("n"))) ? Number(start.get("n")) : 120,
    hover: null,
    lastDayVolume: null,
    load: 0,
  };
  countSelect.value = String(state.count);

  // -- number and time formats
  const fmtPrice = (x) => (x === null || x === undefined ? "–" : x.toLocaleString("en-US", { minimumFractionDigits: x >= 1 ? 2 : 4, maximumFractionDigits: x >= 10 ? 2 : x >= 1 ? 4 : 6 }));
  const fmtVolume = (v) => (v >= 1e9 ? `${(v / 1e9).toFixed(2)}B` : v >= 1e6 ? `${(v / 1e6).toFixed(2)}M` : v >= 1e3 ? `${(v / 1e3).toFixed(1)}K` : String(Math.round(v)));
  const pad = (n) => String(n).padStart(2, "0");
  const fmtTime = (end) => {
    if (state.ms >= UNIT_MS.d) {
      const day = new Date(end - 1);
      return `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}`;
    }
    const begin = new Date(end - state.ms);
    return `${begin.getFullYear()}-${pad(begin.getMonth() + 1)}-${pad(begin.getDate())} ${pad(begin.getHours())}:${pad(begin.getMinutes())}`;
  };

  // -- status shown in the host tab and in the toolbar
  const setStatus = ({ state: kind, detail }) => {
    stateText.textContent = kind === "running" ? detail : `Disconnected: ${detail}`;
    stateText.dataset.state = kind;
    quiet(vth.ui.setStatus({ state: kind, detail: String(detail).slice(0, 200) }));
  };

  const publishQuery = () => {
    const params = {};
    if (state.symbol) params.symbol = state.symbol;
    if (state.userPickedDataset && state.dataset) params.dataset = state.dataset.id;
    if (state.count !== 120) params.n = String(state.count);
    quiet(vth.ui.setQuery(params));
  };

  // -- the chart
  const css = () => {
    const style = getComputedStyle(document.documentElement);
    return (name) => style.getPropertyValue(name).trim();
  };
  const niceStep = (raw) => {
    const power = 10 ** Math.floor(Math.log10(raw));
    return [1, 2, 5, 10].map((m) => m * power).find((s) => s >= raw) ?? raw;
  };
  const TIME_AXIS = 16;
  const FONT = "11px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace";
  let AXIS = 62;
  const layout = () => {
    const w = plot.clientWidth;
    const h = plot.clientHeight;
    const visible = state.bars.slice(-state.count);
    // The price axis is as wide as its widest label.
    ctx.font = FONT;
    const widest = visible.reduce((most, bar) => Math.max(most, bar.h), 0);
    AXIS = Math.max(52, Math.ceil(ctx.measureText(fmtPrice(widest * 1.05)).width) + 14);
    const left = 4;
    const right = w - AXIS;
    const top = 6;
    const bottom = h - TIME_AXIS;
    const volumeTop = top + (bottom - top) * 0.82;
    const step = (right - left) / state.count;
    const first = state.count - visible.length;
    return { w, h, visible, left, right, top, bottom, volumeTop, step, first, xOf: (i) => left + (first + i + 0.5) * step };
  };

  const draw = () => {
    const dpr = window.devicePixelRatio || 1;
    const L = layout();
    if (L.w < 40 || L.h < 40) return;
    if (canvas.width !== Math.round(L.w * dpr) || canvas.height !== Math.round(L.h * dpr)) {
      canvas.width = Math.round(L.w * dpr);
      canvas.height = Math.round(L.h * dpr);
      canvas.style.width = `${L.w}px`;
      canvas.style.height = `${L.h}px`;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, L.w, L.h);
    ctx.font = FONT; // resizing the canvas reset it
    const color = css();
    ctx.textBaseline = "middle";
    if (L.visible.length === 0) {
      ctx.fillStyle = color("--muted");
      ctx.textAlign = "center";
      ctx.fillText(state.symbol ? "No bars yet. Waiting for history or ticks." : "Type a Yahoo symbol above (for example AAPL, BTC-USD, ^GSPC).", L.w / 2, L.h / 2);
      return;
    }
    let low = Math.min(...L.visible.map((b) => b.l));
    let high = Math.max(...L.visible.map((b) => b.h));
    const span = high - low || Math.abs(high) * 0.01 || 1;
    low -= span * 0.04;
    high += span * 0.04;
    const priceBottom = L.volumeTop - 6;
    const y = (price) => L.top + ((high - price) / (high - low)) * (priceBottom - L.top);

    // grid and price axis
    const gridStep = niceStep((high - low) / 5);
    ctx.textAlign = "left";
    ctx.lineWidth = 1;
    for (let price = Math.ceil(low / gridStep) * gridStep; price <= high; price += gridStep) {
      const gy = Math.round(y(price)) + 0.5;
      ctx.strokeStyle = color("--grid");
      ctx.beginPath();
      ctx.moveTo(L.left, gy);
      ctx.lineTo(L.right, gy);
      ctx.stroke();
      ctx.fillStyle = color("--muted");
      ctx.fillText(fmtPrice(price), L.right + 5, gy);
    }

    // volume
    const maxVolume = Math.max(...L.visible.map((b) => b.v), 0);
    const bodyWidth = Math.max(1, Math.floor(L.step * 0.7));
    L.visible.forEach((bar, i) => {
      const x = L.xOf(i);
      const up = bar.c >= bar.o;
      if (maxVolume > 0 && bar.v > 0) {
        const vh = ((L.bottom - L.volumeTop) * bar.v) / maxVolume;
        ctx.fillStyle = up ? color("--up-soft") : color("--down-soft");
        ctx.fillRect(Math.round(x - bodyWidth / 2), L.bottom - vh, bodyWidth, vh);
      }
      ctx.strokeStyle = ctx.fillStyle = up ? color("--up") : color("--down");
      ctx.beginPath();
      ctx.moveTo(Math.round(x) + 0.5, y(bar.h));
      ctx.lineTo(Math.round(x) + 0.5, y(bar.l));
      ctx.stroke();
      const top = y(Math.max(bar.o, bar.c));
      ctx.fillRect(Math.round(x - bodyWidth / 2), top, bodyWidth, Math.max(1, y(Math.min(bar.o, bar.c)) - top));
    });

    // last price
    const last = L.visible[L.visible.length - 1];
    const ly = Math.round(y(last.c)) + 0.5;
    ctx.setLineDash([3, 3]);
    ctx.strokeStyle = color("--accent");
    ctx.beginPath();
    ctx.moveTo(L.left, ly);
    ctx.lineTo(L.right, ly);
    ctx.stroke();
    ctx.setLineDash([]);
    const tag = (text, ty, fill) => {
      ctx.fillStyle = fill;
      ctx.fillRect(L.right + 1, ty - 7, AXIS - 2, 14);
      ctx.fillStyle = color("--tag-text");
      ctx.textAlign = "left";
      ctx.fillText(text, L.right + 5, ty);
    };
    tag(fmtPrice(last.c), ly, color("--accent"));

    // time axis
    ctx.fillStyle = color("--muted");
    ctx.textAlign = "center";
    const every = Math.max(1, Math.round(110 / L.step));
    for (let i = L.visible.length - 1; i >= 0; i -= every) {
      const x = L.xOf(i);
      if (x > 30 && x < L.right - 30) ctx.fillText(fmtTime(L.visible[i].t).slice(state.ms >= UNIT_MS.d ? 2 : 5), x, L.h - 7);
    }

    // hover: crosshair, with the price and the time of the pointer on the axes
    if (state.hover) {
      const { x, y: hy } = state.hover;
      const i = Math.floor((x - L.left) / L.step) - L.first;
      if (i >= 0 && i < L.visible.length) {
        const cx = Math.round(L.xOf(i)) + 0.5;
        ctx.strokeStyle = color("--crosshair");
        ctx.setLineDash([2, 3]);
        ctx.beginPath();
        ctx.moveTo(cx, L.top);
        ctx.lineTo(cx, L.bottom);
        if (hy >= L.top && hy <= priceBottom) {
          ctx.moveTo(L.left, Math.round(hy) + 0.5);
          ctx.lineTo(L.right, Math.round(hy) + 0.5);
        }
        ctx.stroke();
        ctx.setLineDash([]);
        if (hy >= L.top && hy <= priceBottom) tag(fmtPrice(high - ((hy - L.top) / (priceBottom - L.top)) * (high - low)), Math.round(hy), color("--tag"));
      }
    }
  };

  const showReadout = () => {
    const L = layout();
    let bar = L.visible[L.visible.length - 1];
    let index = L.visible.length - 1;
    if (state.hover) {
      const i = Math.floor((state.hover.x - L.left) / L.step) - L.first;
      if (i >= 0 && i < L.visible.length) {
        bar = L.visible[i];
        index = i;
      }
    }
    if (!bar) {
      readout.textContent = state.symbol ? `${state.symbol}  no bars yet` : "Enter a symbol";
      return;
    }
    const before = state.bars[state.bars.length - L.visible.length + index - 1] ?? null;
    const base = before ? before.c : bar.o;
    const change = bar.c - base;
    const sign = change >= 0 ? "+" : "−";
    const percent = base ? ` (${sign}${Math.abs((change / base) * 100).toFixed(2)}%)` : "";
    readout.replaceChildren();
    const cell = (label, value, cls) => {
      const el = document.createElement("span");
      el.className = `cell ${cls || ""}`;
      el.textContent = label ? `${label} ${value}` : value;
      readout.append(el);
    };
    cell("", `${state.symbol ?? ""} ${fmtTime(bar.t)}`, "when");
    cell("O", fmtPrice(bar.o));
    cell("H", fmtPrice(bar.h));
    cell("L", fmtPrice(bar.l));
    cell("C", fmtPrice(bar.c));
    cell("Δ", `${sign}${fmtPrice(Math.abs(change))}${percent}`, change >= 0 ? "up" : "down");
    cell("V", fmtVolume(bar.v));
    canvas.setAttribute("aria-label", `${state.symbol ?? "Chart"} candlesticks. ${readout.textContent}`);
  };
  const redraw = () => {
    draw();
    showReadout();
  };

  canvas.addEventListener("pointermove", (event) => {
    const rect = canvas.getBoundingClientRect();
    state.hover = { x: event.clientX - rect.left, y: event.clientY - rect.top };
    redraw();
  });
  canvas.addEventListener("pointerleave", () => {
    state.hover = null;
    redraw();
  });
  new ResizeObserver(redraw).observe(plot);

  // -- theme
  const applyTheme = (theme) => {
    document.documentElement.dataset.theme = theme === "dark" ? "dark" : "light";
    redraw();
  };
  if (window.matchMedia) applyTheme(window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  vth.ui.onTheme(applyTheme);

  // -- the stream: only the symbol the person typed goes to Yahoo
  const stream = createStream({
    url: STREAM_URL,
    WebSocket: window.WebSocket,
    setTimeout: window.setTimeout.bind(window),
    clearTimeout: window.clearTimeout.bind(window),
    onStatus: setStatus,
    onTick: (tick) => {
      let volume = 0;
      if (tick.dayVolume !== null) {
        if (state.lastDayVolume !== null && tick.dayVolume > state.lastDayVolume) volume = tick.dayVolume - state.lastDayVolume;
        state.lastDayVolume = tick.dayVolume;
      }
      if (applyTick(state.bars, tick, state.ms, volume)) redraw();
    },
  });
  vth.ui.onRetry(() => stream.retryNow());

  // -- history: the first screen
  const sameSymbol = (dataset, symbol) => dataset.symbols.find((name) => name.toUpperCase() === symbol);
  const chooseDataset = (symbol) => {
    if (state.userPickedDataset && state.dataset) return state.dataset;
    return state.datasets.find((d) => sameSymbol(d, symbol)) ?? state.dataset ?? state.datasets[0] ?? null;
  };

  const load = async (symbol) => {
    const token = ++state.load;
    state.symbol = symbol;
    state.bars = [];
    state.lastDayVolume = null;
    input.value = symbol ?? "";
    stream.setSymbol(symbol);
    if (!symbol) {
      // The tab shows a state from the first render, before a symbol is open.
      setStatus({ state: "running", detail: "Type a symbol to start." });
      redraw();
      return;
    }
    quiet(vth.ui.setTitle(`${symbol} · Yahoo chart`));
    state.dataset = chooseDataset(symbol);
    datasetSelect.value = state.dataset ? state.dataset.id : "";
    const name = state.dataset && sameSymbol(state.dataset, symbol);
    state.ms = name ? intervalMs(state.dataset.interval) : UNIT_MS.m;
    note.textContent = "";
    if (name) {
      try {
        const columns = await vth.market.history({ dataset: state.dataset.id, symbols: [name], limit: 1000 });
        if (token !== state.load) return;
        state.bars = mergeBars(barsFromColumns(columns), state.bars);
      } catch (error) {
        note.textContent = `History failed: ${error && error.message ? error.message : error}`;
      }
    } else if (state.dataset) {
      note.textContent = `${symbol} is not in dataset ${state.dataset.id}: live ticks only, in one-minute bars.`;
    } else {
      note.textContent = "No dataset: live ticks only, in one-minute bars.";
    }
    redraw();
  };

  const openSymbol = () => {
    const symbol = normalizeSymbol(input.value);
    if (!symbol) {
      input.setAttribute("aria-invalid", "true");
      note.textContent = "A symbol is letters, digits and . - = ^ (at most 20), for example AAPL or BTC-USD.";
      return;
    }
    input.removeAttribute("aria-invalid");
    load(symbol).then(publishQuery);
  };
  $("go").addEventListener("click", openSymbol);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") openSymbol();
  });
  datasetSelect.addEventListener("change", () => {
    state.userPickedDataset = true;
    state.dataset = state.datasets.find((d) => d.id === datasetSelect.value) ?? null;
    if (state.symbol) load(state.symbol).then(publishQuery);
  });
  countSelect.addEventListener("change", () => {
    state.count = Number(countSelect.value);
    publishQuery();
    redraw();
  });

  // -- start
  (async () => {
    try {
      applyTheme((await vth.hello()).theme);
    } catch {
      // keep the theme taken from the browser
    }
    try {
      state.datasets = await vth.market.datasets();
    } catch {
      state.datasets = [];
    }
    for (const dataset of state.datasets) {
      const option = document.createElement("option");
      option.value = dataset.id;
      option.textContent = `${dataset.id} · ${dataset.interval}`;
      datasetSelect.append(option);
    }
    if (state.datasets.length === 0) datasetSelect.disabled = true;
    state.dataset = state.datasets.find((d) => d.id === start.get("dataset")) ?? null;
    state.userPickedDataset = state.dataset !== null;
    await load(normalizeSymbol(start.get("symbol")));
  })();
}

if (typeof window !== "undefined" && window.vth) startPage();
