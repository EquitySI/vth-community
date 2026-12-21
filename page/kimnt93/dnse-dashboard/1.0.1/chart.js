"use strict";
// The bars and the charts of the DNSE plugins: pure helpers (Vietnam time, the intervals made from the dataset's bars,
// number words) and two canvas drawings (candles with volume, a line). Nothing here talks to the host. The page loads it
// before main.js; node's tests require it.

var DnseChart = (function () {
  const ICT_MS = 7 * 3600 * 1000;
  const MINUTE = 60 * 1000;
  const DAY = 24 * 60 * MINUTE;
  /** The intervals a chart offers. Each is made from the dataset's own bars: 1-minute bars give all five, daily bars 1D. */
  const INTERVALS = ["1m", "5m", "15m", "1h", "1D"];
  const STEP = { "1m": MINUTE, "5m": 5 * MINUTE, "15m": 15 * MINUTE, "1h": 60 * MINUTE, "1D": DAY };

  const two = (value) => String(value).padStart(2, "0");

  /** The parts of a UTC time in Vietnam time (UTC+7, no daylight saving). */
  function ict(ms) {
    const at = new Date(ms + ICT_MS);
    return {
      date: `${at.getUTCFullYear()}-${two(at.getUTCMonth() + 1)}-${two(at.getUTCDate())}`,
      minute: `${two(at.getUTCHours())}:${two(at.getUTCMinutes())}`,
      clock: `${two(at.getUTCHours())}:${two(at.getUTCMinutes())}:${two(at.getUTCSeconds())}`,
      weekday: at.getUTCDay(),
      minutes: at.getUTCHours() * 60 + at.getUTCMinutes(),
    };
  }
  /** `14:31` */
  const minuteOf = (ms) => ict(ms).minute;
  /** `14:31:07` */
  const clockOf = (ms) => ict(ms).clock;
  /** `2026-12-04 14:31` */
  const dateTimeOf = (ms) => `${ict(ms).date} ${ict(ms).minute}`;
  /** `12-04 14:31`, for an axis and a coverage line. */
  const shortOf = (ms) => dateTimeOf(ms).slice(5);

  /** Whether the Vietnamese exchanges trade at `ms`: Monday to Friday, 09:00 to 11:30 and 13:00 to 14:45 Vietnam time. */
  function sessionOpen(ms) {
    const at = ict(ms);
    if (at.weekday === 0 || at.weekday === 6) return false;
    return (at.minutes >= 9 * 60 && at.minutes <= 11 * 60 + 30) || (at.minutes >= 13 * 60 && at.minutes <= 14 * 60 + 45);
  }

  /** The bars of one symbol in a columnar `vth.market.history` answer, oldest first, as `{end, open, high, low, close,
   * volume}` with `end` in milliseconds (the host's datetime is the bar's end). A row with a price that is not a finite
   * number is left out. */
  function barsOf(history, symbol) {
    const out = [];
    const rows = history && Array.isArray(history.datetime) ? history.datetime.length : 0;
    for (let row = 0; row < rows; row += 1) {
      if (history.symbol[row] !== symbol) continue;
      const bar = {
        end: Date.parse(history.datetime[row]),
        open: history.open[row],
        high: history.high[row],
        low: history.low[row],
        close: history.close[row],
        volume: history.volume[row],
      };
      if ([bar.end, bar.open, bar.high, bar.low, bar.close].every(Number.isFinite)) {
        if (!Number.isFinite(bar.volume)) bar.volume = 0;
        out.push(bar);
      }
    }
    return out.sort((a, b) => a.end - b.end);
  }

  /** A `bar` event of `vth.market.subscribe` (`{symbol, interval, end, open, ...}`) as a bar, or null. */
  function barOfEvent(event) {
    if (!event || typeof event.symbol !== "string") return null;
    const bar = { end: Date.parse(event.end), open: event.open, high: event.high, low: event.low, close: event.close, volume: event.volume };
    if (![bar.end, bar.open, bar.high, bar.low, bar.close].every(Number.isFinite)) return null;
    if (!Number.isFinite(bar.volume)) bar.volume = 0;
    return bar;
  }

  /** `bars` with `bar` in its place: a bar with the same end replaces the old one (a growing bar is re-sent), a newer
   * one is added at the end, an older one goes where it belongs. Returns a new array, oldest first, at most `keep`. */
  function upsert(bars, bar, keep) {
    const out = bars.slice();
    let at = out.length;
    while (at > 0 && out[at - 1].end > bar.end) at -= 1;
    if (at > 0 && out[at - 1].end === bar.end) out[at - 1] = bar;
    else out.splice(at, 0, bar);
    return out.length > keep ? out.slice(out.length - keep) : out;
  }

  /** What the prices of a series are divided by to read in index points: 100,000 for a VN30 future the core stored as
   * the value of one contract in VND (its default scale for the futures market), else 1. Read from the bars: a future
   * quoted at 100,000 or more cannot be in points. */
  function pointsScale(kind, bars) {
    if (kind !== "future" || bars.length === 0) return 1;
    const closes = bars.map((bar) => bar.close).sort((a, b) => a - b);
    return closes[Math.floor(closes.length / 2)] >= 100000 ? 100000 : 1;
  }

  /** `bars` with the prices divided by `factor` (the volume unchanged). */
  function scaled(bars, factor) {
    if (factor === 1) return bars;
    return bars.map((bar) => ({ ...bar, open: bar.open / factor, high: bar.high / factor, low: bar.low / factor, close: bar.close / factor }));
  }

  /** Which intervals can be made from a dataset whose own interval is `base` (`1m` or `1d`). */
  function intervalsFor(base) {
    return base === "1m" ? INTERVALS.slice() : ["1D"];
  }

  /** `bars` of the dataset interval `base` as bars of `interval`. A minute or hour bar ends on its boundary (09:05 for
   * the 5-minute bar of 09:01 to 09:05); a day is the Vietnam date of its bars and ends at its last bar. The open is the
   * first bar's, the close the last one's, the high and low the extremes and the volume the sum. Null when `interval`
   * cannot be made from `base`. */
  function resample(bars, interval, base) {
    if (!intervalsFor(base).includes(interval)) return null;
    if ((base === "1m" && interval === "1m") || (base === "1d" && interval === "1D")) return bars.slice();
    const day = interval === "1D";
    const step = STEP[interval];
    const out = [];
    let key = null;
    for (const bar of bars) {
      const next = day ? Math.floor((bar.end - 1 + ICT_MS) / DAY) : Math.ceil(bar.end / step);
      const last = out[out.length - 1];
      if (key === next && last) {
        last.high = Math.max(last.high, bar.high);
        last.low = Math.min(last.low, bar.low);
        last.close = bar.close;
        last.volume += bar.volume;
        last.count += 1;
        if (day) last.end = bar.end;
      } else {
        key = next;
        out.push({ end: day ? bar.end : next * step, open: bar.open, high: bar.high, low: bar.low, close: bar.close, volume: bar.volume, count: 1 });
      }
    }
    return out;
  }

  /** A price: two decimals under 10,000 (an index, a future in points), none from 10,000 (a share in VND). */
  function price(value) {
    if (!Number.isFinite(value)) return "unknown";
    const decimals = Math.abs(value) >= 10000 ? 0 : 2;
    return value.toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
  }

  /** A count with separators: `1,275`. */
  const count = (value) => (Number.isFinite(value) ? Math.round(value).toLocaleString("en-US") : "unknown");

  /** A volume, short: `8K`, `1.2M`. */
  function volume(value) {
    if (!Number.isFinite(value)) return "unknown";
    if (Math.abs(value) < 1000) return String(Math.round(value));
    return value.toLocaleString("en-US", { notation: "compact", maximumFractionDigits: 1 });
  }

  /** A signed number, `+7.20`, `-2.70`, `0.00`. */
  function signed(value, decimals) {
    const places = decimals === undefined ? 2 : decimals;
    const text = Math.abs(value).toLocaleString("en-US", { minimumFractionDigits: places, maximumFractionDigits: places });
    return `${value > 0 ? "+" : value < 0 ? "-" : ""}${text}`;
  }

  /** A fraction as a signed percent: 0.0039 is `+0.39 %`. */
  const percent = (fraction) => `${signed(fraction * 100)} %`;

  /** "Updated 40 s ago", "Updated 3 min ago", "Updated 2 h ago". */
  function ago(seconds) {
    if (seconds < 60) return `Updated ${Math.max(0, Math.round(seconds))} s ago`;
    const minutes = Math.round(seconds / 60);
    return minutes < 60 ? `Updated ${minutes} min ago` : `Updated ${Math.round(minutes / 60)} h ago`;
  }

  /** Round numbers between `low` and `high` for an axis, about `wanted` of them. */
  function ticks(low, high, wanted) {
    if (!(high > low)) return [low];
    const raw = (high - low) / Math.max(1, wanted);
    const power = 10 ** Math.floor(Math.log10(raw));
    const unit = [1, 2, 2.5, 5, 10].map((m) => m * power).find((m) => m >= raw) || raw;
    const out = [];
    for (let value = Math.ceil(low / unit) * unit; value <= high + unit * 1e-9; value += unit) out.push(Number(value.toFixed(10)));
    return out;
  }

  /** The colours of the page, read from its CSS variables so the charts follow the theme. */
  function palette(element) {
    const style = getComputedStyle(element);
    const read = (name, fallback) => (style.getPropertyValue(name) || "").trim() || fallback;
    return {
      text: read("--muted", "#666"),
      grid: read("--grid", "#ddd"),
      up: read("--up", "#1a7f37"),
      down: read("--down", "#cf222e"),
      volume: read("--volume", "#999"),
      cross: read("--cross", "#444"),
      line: read("--line", "#1f6feb"),
      line2: read("--line-2", "#b7791f"),
      zero: read("--zero", "#999"),
    };
  }

  /** A canvas sized to its box at the screen's pixel ratio; returns its 2D context and the box, or null before layout. */
  function fit(canvas) {
    const box = canvas.getBoundingClientRect();
    const width = Math.max(0, Math.floor(box.width));
    const height = Math.max(0, Math.floor(box.height));
    const ratio = (typeof window !== "undefined" && window.devicePixelRatio) || 1;
    if (canvas.width !== Math.round(width * ratio)) canvas.width = Math.round(width * ratio);
    if (canvas.height !== Math.round(height * ratio)) canvas.height = Math.round(height * ratio);
    const context = canvas.getContext("2d");
    if (!context || width === 0 || height === 0) return null;
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, width, height);
    context.font = "11px system-ui, sans-serif";
    return { context, width, height };
  }

  const AXIS = 56;
  const BOTTOM = 18;

  /** Where the bars sit on a canvas `width` wide: the slot of each bar, from the left edge of the plot. */
  function layout(width, n) {
    const plot = Math.max(1, width - AXIS - 8);
    const step = n > 0 ? plot / n : plot;
    return { left: AXIS, plot, step, at: (index) => AXIS + step * (index + 0.5), index: (x) => Math.min(n - 1, Math.max(0, Math.floor((x - AXIS) / step))) };
  }

  function xLabels(context, place, ends, n, y, colour) {
    context.fillStyle = colour;
    context.textBaseline = "top";
    const marks = n > 2 ? [0, Math.floor((n - 1) / 2), n - 1] : n === 2 ? [0, 1] : n === 1 ? [0] : [];
    for (const [k, index] of marks.entries()) {
      context.textAlign = k === 0 ? "left" : k === marks.length - 1 ? "right" : "center";
      const x = k === 0 ? place.left : k === marks.length - 1 ? place.left + place.plot : place.at(index);
      context.fillText(shortOf(ends[index]), x, y);
    }
  }

  /** Candles with the volume under them. Hollow: closed at or above its open; filled: closed below. `point` is the index
   * of the bar the cross-hair is on, or -1. Returns the layout, for pointing. */
  function drawCandles(canvas, bars, point) {
    const area = fit(canvas);
    if (area === null) return null;
    const { context, width, height } = area;
    const colours = palette(canvas);
    const n = bars.length;
    const place = layout(width, n);
    const volumeHeight = Math.max(24, Math.round(height * 0.2));
    const priceTop = 6;
    const priceBottom = height - BOTTOM - volumeHeight - 8;
    const volumeTop = priceBottom + 8;
    const volumeBottom = height - BOTTOM;
    if (n === 0) return place;
    let low = Infinity;
    let high = -Infinity;
    let most = 0;
    for (const bar of bars) {
      low = Math.min(low, bar.low);
      high = Math.max(high, bar.high);
      most = Math.max(most, bar.volume);
    }
    if (high === low) {
      high += 1;
      low -= 1;
    }
    const y = (value) => priceTop + ((high - value) / (high - low)) * (priceBottom - priceTop);
    context.strokeStyle = colours.grid;
    context.fillStyle = colours.text;
    context.lineWidth = 1;
    context.textAlign = "right";
    context.textBaseline = "middle";
    for (const value of ticks(low, high, 4)) {
      const at = Math.round(y(value)) + 0.5;
      context.beginPath();
      context.moveTo(place.left, at);
      context.lineTo(place.left + place.plot, at);
      context.stroke();
      context.fillText(price(value).replace(/\.00$/, ""), place.left - 6, at);
    }
    context.textBaseline = "top";
    if (most > 0) context.fillText(volume(most), place.left - 6, volumeTop);
    const body = Math.max(1, Math.min(9, place.step * 0.7));
    for (let index = 0; index < n; index += 1) {
      const bar = bars[index];
      const x = Math.round(place.at(index)) + 0.5;
      const rising = bar.close >= bar.open;
      context.strokeStyle = rising ? colours.up : colours.down;
      context.fillStyle = rising ? colours.up : colours.down;
      context.beginPath();
      context.moveTo(x, y(bar.high));
      context.lineTo(x, y(bar.low));
      context.stroke();
      const top = y(Math.max(bar.open, bar.close));
      const tall = Math.max(1, y(Math.min(bar.open, bar.close)) - top);
      if (rising && body > 2) context.strokeRect(x - body / 2, top, body, tall);
      else context.fillRect(x - body / 2, top, body, tall);
      const v = most > 0 ? (bar.volume / most) * (volumeBottom - volumeTop) : 0;
      context.fillStyle = colours.volume;
      context.fillRect(x - body / 2, volumeBottom - v, body, v);
    }
    xLabels(context, place, bars.map((bar) => bar.end), n, volumeBottom + 3, colours.text);
    if (point >= 0 && point < n) {
      const x = Math.round(place.at(point)) + 0.5;
      context.strokeStyle = colours.cross;
      context.beginPath();
      context.moveTo(x, priceTop);
      context.lineTo(x, volumeBottom);
      context.stroke();
    }
    return place;
  }

  /** A line of `points` (`{end, value}`) with a dashed zero line when zero is in range. */
  function drawLine(canvas, points, colourName, point) {
    const area = fit(canvas);
    if (area === null) return null;
    const { context, width, height } = area;
    const colours = palette(canvas);
    const n = points.length;
    const place = layout(width, n);
    if (n === 0) return place;
    let low = Infinity;
    let high = -Infinity;
    for (const p of points) {
      low = Math.min(low, p.value);
      high = Math.max(high, p.value);
    }
    const pad = (high - low) * 0.1 || Math.abs(high) * 0.1 || 1;
    low -= pad;
    high += pad;
    const top = 6;
    const bottom = height - BOTTOM;
    const y = (value) => top + ((high - value) / (high - low)) * (bottom - top);
    context.lineWidth = 1;
    context.textAlign = "right";
    context.textBaseline = "middle";
    context.fillStyle = colours.text;
    context.strokeStyle = colours.grid;
    for (const value of ticks(low, high, 3)) {
      const at = Math.round(y(value)) + 0.5;
      context.beginPath();
      context.moveTo(place.left, at);
      context.lineTo(place.left + place.plot, at);
      context.stroke();
      context.fillText(signed(value, Math.abs(high - low) < 10 ? 1 : 0), place.left - 6, at);
    }
    if (low < 0 && high > 0) {
      context.strokeStyle = colours.zero;
      context.setLineDash([4, 4]);
      context.beginPath();
      context.moveTo(place.left, Math.round(y(0)) + 0.5);
      context.lineTo(place.left + place.plot, Math.round(y(0)) + 0.5);
      context.stroke();
      context.setLineDash([]);
    }
    context.strokeStyle = colours[colourName] || colours.line;
    context.lineWidth = 1.5;
    context.beginPath();
    points.forEach((p, index) => {
      if (index === 0) context.moveTo(place.at(index), y(p.value));
      else context.lineTo(place.at(index), y(p.value));
    });
    context.stroke();
    xLabels(context, place, points.map((p) => p.end), n, bottom + 3, colours.text);
    if (point >= 0 && point < n) {
      const x = Math.round(place.at(point)) + 0.5;
      context.strokeStyle = colours.cross;
      context.lineWidth = 1;
      context.beginPath();
      context.moveTo(x, top);
      context.lineTo(x, bottom);
      context.stroke();
    }
    return place;
  }

  return {
    ICT_MS,
    INTERVALS,
    STEP,
    ago,
    barOfEvent,
    barsOf,
    clockOf,
    count,
    dateTimeOf,
    drawCandles,
    drawLine,
    intervalsFor,
    minuteOf,
    percent,
    pointsScale,
    price,
    resample,
    scaled,
    sessionOpen,
    shortOf,
    signed,
    ticks,
    upsert,
    volume,
  };
})();

if (typeof module !== "undefined") module.exports = DnseChart;
