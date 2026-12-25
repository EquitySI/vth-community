"use strict";
// The figures of the VN30 futures page: 1-minute bars of VN30F1M, VN30F2M and VN30 and a time go in, numbers and the
// reasons for a missing number come out. Pure: no clock of its own, no call to the host, nothing drawn, no words for a
// person. The rules (VN-R1 to VN-R13) are in EquitySI/vth-community#53. The first half is copied from the dnse-dashboard
// plugin of kimnt93, without its daily bars. A page loads this file before its own; node's tests require it.

var VnfFigures = (function () {
  const ICT_MS = 7 * 3600 * 1000;
  const MINUTE = 60 * 1000;
  const DAY = 24 * 60 * MINUTE;
  const FRONT = "VN30F1M";
  const NEXT = "VN30F2M";
  const INDEX = "VN30";
  const NEEDED = [FRONT, NEXT, INDEX];
  const INTERVALS = ["1m", "5m", "15m", "1h"];
  const STEP = { "1m": MINUTE, "5m": 5 * MINUTE, "15m": 15 * MINUTE, "1h": 60 * MINUTE };
  /** How many of the last sessions the charts draw at each interval. */
  const SESSIONS_DRAWN = { "1m": 2, "5m": 6, "15m": 12, "1h": Infinity };
  const WINDOWS = [20, 60, 120, 240];
  /** The most rows one `vth.market.history` answer has. */
  const READ_ROWS = 5000;
  const USUAL_SESSIONS = 20;
  const USUAL_NEEDS = 5;
  const SILENCE = 3 * MINUTE;

  // Clock times of a session, in milliseconds after midnight in Vietnam.
  const clock = (hour, minute) => (hour * 60 + minute) * MINUTE;
  const FUTURES_OPEN = clock(8, 45);
  const INDEX_OPEN = clock(9, 0);
  const LUNCH = clock(11, 30);
  const AFTERNOON = clock(13, 0);
  const AUCTION = clock(14, 30);
  const CLOSE = clock(14, 45);

  // ---- the bars, copied from dnse-dashboard ----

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

  /** The end of the bar of `interval` that holds the 1-minute bar ending at `end`: 09:05 for 09:01 to 09:05. */
  const spanEnd = (end, interval) => (interval === "1m" ? end : Math.ceil(end / STEP[interval]) * STEP[interval]);

  /** 1-minute `bars` as bars of `interval`. A bar ends on its boundary. The open is the first bar's, the close the last
   * one's, the high and low the extremes and the volume the sum. Null for an interval this page does not have. */
  function resample(bars, interval) {
    if (!INTERVALS.includes(interval)) return null;
    if (interval === "1m") return bars.slice();
    const out = [];
    for (const bar of bars) {
      const end = spanEnd(bar.end, interval);
      const last = out[out.length - 1];
      if (last && last.end === end) {
        last.high = Math.max(last.high, bar.high);
        last.low = Math.min(last.low, bar.low);
        last.close = bar.close;
        last.volume += bar.volume;
        last.count += 1;
      } else {
        out.push({ end, open: bar.open, high: bar.high, low: bar.low, close: bar.close, volume: bar.volume, count: 1 });
      }
    }
    return out;
  }

  /** Where each needed symbol is in the 1-minute datasets of `vth.market.datasets()`: `{symbol: {dataset}}`. The source
   * `dnse` comes first. Then `composite`: vth names a dataset so when its recipe asks for more than one market, as
   * `equitysi/vn30-basis-1m` does (futures and index), and does not say which. A symbol no such dataset has is absent. */
  function sourcesOf(datasets) {
    const out = {};
    for (const source of ["dnse", "composite"]) {
      for (const dataset of Array.isArray(datasets) ? datasets : []) {
        if (String(dataset.source || "").toLowerCase() !== source || dataset.interval !== "1m") continue;
        for (const symbol of dataset.symbols || []) {
          if (NEEDED.includes(symbol) && !out[symbol]) out[symbol] = { dataset: dataset.id };
        }
      }
    }
    return out;
  }

  /** The needed symbols that no dataset has. */
  const missingOf = (sources) => NEEDED.filter((symbol) => !sources[symbol]);

  /** `{points, used, total}`: `value(a, b)` at every bar of `a` whose end `b` has too; a time only one series has is
   * left out, never filled in. `total` is the bars of `a`. */
  function join(a, b, value) {
    const other = new Map(b.map((bar) => [bar.end, bar]));
    const points = [];
    for (const bar of a) {
      const match = other.get(bar.end);
      if (!match) continue;
      const result = value(bar, match);
      if (result !== null) points.push({ end: bar.end, ...result });
    }
    return { points, used: points.length, total: a.length };
  }

  /** A difference of two prices without its binary noise, so that two equal differences are equal numbers (VN-R12). */
  const clean = (value) => Math.round(value * 1e6) / 1e6 + 0;

  /** VN-R1: the future's close minus the index's in points, and that as a percentage of the index's close. */
  const basisJoin = (future, index) =>
    join(future, index, (f, i) => {
      if (i.close === 0) return null;
      const value = clean(f.close - i.close);
      return { value, premium: (value / i.close) * 100 };
    });

  /** The calendar spread: the far contract's close minus the near one's. */
  const spreadJoin = (far, near) => join(far, near, (f, n) => ({ value: clean(f.close - n.close) }));

  // ---- the clock, in Vietnam time (UTC+7, no daylight saving) ----

  /** The Vietnam day of a time, counted from 1970-01-01. */
  const dayOf = (ms) => Math.floor((ms + ICT_MS) / DAY);
  /** The milliseconds since midnight in Vietnam. */
  const clockOf = (ms) => ms + ICT_MS - dayOf(ms) * DAY;
  /** `2026-12-17` */
  const dateOf = (day) => new Date(day * DAY).toISOString().slice(0, 10);

  /** VN-R7 to VN-R9: `live`, `stopped`, `auction` or `closed` at `now`, with the end of the newest VN30F1M bar or null.
   * The silence counts from 09:00 and 13:00 at the earliest. */
  function stateOf(now, lastEnd) {
    const day = dayOf(now);
    const at = clockOf(now);
    const weekday = new Date(day * DAY).getUTCDay();
    if (weekday === 0 || weekday === 6) return "closed";
    if (at >= AUCTION && at < CLOSE) return "auction";
    const morning = at >= FUTURES_OPEN && at < LUNCH;
    const afternoon = at >= AFTERNOON && at < AUCTION;
    if (!morning && !afternoon) return "closed";
    const opened = day * DAY - ICT_MS + (afternoon ? AFTERNOON : INDEX_OPEN);
    return now - Math.max(opened, lastEnd === null ? opened : lastEnd) <= SILENCE ? "live" : "stopped";
  }

  /** The bars of each date, oldest first: `{day, date, bars}`. A bar belongs to its date, whatever its clock time. */
  function sessionsOf(bars) {
    const out = [];
    for (const bar of bars) {
      const day = dayOf(bar.end);
      const last = out[out.length - 1];
      if (last && last.day === day) last.bars.push(bar);
      else out.push({ day, date: dateOf(day), bars: [bar] });
    }
    return out;
  }

  // ---- the roll ----

  /** The third Thursday of a month (1 to 12): `2026-12-17`. */
  function thirdThursday(year, month) {
    const first = new Date(Date.UTC(year, month - 1, 1)).getUTCDay();
    return new Date(Date.UTC(year, month - 1, 15 + ((4 - first + 7) % 7))).toISOString().slice(0, 10);
  }

  /** VN-R10: the rolls between `dates`, the dates with a VN30F1M bar, oldest first: `{last_day, first_day}`, the last day
   * of the old contract and the first one of the new. No field of a bar says it: this is the exchange's calendar, and
   * everything that needs a roll takes it from here. */
  function rollsOf(dates) {
    const out = [];
    if (dates.length === 0) return out;
    let [year, month] = dates[0].split("-").map(Number);
    for (;;) {
      const thursday = thirdThursday(year, month);
      const first = dates.findIndex((date) => date > thursday);
      if (first === -1) return out;
      const known = out.length > 0 && out[out.length - 1].first_day === dates[first];
      if (first > 0 && !known) out.push({ last_day: dates[first - 1], first_day: dates[first] });
      year += month === 12 ? 1 : 0;
      month = month === 12 ? 1 : month + 1;
    }
  }

  /** How many rolls lie before or on a date: two dates with the same count trade the same contract. */
  const contractOf = (date, rolls) => rolls.filter((roll) => roll.first_day <= date).length;

  // ---- the z-score ----

  /** VN-R2, VN-R12: the last value of `values` against the last `n` of them, with the standard deviation of n - 1:
   * `{value}`, or `{value: null, reason}` with `collecting` and its counts, or `flat`. */
  function zscoreOf(values, n) {
    if (values.length < n) return { value: null, reason: "collecting", have: values.length, need: n };
    const used = values.slice(values.length - n);
    if (used.every((value) => value === used[0])) return { value: null, reason: "flat", have: n, need: n };
    let sum = 0;
    for (const value of used) sum += value;
    const mean = sum / n;
    let squares = 0;
    for (const value of used) squares += (value - mean) ** 2;
    return { value: (used[n - 1] - mean) / Math.sqrt(squares / (n - 1)) };
  }

  /** The z-score at every point `{end, value}` of the 1-minute basis. VN-R3: it starts again at a roll. */
  function zscoresOf(points, n, rolls) {
    let day = null;
    let contract = null;
    let from = 0;
    return points.map((point, at) => {
      if (dayOf(point.end) !== day) {
        day = dayOf(point.end);
        const now = contractOf(dateOf(day), rolls);
        if (now !== contract) from = at;
        contract = now;
      }
      const values = points.slice(Math.max(from, at + 1 - n), at + 1).map((p) => p.value);
      const score = { end: point.end, ...zscoreOf(values, n) };
      if (score.reason === "collecting") score.since = contract > 0 ? "roll" : "start";
      return score;
    });
  }

  // ---- the volume against usual ----

  /** VN-R4: the sessions the usual volume is made of: the last 20 before `today`. A series as long as a full read may be
   * cut in the middle of its oldest day, so that day does not count. */
  function usualSessions(sessions, today, rows) {
    const whole = rows >= READ_ROWS ? sessions.slice(1) : sessions;
    return whole.filter((session) => session.day < today).slice(-USUAL_SESSIONS);
  }

  /** The mean over `sessions` of the volume of the bars that `takes(bar)` accepts; no bar is a volume of 0. */
  function meanVolume(sessions, takes) {
    let sum = 0;
    for (const session of sessions) {
      for (const bar of session.bars) if (takes(bar)) sum += bar.volume;
    }
    return sum / sessions.length;
  }

  /** The usual volume of each bar of `candles`: the mean of the same clock time over `sessions`. The bar of today that is
   * not over is compared up to today's newest minute only, `newest`. */
  function usualSeries(candles, sessions, interval, newest) {
    const sums = new Map();
    for (const session of sessions) {
      for (const bar of session.bars) {
        const at = clockOf(spanEnd(bar.end, interval));
        sums.set(at, (sums.get(at) || 0) + bar.volume);
      }
    }
    return candles.map((candle) => {
      if (sessions.length < USUAL_NEEDS) return { end: candle.end, value: null };
      const at = clockOf(candle.end);
      if (newest === null || candle.end !== spanEnd(newest, interval)) return { end: candle.end, value: (sums.get(at) || 0) / sessions.length };
      const until = clockOf(newest);
      return { end: candle.end, value: meanVolume(sessions, (bar) => clockOf(spanEnd(bar.end, interval)) === at && clockOf(bar.end) <= until) };
    });
  }

  // ---- the page's one entry ----

  /** Every figure and series of the page.
   *
   * `front`, `next` and `index` are the 1-minute bars of VN30F1M, VN30F2M and VN30 (`barsOf`), oldest first, one for each
   * end, or null for a symbol no dataset has. `now` is in milliseconds, `window` one of WINDOWS (60 when not given) and
   * `interval` one of INTERVALS (`1m` when not given); another value throws a RangeError.
   *
   * A figure without a value is null, and `reasons[<its name>]` says why: `{reason, ...counts}`. The reasons: `missing`
   * (with `symbol`), `no_bars`, `no_bars_today`, `no_earlier_session`, `new_contract`, `opening` (the index opens at
   * 09:00), `no_common`, `collecting` (`have`, `need`, `since`), `flat`, `few_sessions` (`have`, `need`), `no_usual`.
   *
   * The basis and the calendar spread of now are those of the newest minute both series have in the session of the last
   * bar; `basis_time` and `calendar_spread_time` say which. Every series has one entry for each candle, with its `end`,
   * and `value: null` where there is none. Times are in milliseconds, percentages in percent. */
  function figuresOf(input) {
    const { now } = input;
    const window = input.window === undefined ? 60 : input.window;
    const interval = input.interval === undefined ? "1m" : input.interval;
    if (!WINDOWS.includes(window)) throw new RangeError(`window is one of ${WINDOWS.join(", ")}`);
    if (!INTERVALS.includes(interval)) throw new RangeError(`interval is one of ${INTERVALS.join(", ")}`);

    // VN-R13: points before anything else. Bars that are in points already stay as they are.
    const inPoints = (bars) => scaled(bars || [], pointsScale("future", bars || []));
    const front = inPoints(input.front);
    const next = inPoints(input.next);
    const index = input.index || [];

    const reasons = {};
    /** `value`, or null with the first of `why` that holds. */
    const figure = (name, value, ...why) => {
      const reason = why.find(Boolean);
      if (!reason) return value;
      reasons[name] = reason;
      return null;
    };
    const missing = (bars, symbol) => (bars ? null : { reason: "missing", symbol });
    const noFront = missing(input.front, FRONT) || (front.length === 0 ? { reason: "no_bars", symbol: FRONT } : null);

    const newest = front.length > 0 ? front[front.length - 1] : null;
    const sessions = sessionsOf(front);
    const session = sessions.length > 0 ? sessions[sessions.length - 1] : null;
    const rolls = rollsOf(sessions.map((s) => s.date));

    // The change (VN-R5).
    const before = sessions.length > 1 ? sessions[sessions.length - 2] : null;
    const rolled = before !== null && contractOf(before.date, rolls) !== contractOf(session.date, rolls);
    const close = before === null ? null : before.bars[before.bars.length - 1].close;
    const noChange = noFront || (before === null ? { reason: "no_earlier_session" } : rolled ? { reason: "new_contract" } : null);
    const change = noChange ? null : clean(newest.close - close);

    // The two joins, at 1 minute whatever is drawn (VN-R11).
    const basis = basisJoin(front, index).points;
    const spread = spreadJoin(next, front).points;
    const zscores = zscoresOf(basis, window, rolls);
    const ofSession = (points) => {
      const last = points[points.length - 1];
      return last && dayOf(last.end) === session.day ? last : null;
    };
    const basisNow = ofSession(basis);
    const spreadNow = ofSession(spread);
    const zscoreNow = ofSession(zscores);
    const noCommon = { reason: "no_common" };
    const opening = newest !== null && clockOf(newest.end) <= INDEX_OPEN;
    const noBasis = noFront || missing(input.index, INDEX) || (basisNow ? null : opening ? { reason: "opening" } : noCommon);
    const noSpread = noFront || missing(input.next, NEXT) || (spreadNow ? null : noCommon);
    let noZscore = noBasis;
    if (!noBasis && zscoreNow.value === null) {
      const { end, value, ...why } = zscoreNow;
      noZscore = why;
    }

    // The volume (VN-R4).
    const today = dayOf(now);
    const todays = sessions.find((s) => s.day === today) || null;
    const newestToday = todays ? todays.bars[todays.bars.length - 1].end : null;
    const usual = usualSessions(sessions, today, front.length);
    const noToday = noFront || (todays ? null : { reason: "no_bars_today" });
    const few = usual.length < USUAL_NEEDS ? { reason: "few_sessions", have: usual.length, need: USUAL_NEEDS } : null;
    const volume = noToday ? null : todays.bars.reduce((sum, bar) => sum + bar.volume, 0);
    const level = noToday || few ? null : meanVolume(usual, (bar) => clockOf(bar.end) <= clockOf(newestToday));

    // The charts: one entry for each candle, the last joined minute in it (VN-R11).
    const first = sessions[Math.max(0, sessions.length - SESSIONS_DRAWN[interval])];
    const drawn = first ? front.filter((bar) => dayOf(bar.end) >= first.day) : [];
    const candles = resample(drawn, interval);
    const onCandles = (points, entry) => {
      const last = new Map(points.map((point) => [spanEnd(point.end, interval), point]));
      return candles.map((candle) => ({ ...entry(last.get(candle.end) || null), end: candle.end }));
    };
    const inBasis = new Set(basis.map((point) => point.end));
    const inSpread = new Set(spread.map((point) => point.end));
    if (noFront || few) reasons.usual_series = noFront || few;

    return {
      last: figure("last", newest && newest.close, noFront),
      last_time: figure("last_time", newest && newest.end, noFront),
      change: figure("change", change, noChange),
      change_pct: figure("change_pct", change === null ? null : (change / close) * 100, noChange),
      basis: figure("basis", basisNow && basisNow.value, noBasis),
      premium: figure("premium", basisNow && basisNow.premium, noBasis),
      basis_time: figure("basis_time", basisNow && basisNow.end, noBasis),
      zscore: figure("zscore", zscoreNow && zscoreNow.value, noZscore),
      zscore_window: window,
      calendar_spread: figure("calendar_spread", spreadNow && spreadNow.value, noSpread),
      calendar_spread_time: figure("calendar_spread_time", spreadNow && spreadNow.end, noSpread),
      volume_today: figure("volume_today", volume, noToday),
      volume_ratio: figure("volume_ratio", volume / level, noToday, few, level === 0 && { reason: "no_usual" }),
      candles,
      basis_series: onCandles(basis, (point) => (point ? { value: point.value, premium: point.premium } : { value: null, premium: null })),
      zscore_series: onCandles(zscores, (point) => point || { value: null }),
      calendar_series: onCandles(spread, (point) => ({ value: point ? point.value : null })),
      volume_series: candles.map((candle) => ({ end: candle.end, value: candle.volume })),
      usual_series: usualSeries(candles, usual, interval, newestToday),
      // 1-minute bars of VN30F1M in the charts. For the basis only those after 09:00 count: no index bar can exist before.
      used: {
        basis: drawn.filter((bar) => inBasis.has(bar.end)).length,
        calendar_spread: drawn.filter((bar) => inSpread.has(bar.end)).length,
      },
      total: {
        basis: drawn.filter((bar) => inBasis.has(bar.end) || clockOf(bar.end) > INDEX_OPEN).length,
        calendar_spread: drawn.length,
      },
      rolls,
      state: stateOf(now, newest && newest.end),
      bar_today: todays !== null,
      reasons,
    };
  }

  return {
    FRONT,
    INDEX,
    INTERVALS,
    NEEDED,
    NEXT,
    READ_ROWS,
    WINDOWS,
    barOfEvent,
    barsOf,
    basisJoin,
    figuresOf,
    join,
    missingOf,
    pointsScale,
    resample,
    rollsOf,
    scaled,
    sourcesOf,
    spreadJoin,
    stateOf,
    thirdThursday,
    upsert,
    zscoreOf,
    zscoresOf,
  };
})();

if (typeof module !== "undefined") module.exports = VnfFigures;
