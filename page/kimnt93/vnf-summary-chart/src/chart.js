"use strict";
// The drawing of the VN30 futures page: the numbers and times as text, the places of the bars on one shared axis, the scales, and
// the charts and their one crosshair. It works no figure out: what it draws comes from figures.js. The words of the page and the
// reading of the bars are in main.js. The look is the accepted design of EquitySI/vth#1185.

var VnfChart = (function () {
  const ICT_MS = 7 * 3600 * 1000;
  const MINUTE = 60 * 1000;
  const STEP = { "1m": MINUTE, "5m": 5 * MINUTE, "15m": 15 * MINUTE, "1h": 60 * MINUTE };
  const MINUS = "−";
  const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  // Clock times in minutes after midnight in Vietnam.
  const LUNCH = 11 * 60 + 30;
  const AFTERNOON = 13 * 60;
  const CLOSE = 14 * 60 + 45;

  // ---- times and numbers as text; every time is Vietnam time (UTC+7, no daylight saving) ----

  const two = (n) => String(n).padStart(2, "0");
  const inVietnam = (ms) => new Date(ms + ICT_MS);
  /** The Vietnam date of a time: `2026-12-24`. */
  const dateOf = (ms) => inVietnam(ms).toISOString().slice(0, 10);
  /** The minutes since midnight in Vietnam. */
  const minutesOf = (ms) => inVietnam(ms).getUTCHours() * 60 + inVietnam(ms).getUTCMinutes();
  /** `10:42` */
  const clockText = (ms) => `${two(inVietnam(ms).getUTCHours())}:${two(inVietnam(ms).getUTCMinutes())}`;
  /** `24 Dec` */
  const dayText = (ms) => `${inVietnam(ms).getUTCDate()} ${MONTHS[inVietnam(ms).getUTCMonth()]}`;
  /** `Thu 24 Dec` */
  const weekdayText = (ms) => `${DAYS[inVietnam(ms).getUTCDay()]} ${dayText(ms)}`;

  const fixed = (value, decimals) => value.toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
  /** `1,852.4`: a futures price moves in steps of 0.1. */
  const pointsText = (value, decimals = 1) => fixed(value, decimals);
  /** `142,300` */
  const contractsText = (value) => fixed(value, 0);
  /** The side of zero of a value as it is written, so that −0.001 with two decimals is level. */
  const signOf = (value, decimals = 2) => (Number(Math.abs(value).toFixed(decimals)) === 0 ? "level" : value > 0 ? "up" : "down");
  /** `+7.20`, `−2.70` with a real minus, and `0.00` without a sign. */
  const signedText = (value, decimals = 2) => ({ up: "+", down: MINUS, level: "" })[signOf(value, decimals)] + fixed(Math.abs(value), decimals);

  // ---- the shared axis: one place for each candle ----

  /** One entry for each candle: `t`, the time it is written with; `lunch` for the first bar after the break; `session` for the
   * first bar of a session that is not the first one drawn; `roll`, the text of the mark before the first bar of a new contract,
   * or null; `partial` while minutes are still to come. A long bar ends with its session part, and an unfinished one at
   * `newest`, the end of the last 1-minute bar. */
  function slotsOf(candles, interval, rolls, newest) {
    let before = null;
    return candles.map((candle) => {
      const start = candle.end - STEP[interval];
      const closes = minutesOf(start) < LUNCH ? LUNCH : CLOSE;
      const whole = Math.min(candle.end, start - minutesOf(start) * MINUTE + closes * MINUTE);
      // A bar outside the hours of the session keeps its own time.
      const end = whole > start ? whole : candle.end;
      const t = Math.min(end, newest);
      const slot = { t, date: dateOf(t), minutes: minutesOf(t), lunch: false, session: false, roll: null, partial: end > newest };
      if (before) {
        slot.session = before.date !== slot.date;
        slot.lunch = !slot.session && before.minutes <= LUNCH && slot.minutes >= AFTERNOON;
        if (slot.session && rolls.some((roll) => before.date < roll.first_day && roll.first_day <= slot.date)) slot.roll = `Roll ${dayText(t)}`;
      }
      before = slot;
      return slot;
    });
  }

  /** The upright lines: the roll with its date, the lunch break, the start of a session. Without `rolls` the roll is drawn as
   * any other start of a session: the volume runs on over it. */
  function marksOf(slots, rolls = true) {
    const out = [];
    slots.forEach((slot, at) => {
      if (slot.roll && rolls) out.push({ at, weight: "strong", label: slot.roll });
      else if (slot.lunch) out.push({ at, weight: "faint", label: "Lunch" });
      else if (slot.session) out.push({ at, weight: "quiet", label: weekdayText(slot.t) });
    });
    return out;
  }

  /** The room of one label under a chart, in px, and the widths of a plot from which more labels are shown, the narrowest first. */
  const LABEL_PX = 58;
  const PLOT_WIDTHS = [["always", 280], ["medium", 480], ["wide", 800]];
  /** With more sessions than this, an hour does not say which day it is of: only the dates are written. */
  const HOURS_UP_TO = 3;

  /** The labels under a chart: the date where a session starts, the time of the last bar, then the full hours, each with the
   * width of the plot from which it has room: `{at, label, from}`. */
  function timeTicks(slots, view) {
    const drawn = slots.slice(view.start, view.start + view.count).map((slot, n) => ({ slot, at: view.start + n }));
    const last = drawn[drawn.length - 1];
    const starts = drawn.filter(({ slot, at }) => slot.session || at === view.start);
    const wanted = starts.map(({ slot, at }) => ({ at, label: dayText(slot.t) }));
    if (view.count > 1) wanted.push({ at: last.at, label: clockText(last.slot.t) });
    if (starts.length <= HOURS_UP_TO) {
      for (const { slot, at } of drawn) if (slot.minutes % 60 === 0) wanted.push({ at, label: clockText(slot.t) });
    }
    const chosen = [];
    for (const [from, px] of PLOT_WIDTHS) {
      for (const { at, label } of wanted) {
        if (chosen.every((tick) => (Math.abs(tick.at - at) / view.count) * px >= LABEL_PX)) chosen.push({ at, label, from });
      }
    }
    return chosen.sort((a, b) => a.at - b.at);
  }

  // ---- the scales, worked out for the part that is drawn ----

  const part = (items, view) => items.slice(view.start, view.start + view.count);
  const decimalsOf = (step) => (step >= 1 ? 0 : step >= 0.1 ? 1 : 2);

  /** Round values from `lo` to `hi`, about `count` of them, and the step between two. */
  function niceTicks(lo, hi, count) {
    const raw = (hi - lo) / Math.max(1, count - 1);
    const power = 10 ** Math.floor(Math.log10(raw));
    const share = raw / power;
    const step = power * (share <= 1 ? 1 : share <= 2 ? 2 : share <= 5 ? 5 : 10);
    const values = [];
    for (let n = Math.ceil(lo / step - 1e-9); n <= Math.floor(hi / step + 1e-9); n += 1) values.push(Number((n * step).toPrecision(12)));
    return { step, values };
  }

  function axisOf(low, high, air, text) {
    const room = (high - low || 1) * air;
    const [lo, hi] = [low - room, high + room];
    const { step, values } = niceTicks(lo, hi, 6);
    return { lo, hi, ticks: values.map((value) => ({ value, label: text(value, decimalsOf(step)) })) };
  }

  /** The axis of a signed figure: zero is always on it. */
  function signedAxis(values, view) {
    const drawn = part(values, view).filter((value) => value !== null);
    return axisOf(Math.min(0, ...drawn), Math.max(0, ...drawn), 0.08, signedText);
  }

  /** The axis of the candles: what they reach, and a little air. */
  function priceAxis(candles, view) {
    const drawn = part(candles, view);
    return axisOf(Math.min(...drawn.map((bar) => bar.low)), Math.max(...drawn.map((bar) => bar.high)), 0.06, pointsText);
  }

  /** Fewer bars than this, and every one of them sets the scale. */
  const MANY = 100;

  /** The axis of the volume, from zero. The bar of the closing auction holds several minutes' worth and would press all the others
   * flat, so with many bars the scale ends above the hundredth part that is the largest: `hold` is where the rest is held at the
   * edge, or null. */
  function volumeAxis(values, view) {
    const drawn = part(values, view).slice().sort((a, b) => a - b);
    const most = Math.max(1, drawn[drawn.length - 1] || 0);
    const usual = drawn[Math.floor((drawn.length - 1) * 0.99)] || most;
    const held = drawn.length >= MANY && most > usual * 1.5;
    const top = held ? usual * 1.1 : most;
    // A sixth of the pane over the edge, for the numbers.
    const hi = held ? top * 1.2 : top * 1.04;
    const ticks = niceTicks(0, top, 3).values.map((value) => ({ value, label: contractsText(value) }));
    return { lo: 0, hi, ticks, hold: held ? { lo: 0, hi: top } : undefined };
  }

  /** The scale of the z-score, the same in every view: −4 to +4, with room past it for the numbers of what is past it. */
  const Z_SCALE = 4;
  const Z_ROOM = 0.95;
  const Z_AXIS = {
    lo: -Z_SCALE - Z_ROOM,
    hi: Z_SCALE + Z_ROOM,
    hold: { lo: -Z_SCALE, hi: Z_SCALE },
    ticks: [-4, -3, -2, 0, 2, 3, 4].map((value) => ({ value, label: signedText(value, 0) })),
  };

  /** Two numbers at the edge closer than this share of the plot would cover each other: the larger one is written. */
  const EDGE_GAP = 0.1;

  /** The numbers at the edge of a scale, for the values past `hold`: one for each stretch of them, its farthest. */
  function edgesOf(values, hold, view, text) {
    if (!hold) return [];
    const out = [];
    for (let at = view.start; at < view.start + view.count; at += 1) {
      const value = values[at];
      if (value === null || (value >= hold.lo && value <= hold.hi)) continue;
      const open = out[out.length - 1];
      if (open && Math.sign(open.value) === Math.sign(value) && at - open.until <= Math.max(1, view.count * EDGE_GAP)) {
        open.until = at;
        if (Math.abs(value) > Math.abs(open.value)) Object.assign(open, { at, value });
      } else {
        out.push({ at, value, until: at });
      }
    }
    return out.map(({ at, value }) => ({ at, side: value > 0 ? "top" : "bottom", label: text(value) }));
  }

  // ---- the shapes, in a box of 100 by 100 ----

  const coordinate = (value) => value.toFixed(3);
  /** The middle of a bar's place, in hundredths of the plot. */
  const xOf = (at, view) => ((at - view.start + 0.5) / view.count) * 100;
  /** How far down a pane a value is, 0 the top and 100 the bottom, held at the edges. */
  function yOf(value, pane) {
    const { lo, hi } = pane.hold || pane;
    return 100 - ((Math.min(hi, Math.max(lo, value)) - pane.lo) / (pane.hi - pane.lo)) * 100;
  }
  /** A bar takes seven tenths of its place, and never more than three hundredths of the plot: nine bars are not nine blocks. */
  const widthOf = (view) => Math.min(3, (100 / view.count) * 0.7);
  const box = (x, width, top, bottom) => `M${coordinate(x)} ${coordinate(top)}h${coordinate(width)}V${coordinate(bottom)}h${coordinate(-width)}Z`;

  /** The path of a line. It breaks at a null and before each bar of `breaks`: what comes before is another contract. A value alone
   * between two gaps is a dot, a line of no length with round ends. */
  function linePath(values, breaks, pane, view) {
    const gap = (at) => at < view.start || at >= view.start + view.count || values[at] === null;
    let path = "";
    for (let at = view.start; at < view.start + view.count; at += 1) {
      if (gap(at)) continue;
      const point = `${coordinate(xOf(at, view))} ${coordinate(yOf(values[at], pane))}`;
      const starts = gap(at - 1) || breaks.includes(at);
      path += (starts ? "M" : "L") + point;
      if (starts && (gap(at + 1) || breaks.includes(at + 1))) path += `L${point}`;
    }
    return path;
  }

  /** The path of the bars from `first` up to `end`, which is not included. */
  function barsPath(values, first, end, pane, view) {
    const width = widthOf(view);
    let path = "";
    for (let at = Math.max(first, view.start); at < Math.min(end, view.start + view.count); at += 1) {
      if (values[at]) path += box(xOf(at, view) - width / 2, width, yOf(values[at], pane), yOf(0, pane));
    }
    return path;
  }

  /** The wicks and the bodies of the candles that closed at or above their open (`up`), or of the others. */
  function candlePaths(candles, up, pane, view) {
    const width = widthOf(view);
    let wicks = "";
    let bodies = "";
    for (let at = view.start; at < view.start + view.count; at += 1) {
      const bar = candles[at];
      if (bar.close >= bar.open !== up) continue;
      const x = xOf(at, view);
      const top = yOf(Math.max(bar.open, bar.close), pane);
      const bottom = Math.max(top + 0.4, yOf(Math.min(bar.open, bar.close), pane));
      wicks += `M${coordinate(x)} ${coordinate(yOf(bar.high, pane))}V${coordinate(top)}M${coordinate(x)} ${coordinate(bottom)}V${coordinate(Math.max(bottom, yOf(bar.low, pane)))}`;
      bodies += box(x - width / 2, width, top, bottom);
    }
    return { wicks, bodies };
  }

  // ---- the elements ----

  const ICONS = {
    alert: "M12 4 2.5 20h19L12 4Zm0 6v4m0 3v.5",
    arrowDown: "M12 5v14m-5-5 5 5 5-5",
    arrowUp: "M12 19V5m-5 5 5-5 5 5",
    check: "m5 12.5 4.5 4.5L19 7.5",
    chevronLeft: "m15 6-6 6 6 6",
    chevronRight: "m9 6 6 6-6 6",
    clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm0-14v5l3 2",
    copy: "M9 9h10a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H9a1 1 0 0 1-1-1V10a1 1 0 0 1 1-1Zm-4 6H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1",
    database: "M5 6c0-1.7 3.1-3 7-3s7 1.3 7 3-3.1 3-7 3-7-1.3-7-3Zm0 0v6c0 1.7 3.1 3 7 3s7-1.3 7-3V6M5 12v6c0 1.7 3.1 3 7 3s7-1.3 7-3v-6",
    info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm0-10v6m0-9v.5",
    refresh: "M20 11a8 8 0 0 0-14.5-4.5L4 8m0-4v4h4M4 13a8 8 0 0 0 14.5 4.5L20 16m0 4v-4h-4",
    shield: "M12 3 5 6v6c0 4.5 3 7.5 7 9 4-1.5 7-4.5 7-9V6l-7-3Zm-3 9 2.2 2.2L15 10",
  };

  /** Fills an element: a property of `on` is a listener, `text` its text, anything else an attribute; null leaves it out. */
  function fill(element, attributes, children) {
    for (const [name, value] of Object.entries(attributes)) {
      if (value === null || value === undefined || value === false) continue;
      if (name === "on") for (const [event, listener] of Object.entries(value)) element.addEventListener(event, listener);
      else if (name === "text") element.textContent = value;
      else element.setAttribute(name, value === true ? "" : String(value));
    }
    element.append(...children.filter((child) => child !== null && child !== undefined));
    return element;
  }
  const h = (tag, attributes = {}, ...children) => fill(document.createElement(tag), attributes, children);
  /** An SVG element. Its namespace is read from the drawing index.html holds, so that no file of the page names an address. */
  const s = (tag, attributes = {}, ...children) => fill(document.createElementNS(document.getElementById("svg").namespaceURI, tag), attributes, children);
  const icon = (name, size = 14) =>
    s("svg", { class: "icon", width: size, height: size, viewBox: "0 0 24 24", "aria-hidden": "true", focusable: "false" }, s("path", { d: ICONS[name] }));
  const arrow = (sign) => (sign === "up" ? icon("arrowUp") : sign === "down" ? icon("arrowDown") : null);

  // ---- the crosshair ----

  /** The most bars drawn at once: two whole sessions of 256 minutes. */
  const VIEW_BARS = 520;
  /** A finger rests this long before the chart reads its bar, so that a swipe over a chart still scrolls. */
  const HOLD_MS = 350;
  /** How long the reading stays after the finger lifts. */
  const LINGER_MS = 2000;
  /** A finger that moves further than this before the hold is scrolling, not pointing. */
  const SLOP_PX = 8;

  /** Where a key moves the picked bar of `count`: null puts the reading away, undefined is a key that is not the chart's. */
  function stepBar(key, index, count) {
    if (count === 0) return undefined;
    const last = count - 1;
    const page = Math.max(1, Math.round(count / 10));
    const back = (by) => (index === null ? last : Math.max(0, index - by));
    const on = (by) => (index === null ? 0 : Math.min(last, index + by));
    switch (key) {
      case "ArrowLeft":
      case "ArrowDown":
        return back(1);
      case "ArrowRight":
      case "ArrowUp":
        return on(1);
      case "PageDown":
        return back(page);
      case "PageUp":
        return on(page);
      case "Home":
        return 0;
      case "End":
        return last;
      case "Escape":
        return index === null ? undefined : null;
      default:
        return undefined;
    }
  }

  /** The one crosshair of the charts: a mouse, a held finger or the keys on any of them pick a bar, and all of them read it. A read
   * longer than VIEW_BARS is drawn a part at a time, and the part follows the picked bar. `moved` runs when only the bar changed,
   * `turned` when the part changed. */
  function crosshair({ moved, turned }) {
    let total = 0;
    let picked = null;
    // The first bar drawn, or null for the newest ones, so that a new bar moves the view by one.
    let from = null;
    let touch = null;
    let linger = null;

    const count = () => Math.min(VIEW_BARS, total);
    const end = () => total - count();
    const start = () => (from === null ? end() : Math.min(from, end()));
    const go = (next) => {
      from = next >= end() ? null : Math.max(0, next);
    };
    const pick = (next) => {
      if (next === picked) return;
      picked = next;
      const [first, size] = [start(), count()];
      if (picked !== null && picked < first) go(picked - Math.round(size / 10));
      else if (picked !== null && picked >= first + size) go(picked - size + 1 + Math.round(size / 10));
      if (start() === first) moved();
      else turned();
    };
    const stop = () => {
      if (touch) clearTimeout(touch.timer);
      if (linger !== null) clearTimeout(linger);
      touch = null;
      linger = null;
    };
    /** While the reading lingers after a touch, nothing else takes it away. */
    const dismiss = () => {
      if (linger === null && !(touch && touch.holding)) pick(null);
    };
    const pickAt = (element, x) => {
      const room = element.getBoundingClientRect();
      if (room.width > 0 && total > 0) pick(start() + Math.min(count() - 1, Math.max(0, Math.floor(((x - room.left) / room.width) * count()))));
    };
    const lift = () => {
      if (!touch) return;
      clearTimeout(touch.timer);
      const { holding } = touch;
      touch = null;
      if (holding) {
        linger = setTimeout(() => {
          linger = null;
          pick(null);
        }, LINGER_MS);
      }
    };
    const page = (by) => {
      go(start() + by);
      turned();
    };

    return {
      /** The number of bars there are now. */
      size(bars) {
        total = bars;
        if (picked !== null && picked >= total) picked = total === 0 ? null : total - 1;
      },
      get index() {
        return picked;
      },
      get view() {
        return { start: start(), count: count(), total };
      },
      dismiss,
      earlier: () => page(-Math.round(count() / 2)),
      later: () => page(Math.round(count() / 2)),
      newest: () => page(total),
      /** A held finger is kept still: a browser scrolls the page under a moving finger unless the move is refused. */
      keepStill(event) {
        if (touch && touch.holding) event.preventDefault();
      },
      /** The listeners of the control over a plot. */
      listeners: {
        pointerdown(event) {
          const element = event.currentTarget;
          const showing = linger !== null;
          stop();
          if (event.pointerType !== "touch") {
            pickAt(element, event.clientX);
            return;
          }
          if (showing) pick(null);
          const held = { x: event.clientX, y: event.clientY, element, holding: false };
          held.timer = setTimeout(() => {
            held.holding = true;
            pickAt(element, held.x);
          }, HOLD_MS);
          touch = held;
        },
        pointermove(event) {
          if (event.pointerType !== "touch") pickAt(event.currentTarget, event.clientX);
          else if (touch && touch.holding) pickAt(touch.element, event.clientX);
          else if (touch && Math.hypot(event.clientX - touch.x, event.clientY - touch.y) > SLOP_PX) stop();
        },
        pointerup(event) {
          if (event.pointerType === "touch") lift();
        },
        pointercancel(event) {
          if (event.pointerType === "touch") lift();
        },
        // The pointer that leaves puts the crosshair away, unless the keyboard is on this chart.
        pointerleave(event) {
          if (event.pointerType === "mouse" && !event.currentTarget.matches(":focus-visible")) pick(null);
        },
        // A long press must not open the browser's menu over the reading.
        contextmenu(event) {
          if (touch) event.preventDefault();
        },
        keydown(event) {
          const next = stepBar(event.key, picked, total);
          if (next === undefined) return;
          event.preventDefault();
          event.stopPropagation();
          stop();
          pick(next);
        },
        // Tab from one chart to the next keeps the bar, so that the next one says its own value of it.
        blur(event) {
          const to = event.relatedTarget;
          if (!(to && to.getAttribute("role") === "slider")) dismiss();
        },
      },
    };
  }

  // ---- a chart ----

  /** With more marks than this drawn, the faint ones are left out and the quiet ones are as light as the grid. */
  const MANY_MARKS = 3;
  /** How near the crosshair is when a quiet mark writes its label: a hundredth of the plot, and never less than a bar. */
  const beside = (mark, index, count) => Math.abs(index + 0.5 - mark.at) <= Math.max(1, count / 100);

  const level = (y, name, weight) => s("line", { x1: 0, x2: 100, y1: coordinate(y), y2: coordinate(y), class: name, "data-weight": weight });

  function drawPane(pane, view) {
    const shapes = pane.ticks.map((tick) => level(yOf(tick.value, pane), "grid-line"));
    for (const guide of pane.guides || []) shapes.push(level(yOf(guide.value, pane), "guide-line", guide.weight));
    if (pane.zero) shapes.push(level(yOf(0, pane), "zero-line"));
    if (pane.bars) {
      const { values, strongFrom, series } = pane.bars;
      shapes.push(s("path", { d: barsPath(values, 0, strongFrom, pane, view), class: "bars", "data-faint": true }));
      shapes.push(s("path", { d: barsPath(values, strongFrom, values.length, pane, view), class: "bars", "data-series": series }));
    }
    for (const up of pane.candles ? [true, false] : []) {
      const { wicks, bodies } = candlePaths(pane.candles, up, pane, view);
      shapes.push(s("g", { class: up ? "candles-up" : "candles-down" }, s("path", { d: wicks, class: "wick" }), s("path", { d: bodies, class: "candle" })));
    }
    for (const line of pane.lines || []) shapes.push(s("path", { d: linePath(line.values, line.breaks || [], pane, view), class: "line", "data-series": line.series }));
    return s("svg", { viewBox: "0 0 100 100", preserveAspectRatio: "none", "aria-hidden": "true", "data-pane": pane.id }, ...shapes);
  }

  function edgeLabel(edge, pane, view) {
    const x = xOf(edge.at, view);
    const top = edge.side === "top";
    const style = `left:${coordinate(x)}%;top:${coordinate(yOf(top ? Infinity : -Infinity, pane))}%;transform:translate(-${coordinate(x)}%,${top ? "calc(-100% - 5px)" : "5px"})`;
    return h("span", { class: "edge", "data-side": edge.side, style }, icon(top ? "arrowUp" : "arrowDown"), h("span", { text: edge.label }));
  }

  /** One chart on the shared axis: one or more panes over each other, each with its value axis. `draw` draws what it is given;
   * `point` moves the crosshair and the dots over it and draws nothing again. The control over the plot stays the same element, so
   * the keyboard keeps its place when a bar arrives. */
  function axisChart(name, cross) {
    const values = h("div", { class: "chart-values", "aria-hidden": "true" });
    const panes = h("div", { class: "chart-panes", role: "img" });
    const over = h("div", { class: "chart-over", "aria-hidden": "true" });
    const control = h("div", { class: "scrub", role: "slider", tabindex: 0, "aria-label": `Values of ${name}`, "aria-valuemin": 1, on: cross.listeners });
    const times = h("div", { class: "chart-times", "aria-hidden": "true" });
    const element = h("div", { class: "chart" }, h("div", { class: "chart-row" }, values, h("div", { class: "chart-plot" }, panes, over, control)), times);
    let dots = [];
    let marks = [];
    let many = false;

    return {
      element,
      /** `spec`: `summary` for a screen reader, `panes`, `marks` and `ticks` (the times under the plot). */
      draw(spec, view) {
        panes.setAttribute("aria-label", spec.summary);
        values.replaceChildren(
          ...spec.panes.map((pane) =>
            h("div", { style: `height:${pane.height}px` }, ...pane.ticks.map((tick) => h("span", { style: `top:${coordinate(yOf(tick.value, pane))}%`, text: tick.label }))),
          ),
        );
        dots = [];
        panes.replaceChildren(
          ...spec.panes.map((pane) => {
            const drawn = (pane.lines || []).map((line) => {
              const dot = h("span", { class: "dot", "data-series": line.series, "aria-hidden": "true" });
              dots.push({ dot, line, pane });
              return dot;
            });
            return h("div", { class: "pane", style: `height:${pane.height}px` }, drawPane(pane, view), ...drawn, ...(pane.edges || []).map((edge) => edgeLabel(edge, pane, view)));
          }),
        );
        marks = spec.marks.filter((mark) => mark.at >= view.start && mark.at < view.start + view.count && (mark.weight === "strong" || mark.at > view.start));
        many = marks.filter((mark) => mark.weight !== "faint").length > MANY_MARKS;
        if (many) marks = marks.filter((mark) => mark.weight !== "faint");
        times.replaceChildren(
          ...spec.ticks.map((tick) => {
            const x = coordinate(xOf(tick.at, view));
            return h("span", { "data-from": tick.from, style: `left:${x}%;transform:translateX(-${x}%)`, text: tick.label });
          }),
        );
      },
      /** The bar `index`, or null for the last one, with its reading in words. */
      point(index, view, words) {
        const at = index === null ? view.total - 1 : index;
        const shown = at >= view.start && at < view.start + view.count;
        for (const { dot, line, pane } of dots) {
          const value = shown ? line.values[at] : null;
          dot.hidden = value === null;
          if (value !== null) dot.setAttribute("style", `left:${coordinate(xOf(at, view))}%;top:${coordinate(yOf(value, pane))}%`);
        }
        const lines = marks.map((mark) => {
          const x = ((mark.at - view.start) / view.count) * 100;
          const labelled = mark.weight === "strong" || (index !== null && beside(mark, index, view.count));
          const label = labelled ? h("span", { "data-side": x > 80 ? "before" : "after", text: mark.label }) : null;
          return h("span", { class: "mark", "data-weight": mark.weight, "data-many": many, style: `left:${coordinate(x)}%` }, label);
        });
        if (index !== null && shown) lines.push(h("span", { class: "crosshair", style: `left:${coordinate(xOf(index, view))}%` }));
        over.replaceChildren(...lines);
        control.setAttribute("aria-valuemax", String(Math.max(1, view.total)));
        control.setAttribute("aria-valuenow", String(at + 1));
        control.setAttribute("aria-valuetext", words);
      },
    };
  }

  return {
    Z_AXIS,
    arrow,
    axisChart,
    candlePaths,
    clockText,
    contractsText,
    crosshair,
    dateOf,
    dayText,
    edgesOf,
    h,
    icon,
    linePath,
    marksOf,
    minutesOf,
    pointsText,
    priceAxis,
    signOf,
    signedAxis,
    signedText,
    slotsOf,
    stepBar,
    timeTicks,
    volumeAxis,
    weekdayText,
  };
})();

if (typeof module !== "undefined") module.exports = VnfChart;
