"use strict";
// System glance: the CPU, memory, disks and network of the vth server, live, and the token use of
// your agent sessions. A worker plugin of a community owner: one classic script that vth runs in a
// Web Worker with no page. It has no DOM, no storage and no network (`connect` is empty), so it can
// read system.read and usage.read data and has no way to send it anywhere. It draws by sending the
// host a view (vth.view.render), a tree of data the host draws with its own components, and answers
// each control event (vth.view.onEvent) with a new view.
//
// The top half is pure (state in, view out) and tested with `node --test`; start() at the bottom is
// the only code that talks to `vth`, and it runs only inside the host.

/** Samples kept for the chart: 60 samples, 2 minutes at one sample every 2 seconds. */
const HISTORY = 60;
const INTERVAL_MS = 2000;
const METRICS = ["cpu", "memory", "disk", "network"];
const GROUPS = [
  { value: "model", label: "Model" },
  { value: "day", label: "Day" },
  { value: "harness", label: "Harness" },
];
const USAGE_ROWS = 12;
const LOAD_ZONES = [
  { to: 60, tone: "up" },
  { to: 85, tone: "warn" },
  { to: 100, tone: "down" },
];

const UTC_TIME = /^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](\.[0-9]{1,9})?Z$/;

/** `value` if it is a finite number, else null: the view takes no NaN, no Infinity, no string. */
function num(value) {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** The first state: nothing read yet, live, usage by model. */
function initialState() {
  return { sample: null, cpu: [], memory: [], times: [], usage: null, group: GROUPS[0].value, live: true, error: null };
}

/** The state after one system sample: the latest sample, and its time, CPU and memory in the
 * history. A time that is not a UTC time of the view is kept as null. */
function withSample(state, sample) {
  const keep = (list, value) => [...list, value].slice(-HISTORY);
  const at = sample && typeof sample.at === "string" && UTC_TIME.test(sample.at) ? sample.at : null;
  return {
    ...state,
    sample,
    cpu: keep(state.cpu, num(sample && sample.cpu && sample.cpu.percent)),
    memory: keep(state.memory, num(sample && sample.memory && sample.memory.percent)),
    times: keep(state.times, at),
    error: null,
  };
}

/** The chart's times when every kept sample has one, else none (the chart then counts samples). */
function chartTimes(state) {
  return state.times.length > 0 && state.times.every((at) => at !== null) ? { times: state.times } : {};
}

/** The state after the person used the control `key` with `value`; null for an event it ignores. */
function afterEvent(state, key, value) {
  if (key === "group" && GROUPS.some((group) => group.value === value) && value !== state.group) {
    return { ...state, group: value, usage: null };
  }
  if (key === "live" && typeof value === "boolean" && value !== state.live) return { ...state, live: value };
  return null;
}

/** A data node's props, with `status: "loading"` while its data has not come. */
function loading(props, ready) {
  return ready ? props : { ...props, status: "loading" };
}

/** The used share of a disk in percent points, or null when its size is unknown. */
function diskPercent(disk) {
  const used = num(disk.used);
  const total = num(disk.total);
  return used !== null && total ? (used / total) * 100 : null;
}

function systemView(state) {
  const sample = state.sample;
  const percent = { as: "percent", decimals: 1 };
  const perSecond = { as: "bytes", decimals: 1 };
  const disks = sample && Array.isArray(sample.disk) ? sample.disk : [];
  const network = (sample && sample.network) || {};
  return {
    t: "Stack",
    props: { gap: 4 },
    children: [
      {
        t: "Grid",
        props: { columns: 4, gap: 3 },
        children: [
          {
            t: "Gauge",
            props: loading({ label: "CPU", value: num(sample && sample.cpu && sample.cpu.percent), max: 100, format: percent, zones: LOAD_ZONES }, sample),
          },
          {
            t: "Gauge",
            props: loading({ label: "Memory", value: num(sample && sample.memory && sample.memory.percent), max: 100, format: percent, zones: LOAD_ZONES }, sample),
          },
          {
            t: "Metric",
            props: loading({ label: "Received", value: num(network.rx_bytes_per_s), format: perSecond, note: "per second" }, sample),
          },
          {
            t: "Metric",
            props: loading({ label: "Sent", value: num(network.tx_bytes_per_s), format: perSecond, note: "per second" }, sample),
          },
        ],
      },
      {
        t: "LineChart",
        props: loading(
          {
            title: "CPU and memory, last 2 minutes",
            ...chartTimes(state),
            series: [
              { name: "CPU", values: state.cpu, tone: "accent" },
              { name: "Memory", values: state.memory, tone: "up" },
            ],
            format: percent,
            yMin: 0,
            yMax: 100,
            height: "md",
          },
          state.cpu.length > 0,
        ),
      },
      {
        t: "Table",
        props: loading(
          {
            caption: "Disks",
            columns: [
              { key: "mount", title: "Mount" },
              { key: "fs", title: "File system" },
              { key: "used", title: "Used", align: "end", format: { as: "bytes", decimals: 1 } },
              { key: "total", title: "Size", align: "end", format: { as: "bytes", decimals: 1 } },
              { key: "share", title: "Full", align: "end", format: percent },
            ],
            rows: disks.slice(0, 20).map((disk) => ({
              mount: String(disk.mount ?? "").slice(0, 200),
              fs: String(disk.fs ?? "").slice(0, 40),
              used: num(disk.used),
              total: num(disk.total),
              share: diskPercent(disk),
            })),
          },
          sample,
        ),
      },
      { t: "Toggle", key: "live", props: { label: "Live (every 2 seconds)", value: state.live } },
    ],
  };
}

function usageView(state) {
  const rows = state.usage && Array.isArray(state.usage.rows) ? state.usage.rows.slice(0, USAGE_ROWS) : [];
  const tokens = (row, name) => num(row[name]) ?? 0;
  return {
    t: "Stack",
    props: { gap: 4 },
    children: [
      { t: "Select", key: "group", props: { label: "Usage by", options: GROUPS, value: state.group } },
      {
        t: "BarChart",
        props: loading(
          {
            title: "Tokens",
            categories: rows.map((row) => String(row.key ?? "").slice(0, 200)),
            series: [
              { name: "Input", values: rows.map((row) => tokens(row, "input_tokens")), tone: "accent" },
              { name: "Output", values: rows.map((row) => tokens(row, "output_tokens")), tone: "up" },
              { name: "Cache", values: rows.map((row) => tokens(row, "cache_tokens")), tone: "muted" },
            ],
            stacked: true,
            format: { as: "number" },
            height: "md",
          },
          state.usage,
        ),
      },
      {
        t: "Table",
        props: loading(
          {
            columns: [
              { key: "key", title: "Key" },
              { key: "turns", title: "Turns", align: "end", format: { as: "number" } },
              { key: "tokens", title: "Tokens", align: "end", format: { as: "number" } },
              { key: "cost", title: "Cost", align: "end", format: { as: "money", currency: "USD", decimals: 2 } },
            ],
            rows: rows.map((row) => ({
              key: String(row.key ?? "").slice(0, 200),
              turns: num(row.turns),
              tokens: tokens(row, "input_tokens") + tokens(row, "output_tokens"),
              cost: row.cost_known ? num(row.cost_usd) : null,
            })),
          },
          state.usage,
        ),
      },
    ],
  };
}

/** The view of `state` as a vth.view.v1 tree: data only, no HTML, no URL, no style. */
function viewOf(state) {
  const children = [
    {
      t: "Row",
      props: { justify: "between", align: "center" },
      children: [
        { t: "Heading", props: { text: "System glance", level: 2 } },
        { t: "Badge", props: state.live ? { text: "Live", tone: "up" } : { text: "Paused", tone: "muted" } },
      ],
    },
  ];
  if (state.error) children.push({ t: "Alert", props: { tone: "error", text: state.error.slice(0, 2000) } });
  children.push({
    t: "Tabs",
    props: {
      tabs: [
        { key: "system", title: "System" },
        { key: "usage", title: "Usage" },
      ],
      initial: "system",
    },
    children: [systemView(state), usageView(state)],
  });
  return { t: "Stack", props: { gap: 4 }, children };
}

if (typeof module !== "undefined") {
  module.exports = { GROUPS, HISTORY, METRICS, afterEvent, initialState, viewOf, withSample };
}

// ------------------------------------------------------------------------- the host side

/** Run `read`, and once more after `waitMs` when the host answers RATE_LIMITED. */
async function retryOnce(read, waitMs) {
  try {
    return await read();
  } catch (error) {
    if (!error || error.code !== "RATE_LIMITED") throw error;
    await new Promise((resolve) => setTimeout(resolve, waitMs));
    return read();
  }
}

function start() {
  let state = initialState();
  // A generation per subscription: a stop or a newer start makes an older answer stale.
  let systemGen = 0;
  let systemId = null;
  let usageGen = 0;
  let usageId = null;
  const draw = () => vth.view.render(viewOf(state)).catch(() => {});
  const running = () => vth.ui.setStatus({ state: "running" }).catch(() => {});
  const fail = (error) => {
    const why = error && error.message ? error.message : String(error);
    state = { ...state, error: `The host refused a read: ${why}` };
    draw();
    vth.ui.setStatus({ state: "disconnected", detail: state.error.slice(0, 200) }).catch(() => {});
  };

  const stopSystem = () => {
    systemGen += 1;
    if (systemId !== null) vth.system.unsubscribe(systemId).catch(() => {});
    systemId = null;
  };
  const watchSystem = async () => {
    stopSystem();
    const gen = systemGen;
    try {
      const id = await vth.system.subscribe({ metrics: METRICS, interval_ms: INTERVAL_MS }, (sample) => {
        if (gen !== systemGen) return;
        state = withSample(state, sample);
        draw();
      });
      if (gen !== systemGen) {
        vth.system.unsubscribe(id).catch(() => {});
        return;
      }
      systemId = id;
      running();
    } catch (error) {
      if (gen === systemGen) fail(error);
    }
  };

  const watchUsage = async () => {
    usageGen += 1;
    const gen = usageGen;
    if (usageId !== null) vth.usage.unsubscribe(usageId).catch(() => {});
    usageId = null;
    const query = { group_by: state.group };
    try {
      const summary = await retryOnce(() => vth.usage.summary(query), 2100);
      if (gen !== usageGen) return;
      state = { ...state, usage: summary };
      draw();
      const id = await vth.usage.subscribe(query, (next) => {
        if (gen !== usageGen) return;
        state = { ...state, usage: next };
        draw();
      });
      if (gen !== usageGen) {
        vth.usage.unsubscribe(id).catch(() => {});
        return;
      }
      usageId = id;
      running();
    } catch (error) {
      if (gen === usageGen) fail(error);
    }
  };

  vth.view.onEvent((event) => {
    const next = afterEvent(state, event.key, event.value);
    if (next === null) return;
    const before = state;
    state = next;
    draw();
    if (next.group !== before.group) watchUsage();
    if (next.live !== before.live) {
      if (next.live) watchSystem();
      else stopSystem();
    }
  });
  vth.ui.onRetry(() => {
    state = { ...state, error: null };
    draw();
    if (state.live) watchSystem();
    watchUsage();
  });
  vth.ui.setTitle("System glance").catch(() => {});
  draw();
  vth.system
    .sample({ metrics: METRICS })
    .then((sample) => {
      if (state.live && state.cpu.length === 0) {
        state = withSample(state, sample);
        draw();
      }
    })
    .catch(() => {});
  watchSystem();
  watchUsage();
}

if (typeof vth !== "undefined") start();
