"use strict";
// The VN30 futures page: it reads the 1-minute bars of VN30F1M, VN30F2M and VN30 through the host, lets figures.js work the
// figures out and shows them. Read only: the manifest connects nowhere, and the only calls are vth.market.* and vth.ui.*.
// Three parts: the reader (which bars to ask for, and when), the words (what each figure, panel and state says; pure) and the
// page. node's tests require the first two and run the page over a small document.

var VnfPage = (function () {
  const F = typeof module === "undefined" ? VnfFigures : require("./figures.js");
  const C = typeof module === "undefined" ? VnfChart : require("./chart.js");
  const { FRONT, NEXT, INDEX } = F;
  const MINUTE = 60 * 1000;
  const DAY = 24 * 60 * MINUTE;

  // ---- the reader ----

  /** The clock times at which a part of the session ends, as the ISO time of a Vietnam day. */
  const PART_ENDS = ["T14:45:00+07:00", "T11:30:00+07:00"];

  /** The end of the last part of a session at or before `ms`: 11:30 or 14:45 of a weekday. */
  function lastPartEnd(ms) {
    for (let day = ms; ; day -= DAY) {
      const date = C.dateOf(day);
      if ([0, 6].includes(new Date(date).getUTCDay())) continue;
      const end = PART_ENDS.map((clock) => Date.parse(date + clock)).find((at) => at <= ms);
      if (end !== undefined) return end;
    }
  }

  const iso = (ms) => new Date(ms).toISOString();
  const dayStart = (ms) => Date.parse(`${C.dateOf(ms)}T00:00:00+07:00`);
  const newestOf = (bars) => (bars.length > 0 ? bars[bars.length - 1].end : null);
  /** The newest of some times, some of which may be null. */
  const latest = (...times) => times.reduce((a, b) => (a === null || (b !== null && b > a) ? b : a), null);
  const refusalOf = (error) => String((error && error.message) || "no reason given");

  /** Two reads of one symbol as one, oldest first with one bar for each end: a bar of the later read wins. */
  function merged(bars, later, keep) {
    if (later.length === 0) return bars;
    const all = new Map(bars.map((bar) => [bar.end, bar]));
    for (const bar of later) all.set(bar.end, bar);
    return [...all.values()].sort((a, b) => a.end - b.end).slice(-keep);
  }

  /** The bars of the page. `changed` runs after every change of what `state()` gives.
   *
   * The host sends the newest bar of a dataset and forgets the ones before it, so an event more than one minute newer than the last
   * bar of its symbol means that bars may be missing: the history is read again from that last bar, one read at a time for a
   * symbol (VN-R6). */
  function createReader({ vth, now, changed }) {
    let phase = "reading";
    let refusal = null;
    let starting = false;
    let sources = {};
    let series = new Map();
    let subscribed = new Set();
    let partEnd = lastPartEnd(now());

    const read = async (one, range) =>
      F.barsOf(await vth.market.history({ dataset: one.dataset, symbols: [one.symbol], limit: F.READ_ROWS, ...range }), one.symbol);

    async function firstRead(symbol) {
      // `last`: up to where nothing is missing. `seen`: the newest event. `again`: the last day is to be read again.
      const one = { symbol, dataset: sources[symbol].dataset, keep: F.READ_ROWS, bars: [], last: null, seen: null, again: false, busy: false, refusal: null };
      one.bars = await read(one, {});
      if (symbol === FRONT && one.bars.length > 0) {
        // The usual volume wants more sessions than one read holds.
        one.keep = 2 * F.READ_ROWS;
        one.bars = merged(await read(one, { end: iso(one.bars[0].end) }), one.bars, one.keep);
      }
      one.last = newestOf(one.bars);
      return one;
    }

    async function subscribe() {
      for (const dataset of new Set([...series.values()].map((one) => one.dataset))) {
        if (subscribed.has(dataset)) continue;
        const symbols = [...series.values()].filter((one) => one.dataset === dataset).map((one) => one.symbol);
        await vth.market.subscribe({ dataset, symbols }, onBar);
        subscribed.add(dataset);
      }
    }

    async function start() {
      if (starting) return;
      starting = true;
      refusal = null;
      changed();
      try {
        if (phase === "reading") {
          sources = F.sourcesOf(await vth.market.datasets());
          // Without VN30F1M there is nothing to draw.
          const symbols = sources[FRONT] ? F.NEEDED.filter((symbol) => sources[symbol]) : [];
          series = new Map((await Promise.all(symbols.map(firstRead))).map((one) => [one.symbol, one]));
          phase = "ready";
          changed();
        }
        await subscribe();
      } catch (error) {
        refusal = refusalOf(error);
      }
      starting = false;
      changed();
    }

    const behind = (one) => one.seen !== null && (one.last === null || one.seen > one.last + MINUTE);

    async function catchUp(one) {
      if (one.busy) return;
      one.busy = true;
      try {
        while (one.again || behind(one)) {
          const target = one.seen;
          const from = one.again && one.last !== null ? dayStart(one.last) : one.last;
          one.again = false;
          const bars = await read(one, from === null ? {} : { start: iso(from) });
          one.bars = merged(one.bars, bars, one.keep);
          one.last = latest(one.last, target, newestOf(bars));
          one.refusal = null;
        }
        one.last = latest(one.last, one.seen);
      } catch (error) {
        one.refusal = refusalOf(error);
      }
      one.busy = false;
      changed();
    }

    function onBar(event) {
      const bar = F.barOfEvent(event);
      const one = bar && series.get(event.symbol);
      if (!one) return;
      one.bars = F.upsert(one.bars, bar, one.keep);
      one.seen = latest(one.seen, bar.end);
      if (behind(one)) catchUp(one);
      else if (!one.busy) one.last = latest(one.last, one.seen);
      changed();
    }

    /** Bars the host corrected since they came are taken over from the last day of each symbol. */
    function readLastDay() {
      for (const one of series.values()) {
        one.again = true;
        catchUp(one);
      }
    }

    return {
      start,
      /** Runs every few seconds: when a part of the session has ended, the last day is read again. */
      tick() {
        const end = lastPartEnd(now());
        if (end === partEnd) return;
        partEnd = end;
        readLastDay();
      },
      retry() {
        if (phase === "ready") readLastDay();
        start();
      },
      /** `phase` is `reading` until the first reads are done. `refusal` is the host's reason, or null; the bars stay. A symbol that
       * no dataset has is null. */
      state() {
        const refused = [...series.values()].find((one) => one.refusal !== null);
        const bars = (symbol) => (series.has(symbol) ? series.get(symbol).bars : null);
        return { phase, refusal: refusal !== null ? refusal : refused ? refused.refusal : null, sources, front: bars(FRONT), next: bars(NEXT), index: bars(INDEX) };
      },
    };
  }

  // ---- the words ----

  const DATASET = "vn30-basis-1m";
  const INSTALL = `vth plugins install equitysi/${DATASET}`;
  const follow = (sources) => `vth data follow ${sources[FRONT] ? sources[FRONT].dataset : DATASET}`;
  const NONE = "–";
  const NO_BARS = `No ${FRONT} bars yet.`;
  const OPENING = "Starts at 09:00, when the index has its first bar";
  const TO_FOLLOW = "To keep the data current:";
  const READING = "Reading the bars.";
  const EXTREME = "Outside ±3";
  const DEFAULTS = { interval: "1m", window: 60 };
  const INDEX_OPEN = 9 * 60;

  /** Why a figure is missing. `few_sessions` is shorter where the volume itself is drawn. */
  function reasonText(why, figure) {
    switch (why.reason) {
      case "missing":
        return { [FRONT]: NO_BARS, [INDEX]: "The basis needs the VN30 index.", [NEXT]: "The calendar spread needs VN30F2M." }[why.symbol];
      case "no_bars":
        return NO_BARS;
      case "no_bars_today":
        return "No trades today.";
      case "no_earlier_session":
        return "No earlier session to compare with.";
      case "new_contract":
        return "New contract, no earlier close.";
      case "opening":
        return OPENING;
      case "no_common":
        return figure === "calendar_spread" ? `No common minute of ${NEXT} and ${FRONT}.` : `No common minute of ${FRONT} and ${INDEX}.`;
      case "collecting":
        return `Collecting: ${why.have} of ${why.need} bars${why.since === "roll" ? " since the roll" : ""}.`;
      case "flat":
        return "The basis did not move.";
      case "few_sessions":
        return figure === "usual" ? `Usual level needs ${why.need} sessions.` : `Needs ${why.need} sessions. This dataset has ${why.have}.`;
      case "no_usual":
        return "No usual volume to compare with.";
    }
    throw new RangeError(`no words for ${why.reason}`);
  }

  /** The view of an address, `interval=5m&window=120`, and which parts of it the page does not have. */
  function readQuery(text) {
    const params = new URLSearchParams(text);
    const interval = params.get("interval") || DEFAULTS.interval;
    const window = params.get("window") || String(DEFAULTS.window);
    const wrong = [];
    if (!F.INTERVALS.includes(interval)) wrong.push("an interval");
    if (!F.WINDOWS.map(String).includes(window)) wrong.push("a window");
    return {
      interval: wrong.includes("an interval") ? DEFAULTS.interval : interval,
      window: wrong.includes("a window") ? DEFAULTS.window : Number(window),
      wrong,
    };
  }

  /** The address of a view: the defaults are left out. */
  function queryOf({ interval, window }) {
    const params = {};
    if (interval !== DEFAULTS.interval) params.interval = interval;
    if (window !== DEFAULTS.window) params.window = String(window);
    return params;
  }

  const addressNote = ({ interval, window, wrong }) =>
    wrong.length === 0 ? null : `Showing ${interval} bars and a window of ${window}: the address had ${wrong.join(" and ")} the page does not have`;

  /** `24 s ago`, `11 min ago`, `20 h ago`, `3 days ago`. */
  function ageText(ms) {
    const seconds = Math.max(0, Math.round(ms / 1000));
    if (seconds < 60) return `${seconds} s ago`;
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return `${minutes} min ago`;
    const hours = Math.floor(minutes / 60);
    return hours < 48 ? `${hours} h ago` : `${Math.floor(hours / 24)} days ago`;
  }

  /** `10:42`, and with the day when it is not today's: `14:45, Wed 23 Dec`. */
  const barTime = (end, now) => (C.dateOf(end) === C.dateOf(now) ? C.clockText(end) : `${C.clockText(end)}, ${C.weekdayText(end)}`);

  /** What stands over the figures: the `chip` with the state of the page, the words beside it (`beside`), a line with the command
   * that helps (`follow`), a `notice`, and whether it `covers` the page, when there is nothing to draw. */
  function headOf({ state, figures, now }) {
    const command = follow(state.sources);
    const refused = state.refusal === null ? null : { tone: "danger", icon: "shield", title: `vth refused the read: ${state.refusal}`, retry: true };
    if (state.phase === "reading") {
      return refused
        ? { chip: { label: "Refused", tone: "danger", icon: "alert" }, notice: refused, covers: true }
        : { chip: { label: READING, tone: "info", icon: "refresh" } };
    }
    if (!state.sources[FRONT]) {
      const text = `${FRONT} is in no dataset on this PC. One recipe brings it, with ${NEXT} and the ${INDEX} index. Get it with:`;
      return { chip: { label: "No dataset", icon: "database" }, empty: { title: NO_BARS, text, label: "Install command", command: INSTALL }, notice: refused, covers: true };
    }
    if (figures.last === null) {
      const text = `The dataset is on this PC and holds no bar of ${FRONT}. New bars come only while the dataset is followed. ${TO_FOLLOW}`;
      return { chip: { label: "No bars", icon: "clock" }, beside: "No time yet", empty: { title: NO_BARS, text, label: "Follow command", command }, notice: refused, covers: true };
    }
    const at = barTime(figures.last_time, now);
    const age = ageText(now - figures.last_time);
    const open = figures.state === "live" || figures.state === "stopped";
    if (open && !figures.bar_today) {
      // A bar of an earlier day is not live, and nobody can tell a feed that stopped from a holiday.
      const text = `The last bar is ${at}. A holiday has no bars, and so has a day whose dataset nobody follows. ${TO_FOLLOW}`;
      const holiday = figures.state === "stopped" ? { tone: "info", icon: "clock", title: "No bars today", text, label: "Follow command", command } : null;
      return { chip: { label: `Last bar ${at}`, icon: "clock" }, beside: age, notice: refused || holiday };
    }
    switch (figures.state) {
      case "live":
        return { chip: { label: `Live, last bar ${at}`, tone: "success", dot: true }, beside: age, notice: refused };
      case "stopped":
        return { chip: { label: "Stopped", tone: "warning", icon: "clock" }, beside: age, follow: { text: `No new bars since ${at}. ${TO_FOLLOW}`, command }, notice: refused };
      case "auction":
        return { chip: { label: "Closing auction", icon: "clock" }, beside: `Last bar ${at}, ${age}`, notice: refused };
      default:
        return { chip: { label: `Closed. Last bar ${C.clockText(figures.last_time)}, ${C.weekdayText(figures.last_time)}`, icon: "clock" }, beside: age, notice: refused };
    }
  }

  /** What the tab of the host says of the page. A refused read is told on the page, with its own Retry; the page itself runs. */
  function statusOf(head) {
    const text = (head.notice && head.notice.title) || (head.empty && head.empty.title) || (head.follow && head.follow.text.split(". ")[0]) || head.chip.label;
    return { state: "running", detail: text.slice(0, 200) };
  }

  const BASIS_WORDS = { up: "above the index", down: "below the index", level: "level with the index" };
  const Z_WORDS = { up: "above its mean", down: "below its mean", level: "at its mean" };
  const SPREAD_WORDS = { up: `${NEXT} is above`, down: `${NEXT} is below`, level: "both are level" };

  /** The six figures of now, in their order. A figure that is not there has `value: null` and the reason in `sub`. */
  function tilesOf(figures, now) {
    const tile = (id, label, names, shown) => {
      const name = names.find((entry) => figures[entry] === null);
      return name === undefined ? { id, label, ...shown() } : { id, label, value: null, sub: reasonText(figures.reasons[name], name) };
    };
    const signed = (value, words) => ({ value: C.signedText(value), sign: C.signOf(value), word: words[C.signOf(value)] });
    return [
      tile("last", "Last price", ["last"], () => ({ value: C.pointsText(figures.last), unit: "pts", sub: `Last bar ${barTime(figures.last_time, now)}` })),
      tile("change", "Change", ["change"], () => ({
        value: `${C.signedText(figures.change, 1)} (${C.signedText(figures.change_pct)}%)`,
        sub: "since the previous close",
        sign: C.signOf(figures.change, 1),
        toned: true,
      })),
      tile("basis", "Basis", ["basis"], () => ({ ...signed(figures.basis, BASIS_WORDS), unit: "pts", sub: `Premium ${C.signedText(figures.premium)}%` })),
      tile("zscore", "z-score", ["zscore"], () => ({
        ...signed(figures.zscore, Z_WORDS),
        sub: `${figures.zscore_window} bars of 1 minute`,
        flag: Math.abs(figures.zscore) > 3 ? EXTREME : null,
      })),
      tile("calendar_spread", "Calendar spread", ["calendar_spread"], () => ({ ...signed(figures.calendar_spread, SPREAD_WORDS), unit: "pts", sub: `${NEXT} minus ${FRONT}` })),
      tile("volume", "Volume today", ["volume_today"], () => ({
        value: C.contractsText(figures.volume_today),
        unit: "contracts",
        sub: figures.volume_ratio === null ? reasonText(figures.reasons.volume_ratio, "volume_ratio") : `${ratioText(figures.volume_ratio)} usual`,
      })),
    ];
  }

  const ratioText = (value) => `${C.pointsText(value)}×`;

  /** A tile as one sentence for a screen reader: "Basis, plus 7.20 points, premium plus 0.39 percent, above the index". */
  function spokenTile(tile) {
    if (tile.value === null) return `${tile.label}, no figure. ${tile.sub}`;
    const inWords = (text) => text.replace(/\+/g, "plus ").replace(/−/g, "minus ").replace(/%/g, " percent").replace(/×/g, " times").replace("Premium", "premium");
    const unit = tile.id === "change" || tile.unit === "pts" ? " points" : tile.unit ? ` ${tile.unit}` : "";
    const [value, share] = tile.value.replace(")", "").split(" (");
    return [tile.label, inWords(value) + unit, share && inWords(share), inWords(tile.sub), tile.word, tile.flag].filter(Boolean).join(", ");
  }

  const count = (value, one) => `${value} ${one}${value === 1 ? "" : "s"}`;
  /** `60 bars of 1 minute, 1 hour` */
  const windowText = (n) => `${n} bars of 1 minute, ${n % 60 === 0 ? count(n / 60, "hour") : count(n, "minute")}`;
  const usedText = ({ used, total }, name) => (used[name] === total[name] ? null : `Uses ${used[name]} of ${total[name]} bars`);

  /** `Basis: last +7.20, lowest +5.31, highest +7.41`: what a drawing says to a screen reader. */
  function summaryOf(name, values, text) {
    const drawn = values.filter((value) => value !== null);
    if (drawn.length === 0) return `${name}: no values`;
    const low = drawn.reduce((a, b) => Math.min(a, b));
    const high = drawn.reduce((a, b) => Math.max(a, b));
    return `${name}: last ${text(drawn[drawn.length - 1])}, lowest ${text(low)}, highest ${text(high)}`;
  }

  const SIZES = { "1m": "1-minute", "5m": "5-minute", "15m": "15-minute", "1h": "1-hour" };
  const CANDLE_HEIGHT = 250;
  const VOLUME_HEIGHT = 56;
  const SMALL_HEIGHT = 164;
  const GUIDES = [2, -2, 3, -3].map((value) => ({ value, weight: Math.abs(value) === 2 ? "near" : "far" }));

  /** The five panels, by id: `what` it is, the words of its state (`text`, `progress` from 0 to 1, the `command` that brings a missing
   * dataset), the `notes` under it, `chart(view)` for the drawing, or null when there is nothing to draw, and `read(at)` for the reading of
   * one bar. */
  function panelsOf(figures, interval) {
    const { candles, reasons, rolls } = figures;
    const slots = C.slotsOf(candles, interval, rolls, figures.last_time);
    const rollBars = slots.flatMap((slot, at) => (slot.roll ? [at] : []));
    const marks = C.marksOf(slots);
    const valuesOf = (series) => series.map((point) => point.value);
    const has = (values) => values.some((value) => value !== null);
    const drawing = (summary, panes, lines = marks) => (view) => ({ summary, panes: panes(view), marks: lines, ticks: C.timeTicks(slots, view) });
    const said = (name) => {
      const why = reasons[name];
      if (!why) return {};
      return { text: reasonText(why, name), command: why.reason === "missing" ? INSTALL : null, progress: why.reason === "collecting" ? why.have / why.need : null };
    };
    const noIndex = (slot) => (slot.minutes <= INDEX_OPEN ? "VN30 starts at 09:00" : "no VN30 bar at this time");

    const basis = valuesOf(figures.basis_series);
    const zscores = valuesOf(figures.zscore_series);
    const spread = valuesOf(figures.calendar_series);
    const volumes = valuesOf(figures.volume_series);
    const usual = valuesOf(figures.usual_series);
    const points = (value) => `${C.signedText(value)} points`;
    const signedLine = (id, values, series) => (view) => [
      { id, height: SMALL_HEIGHT, ...C.signedAxis(values, view), zero: true, lines: [{ values, series, breaks: rollBars }] },
    ];
    const reading = (label, value, text, words, extra) => ({ label, value: text(value), sign: C.signOf(value), word: words[C.signOf(value)], ...extra });

    const today = slots.findIndex((slot) => slot.date === slots[slots.length - 1].date);
    const noTrades = figures.volume_today === null;
    const panels = {
      candles: {
        what: `${SIZES[interval]} candles in points, with the volume in contracts`,
        notes: ["Hollow candle: closed at or above its open. Filled: closed below it. Bars under it: volume."],
        chart: drawing(summaryOf(`${FRONT} candles, close`, candles.map((bar) => bar.close), (value) => C.pointsText(value)), (view) => {
          const axis = C.volumeAxis(volumes, view);
          return [
            { id: "price", height: CANDLE_HEIGHT, ...C.priceAxis(candles, view), candles },
            { id: "candle-volume", height: VOLUME_HEIGHT, ...axis, bars: { values: volumes, strongFrom: 0 }, edges: C.edgesOf(volumes, axis.hold, view, C.contractsText) },
          ];
        }),
        read(at) {
          const bar = candles[at];
          // None on the first bar of a new contract: the close before it is another contract's.
          const before = slots[at].roll || at === 0 ? null : candles[at - 1].close;
          const items = [["Open", bar.open], ["High", bar.high], ["Low", bar.low], ["Close", bar.close]].map(([label, value]) => ({ label, value: C.pointsText(value) }));
          items.push({ label: "Volume", value: C.contractsText(bar.volume) });
          if (before) {
            const change = (bar.close / before - 1) * 100;
            items.push({ label: "Change", value: `${C.signedText(change)}%`, sign: C.signOf(change), toned: true });
          }
          return items;
        },
      },
      basis: {
        ...said("basis"),
        what: `Basis = ${FRONT} − ${INDEX}, in points`,
        notes: [slots.some((slot) => slot.minutes <= INDEX_OPEN) && !(reasons.basis && reasons.basis.reason === "opening") ? OPENING : null, reasons.basis ? null : usedText(figures, "basis")],
        chart: has(basis) ? drawing(summaryOf("Basis", basis, points), signedLine("basis", basis, "basis")) : null,
        read(at) {
          if (basis[at] === null) return [{ label: "Basis", value: NONE, word: noIndex(slots[at]) }];
          return [reading("Basis", basis[at], points, BASIS_WORDS), { label: "Premium", value: `${C.signedText(figures.basis_series[at].premium)}%` }];
        },
      },
      zscore: {
        ...said("zscore"),
        what: windowText(figures.zscore_window),
        notes: [`In standard deviations, with dashed lines at ±2 and ±3.${rollBars.length > 0 ? " The line restarts at the roll." : ""}`],
        // It stands as soon as there is a basis, before the first z-score: the roll and the scale are on it.
        chart: has(basis)
          ? drawing(summaryOf("z-score of the basis", zscores, (value) => C.signedText(value)), (view) => [
              { id: "zscore", height: SMALL_HEIGHT, ...C.Z_AXIS, zero: true, guides: GUIDES, lines: [{ values: zscores, series: "zscore" }], edges: C.edgesOf(zscores, C.Z_AXIS.hold, view, (value) => C.signedText(value)) },
            ])
          : null,
        read(at) {
          const point = figures.zscore_series[at];
          if (point.value !== null) return [reading("z-score", point.value, (value) => C.signedText(value), Z_WORDS, { flag: Math.abs(point.value) > 3 ? EXTREME : null })];
          return [{ label: "z-score", value: NONE, word: point.reason === "flat" ? "the basis did not move" : point.reason ? "collecting bars" : noIndex(slots[at]) }];
        },
      },
      calendar_spread: {
        ...said("calendar_spread"),
        what: `Spread = ${NEXT} − ${FRONT}, in points`,
        notes: [reasons.calendar_spread ? null : usedText(figures, "calendar_spread")],
        chart: has(spread) ? drawing(summaryOf("Calendar spread", spread, points), signedLine("calendar-spread", spread, "calendar-spread")) : null,
        read: (at) => [spread[at] === null ? { label: "Spread", value: NONE, word: `no ${NEXT} bar at this time` } : reading("Spread", spread[at], points, SPREAD_WORDS)],
      },
      volume: {
        ...(noTrades ? said("volume_today") : reasons.usual_series ? { text: reasonText(reasons.usual_series, "usual") } : {}),
        what: "Contracts in each bar",
        aside: figures.volume_ratio === null ? null : [`${ratioText(figures.volume_ratio)} usual`, `today to ${C.clockText(figures.last_time)}`],
        notes: [reasons.usual_series ? null : "Usual: the mean of the same clock time over the last 5 to 20 sessions."],
        // The day of the volume runs on over a roll, so there it has the line of any session.
        chart: drawing(
          summaryOf("Volume", volumes, (value) => `${C.contractsText(value)} contracts`),
          (view) => {
            const axis = C.volumeAxis(volumes.map((value, at) => Math.max(value, usual[at] || 0)), view);
            const lines = has(usual) ? [{ values: usual, series: "usual" }] : [];
            const strongFrom = noTrades ? volumes.length : today;
            return [{ id: "volume", height: SMALL_HEIGHT, ...axis, bars: { values: volumes, strongFrom, series: "volume" }, lines, edges: C.edgesOf(volumes, axis.hold, view, C.contractsText) }];
          },
          C.marksOf(slots, false),
        ),
        read(at) {
          const items = [{ label: "Volume", value: C.contractsText(volumes[at]), mark: "bar" }];
          if (usual[at] !== null) items.push({ label: "Usual", value: C.contractsText(usual[at]), mark: "line" });
          if (usual[at]) items.push({ label: "Against usual", value: ratioText(volumes[at] / usual[at]) });
          return items;
        },
      },
    };
    return {
      bars: slots.length,
      panels,
      timeAt: (at) => `${C.dayText(slots[at].t)} ${C.clockText(slots[at].t)}`,
      noteAt(at) {
        const slot = slots[at];
        return slot.roll || (slot.lunch ? "First bar after lunch" : slot.partial ? "Bar not finished" : null);
      },
    };
  }

  /** The line under the panels: which datasets the bars are of. */
  function dataLine(sources) {
    const symbols = F.NEEDED.filter((symbol) => sources[symbol]);
    const datasets = [...new Set(symbols.map((symbol) => sources[symbol].dataset))];
    const list = symbols.length > 1 ? `${symbols.slice(0, -1).join(", ")} and ${symbols[symbols.length - 1]}` : symbols.join("");
    return `Data: ${list} from vth, dataset${datasets.length > 1 ? "s" : ""} ${datasets.join(", ")}. Times are Vietnam time.`;
  }

  // ---- the page ----

  const { h, icon, arrow } = C;
  const PANELS = [
    { id: "candles", title: `${FRONT} candles`, name: `${FRONT} candles`, full: true, height: CANDLE_HEIGHT + VOLUME_HEIGHT },
    { id: "basis", title: "Basis", name: "the basis", height: SMALL_HEIGHT },
    { id: "zscore", title: "z-score of the basis", name: "the z-score", height: SMALL_HEIGHT },
    { id: "calendar_spread", title: "Calendar spread", name: "the calendar spread", height: SMALL_HEIGHT },
    { id: "volume", title: "Volume against usual", name: "the volume against usual", height: SMALL_HEIGHT },
  ];
  const TILES = ["Last price", "Change", "Basis", "z-score", "Calendar spread", "Volume today"];
  /** How often the age of the last bar and the state of the page are looked at again. */
  const TICK_MS = 5000;
  /** A read that takes longer than this says that it is still working. */
  const SLOW_MS = 10000;

  /** Puts new children into an element when what they show has changed, and hides it when there are none: an element that says the same
   * is left alone, with the focus and the selection in it. */
  function region(element) {
    let shown = null;
    element.hidden = true;
    return (what, build) => {
      const key = JSON.stringify(what);
      if (key === shown) return;
      shown = key;
      const children = what === null ? [] : build();
      element.replaceChildren(...children);
      element.hidden = children.length === 0;
    };
  }

  /** One of a few values, as buttons in a row with one Tab stop; the arrow keys choose. */
  function segmented(label, options, choose) {
    const buttons = options.map((option) =>
      h("button", { type: "button", role: "radio", class: "segment", text: option, on: { click: () => choose(option), keydown: (event) => onKey(event, option) } }),
    );
    function onKey(event, option) {
      const at = options.indexOf(option);
      const last = options.length - 1;
      const next = { ArrowRight: at === last ? 0 : at + 1, ArrowDown: at === last ? 0 : at + 1, ArrowLeft: at === 0 ? last : at - 1, ArrowUp: at === 0 ? last : at - 1, Home: 0, End: last }[event.key];
      if (next === undefined) return;
      event.preventDefault();
      buttons[next].focus();
      choose(options[next]);
    }
    return {
      element: h("div", { class: "segmented", role: "radiogroup", "aria-label": label }, ...buttons),
      set(value) {
        buttons.forEach((button, at) => {
          button.setAttribute("aria-checked", String(options[at] === value));
          button.setAttribute("tabindex", options[at] === value ? "0" : "-1");
        });
      },
    };
  }

  /** A command in a box with its Copy button. The host gives a page no clipboard, so the command is selected and copied by the browser;
   * where it refuses, it stays selected for the keys. */
  function commandBox(label, command) {
    const code = h("pre", { class: "command", tabindex: 0, "aria-label": label }, h("code", { translate: "no", text: command }));
    const word = h("span", { text: "Copy" });
    const said = h("span", { class: "spoken", role: "status" });
    const button = h("button", { type: "button", class: "button", "aria-label": `Copy: ${label}`, on: { click: copy } }, icon("copy"), word);
    function copy() {
      const selection = window.getSelection();
      selection.selectAllChildren(code);
      const copied = document.execCommand("copy");
      if (copied) selection.removeAllRanges();
      word.textContent = copied ? "Copied" : "Selected";
      button.replaceChildren(icon(copied ? "check" : "copy"), word);
      said.textContent = copied ? `${label} copied to the clipboard` : `${label} selected, copy it with the keyboard`;
    }
    return h("div", { class: "command-box" }, code, button, said);
  }

  function noticeBox(notice, retry) {
    const action = notice.retry ? h("div", {}, h("button", { type: "button", class: "button", text: "Retry", on: { click: retry } })) : null;
    const box = h(
      "div",
      { class: "notice", "data-tone": notice.tone, role: notice.tone === "danger" ? "alert" : "status" },
      h("span", { class: "notice-icon" }, icon(notice.icon || "info", 16)),
      h("div", { class: "notice-body" }, h("strong", { text: notice.title }), notice.text ? h("span", { text: notice.text }) : null, action),
    );
    return [box, ...(notice.command ? [commandBox(notice.label, notice.command)] : [])];
  }

  const emptyPage = (empty) => [h("h2", { text: empty.title }), h("p", { class: "muted", text: empty.text }), commandBox(empty.label, empty.command)];

  function chip({ label, tone, dot, icon: name }) {
    // The label of a live page changes every minute and is not read out.
    return h("span", { class: "chip", "data-tone": tone, role: dot ? null : "status" }, dot ? h("span", { class: "chip-dot", "aria-hidden": "true" }) : null, name ? icon(name) : null, h("span", { text: label }));
  }

  function tileBox(tile) {
    const value = h("span", { class: "tile-value", "data-way": tile.toned ? tile.sign : null, "data-none": tile.value === null }, arrow(tile.sign), h("span", { text: tile.value === null ? NONE : tile.value }));
    const row = h("span", { class: "tile-row" }, value, tile.unit ? h("span", { class: "tile-sub", text: tile.unit }) : null, tile.flag ? h("span", { class: "flag", text: tile.flag }) : null);
    return [
      h("span", { class: "spoken", text: spokenTile(tile) }),
      h("span", { class: "tile-sub", "aria-hidden": "true", text: tile.label }),
      h("span", { class: "tile-shown", "aria-hidden": "true" }, row, h("span", { class: "tile-sub", "data-reason": tile.value === null, text: tile.sub })),
    ];
  }

  const bone = (name) => h("span", { class: name ? `bone ${name}` : "bone", "aria-hidden": "true" });
  const bones = (n, name) => Array.from({ length: n }, () => bone(name));

  function chartSkeleton(height, slow) {
    const lines = Array.from({ length: 4 }, () => h("span", { class: "bone-line" }));
    return [
      h("div", { class: "bone-chart", style: `grid-template-rows:${height}px 9px`, "aria-hidden": "true" }, h("div", {}, ...bones(4)), h("div", {}, ...lines, bone("bone-area")), h("div", {}, ...bones(5))),
      ...(slow ? [h("span", { class: "slow", role: "status" }, h("span", { "aria-hidden": "true" }), h("span", { text: "Still working..." }))] : []),
    ];
  }

  const readingItem = ({ label, value, sign, word, flag, toned, mark }) =>
    h(
      "span",
      { class: "reading-item" },
      mark ? h("span", { class: "key", "data-kind": mark }) : null,
      h("span", { class: "muted", text: label }),
      h("span", { class: "reading-value", "data-way": toned ? sign : null }, arrow(sign), h("span", { text: value })),
      word ? h("span", { class: "muted", text: word }) : null,
      flag ? h("span", { class: "flag", text: flag }) : null,
    );

  /** A panel: its head, the words of its state and the reading over the chart, the chart or why there is none, and its notes. */
  function panelBox({ id, title, name, full, height }, cross, control) {
    const what = h("p", { class: "muted", text: READING });
    const aside = h("div", { class: "panel-aside" });
    const text = h("div", { class: "panel-state" });
    const reading = h("p", { class: "reading", "aria-hidden": "true" });
    const over = h("div", { class: "panel-over" }, text, reading);
    const body = h("div", { class: "panel-body" });
    const under = h("div", { class: "panel-under" });
    const chart = C.axisChart(name, cross);
    const setAside = control ? null : region(aside);
    const setText = region(text);
    const setBody = region(body);
    const setUnder = region(under);
    if (control) aside.append(control);
    const heading = h("h2", { id: `title-${id}`, text: title });
    const element = h(
      "section",
      { class: "panel", "data-panel": id, "data-full": full, "aria-labelledby": `title-${id}` },
      h("div", { class: "panel-head" }, h("div", { class: "panel-titles" }, heading, what), aside),
      over,
      body,
      under,
    );
    let drawn = false;
    return {
      element,
      loading(slow) {
        over.hidden = true;
        if (control) aside.hidden = true;
        setBody({ slow }, () => chartSkeleton(height, slow));
      },
      draw(panel, view) {
        const spec = panel.chart === null ? null : panel.chart(view);
        const notes = spec ? panel.notes.filter(Boolean) : [];
        drawn = spec !== null;
        what.textContent = panel.what;
        over.hidden = !drawn;
        if (control) aside.hidden = false;
        else setAside(panel.aside || null, () => [h("strong", { text: panel.aside[0] }), h("span", { class: "muted", text: panel.aside[1] })]);
        setText(drawn && panel.text ? [panel.text, panel.progress] : null, () => [
          h("span", { text: panel.text }),
          typeof panel.progress === "number"
            ? h("div", { class: "progress", role: "progressbar", "aria-label": panel.text, "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": Math.round(panel.progress * 100) }, h("span", { style: `width:${(panel.progress * 100).toFixed(1)}%` }))
            : null,
        ].filter(Boolean));
        if (drawn) {
          setBody("chart", () => [chart.element]);
          chart.draw(spec, view);
        } else {
          setBody([panel.text, panel.command], () => {
            const help = panel.command ? [h("span", { class: "muted", text: "Get it with:" }), commandBox("Install command", panel.command)] : [];
            return [h("div", { class: "empty-panel", style: `min-height:${height}px` }, h("div", {}, h("span", { text: panel.text }), ...help))];
          });
        }
        setUnder(notes.length > 0 ? notes : null, () => notes.map((note) => h("p", { class: "muted", text: note })));
        body.setAttribute("data-from", drawn ? "over" : "head");
        body.setAttribute("data-to", notes.length > 0 ? "under" : "end");
      },
      /** The reading of the bar at `index`, or of the last one. */
      point(model, index, view) {
        if (!drawn) return;
        const at = index === null ? view.total - 1 : index;
        const items = model.panels[id].read(at);
        const note = model.noteAt(at);
        const time = model.timeAt(at);
        reading.replaceChildren(h("span", { class: "muted", text: time }), ...items.map(readingItem), ...(note ? [h("span", { class: "muted", text: note })] : []));
        const words = items.map((item) => [item.label, item.value, item.word, item.flag].filter(Boolean).join(" "));
        chart.point(index, view, `${time}. ${[...words, note].filter(Boolean).join("; ")}`);
      },
    };
  }

  /** The buttons that move the part of a long read that is drawn; they move the five charts together. */
  function pager(cross) {
    const words = h("span", { class: "muted" });
    const button = (label, name, run) => h("button", { type: "button", class: "button", "data-quiet": !name, on: { click: run } }, name ? icon(name) : null, h("span", { text: label }));
    const earlier = button("Earlier bars", "chevronLeft", cross.earlier);
    const later = button("Later bars", "chevronRight", cross.later);
    const newest = button("Newest bars", null, cross.newest);
    const element = h("div", { class: "pager" }, words, earlier, later, newest);
    return {
      element,
      set({ start, count: size, total }) {
        element.hidden = total <= size;
        words.textContent = `Bars ${C.contractsText(start + 1)} to ${C.contractsText(start + size)} of ${C.contractsText(total)}`;
        earlier.disabled = start === 0;
        later.disabled = newest.disabled = start + size >= total;
      },
    };
  }

  function startPage(root) {
    const { vth } = window;
    const now = () => Date.now();
    let query = readQuery(window.vthQuery || window.location.search);
    let figures = null;
    let model = null;
    let timer = null;
    let told = "";
    const opened = now();

    const setTheme = (theme) => document.documentElement.setAttribute("data-theme", theme === "dark" ? "dark" : "light");
    const choose = (next) => {
      query = { ...query, ...next, wrong: [] };
      vth.ui.setQuery(queryOf(query)).catch(() => {});
      figures = null;
      draw();
    };

    const cross = C.crosshair({ moved: () => point(), turned: () => drawPanels() });
    const intervals = segmented("Interval", F.INTERVALS, (interval) => choose({ interval }));
    const windows = segmented("Window", F.WINDOWS.map(String), (value) => choose({ window: Number(value) }));
    const pages = pager(cross);
    const controls = { candles: pages.element, zscore: windows.element };
    const panels = PANELS.map((panel) => ({ id: panel.id, box: panelBox(panel, cross, controls[panel.id]) }));

    const make = (name) => h("div", { class: name });
    const [state, follows, notice, empty, note] = [make("state"), make("follow"), make("stack"), make("empty-page"), make("stack")];
    const tiles = h("ul", { class: "tiles", "aria-label": "Figures of now" });
    const grid = h("div", { class: "panels" }, ...panels.map(({ box }) => box.element));
    const source = h("p", { class: "source muted" });
    const charts = h("div", { class: "room", role: "group", "aria-label": "Charts" }, grid);
    const content = h("div", { class: "stack" }, note, h("div", { class: "room" }, tiles), charts, source);
    const regions = { state: region(state), follow: region(follows), notice: region(notice), empty: region(empty), note: region(note), tiles: region(tiles), source: region(source) };
    root.replaceChildren(h("header", {}, h("div", { class: "head" }, state, intervals.element), follows), notice, empty, content);

    function point() {
      for (const { box } of panels) box.point(model, cross.index, cross.view);
    }
    function drawPanels() {
      for (const { id, box } of panels) box.draw(model.panels[id], cross.view);
      pages.set(cross.view);
      point();
    }

    /** The figures are worked out again when the bars or the view changed, and when the clock changes what they say: a new day or
     * another state. The rest of the time only the age of the last bar moves. */
    function draw() {
      const bars = reader.state();
      const at = now();
      if (figures && (figures.state !== F.stateOf(at, figures.last_time) || C.dateOf(at) !== C.dateOf(figures.at))) figures = null;
      const fresh = figures === null && bars.phase === "ready";
      if (fresh) figures = { ...F.figuresOf({ front: bars.front, next: bars.next, index: bars.index, now: at, window: query.window, interval: query.interval }), at };

      const head = headOf({ state: bars, figures, now: at });
      regions.state([head.chip, head.beside], () => [chip(head.chip), ...(head.beside ? [h("span", { class: "muted", text: head.beside })] : [])]);
      regions.follow(head.follow || null, () => [h("span", { text: head.follow.text }), commandBox("Follow command", head.follow.command)]);
      regions.notice(head.notice || null, () => noticeBox(head.notice, reader.retry));
      regions.empty(head.empty || null, () => emptyPage(head.empty));
      content.hidden = Boolean(head.covers);
      intervals.element.hidden = Boolean(head.covers);
      intervals.set(query.interval);
      windows.set(String(query.window));
      const status = statusOf(head);
      if (told !== JSON.stringify(status)) {
        told = JSON.stringify(status);
        vth.ui.setStatus(status).catch(() => {});
      }
      if (head.covers) return;

      const words = addressNote(query);
      regions.note(words, () => noticeBox({ tone: "info", title: words, text: "Change the interval or the window to write them into the address." }));
      if (!figures) {
        regions.tiles("loading", () => TILES.map((label) => h("li", { class: "tile" }, h("span", { class: "tile-sub", text: label }), h("span", { class: "tile-value" }, bone(), h("span", { class: "spoken", text: "Loading" })), h("span", { class: "tile-sub", text: "\u00a0" }))));
        for (const { box } of panels) box.loading(box === panels[0].box && at - opened >= SLOW_MS);
        pages.element.hidden = true;
        return;
      }
      const shown = tilesOf(figures, at);
      regions.tiles(shown, () => shown.map((tile) => h("li", { class: "tile", "data-tile": tile.id }, ...tileBox(tile))));
      regions.source(dataLine(bars.sources), () => [dataLine(bars.sources)]);
      if (fresh) {
        model = panelsOf(figures, query.interval);
        cross.size(model.bars);
        drawPanels();
      }
    }

    // Bars of several symbols arrive one after the other: they are drawn together.
    const changed = () => {
      figures = null;
      if (timer !== null) return;
      timer = setTimeout(() => {
        timer = null;
        draw();
      }, 20);
    };
    const reader = createReader({ vth, now, changed });

    setTheme(window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    vth.hello().then((host) => setTheme(host.theme)).catch(() => {});
    vth.ui.onTheme(setTheme);
    vth.ui.onRetry(reader.retry);
    grid.addEventListener("touchmove", cross.keepStill, { passive: false });
    // A press outside the charts puts the reading away.
    document.addEventListener("pointerdown", (event) => {
      if (!grid.contains(event.target)) cross.dismiss();
    });
    draw();
    reader.start();
    setInterval(() => {
      reader.tick();
      draw();
    }, TICK_MS);
  }

  return { addressNote, ageText, createReader, dataLine, headOf, lastPartEnd, panelsOf, queryOf, readQuery, reasonText, spokenTile, startPage, statusOf, tilesOf, windowText };
})();

if (typeof module !== "undefined") module.exports = VnfPage;
else VnfPage.startPage(document.getElementById("page"));
