"use strict";
// System monitor: the CPU (total and per core), memory and swap, disks, network rate and the vth server process of the
// machine that runs vth, one reading every 1, 2, 5 or 10 s (default 2 s, kept in the address as ?interval=5). It reads
// through host API 2 (vth.system, permission system.read) and nothing else; its manifest's `connect` is empty, so the
// page's policy lets nothing leave the browser. The top half of this file is pure and is tested with `node --test`;
// the bottom half (the page) runs only inside the host's frame.

const INTERVALS_S = [1, 2, 5, 10];
const DEFAULT_INTERVAL_S = 2;
const METRICS = ["cpu", "memory", "disk", "network", "process"];
const HISTORY = 60;
const UNKNOWN = "unknown";

/** `?interval=5` as {interval, fallback}: 1, 2, 5 or 10. Missing is the default; anything else is the default and says so. */
function readInterval(query) {
  const text = new URLSearchParams(query || "").get("interval");
  if (text === null || text === "") return { interval: DEFAULT_INTERVAL_S, fallback: false };
  const value = Number(text);
  return INTERVALS_S.includes(value) && String(value) === text ? { interval: value, fallback: false } : { interval: DEFAULT_INTERVAL_S, fallback: true };
}

/** The address query of an interval: the default writes none. */
const intervalQuery = (interval) => (interval === DEFAULT_INTERVAL_S ? {} : { interval: String(interval) });

const isNumber = (value) => typeof value === "number" && Number.isFinite(value);
const BYTE_UNITS = ["B", "KiB", "MiB", "GiB", "TiB", "PiB"];

/** 1536 is "1.5 KiB": binary units, one decimal from KiB up. A missing figure is "unknown", never 0. */
function formatBytes(value) {
  if (!isNumber(value)) return UNKNOWN;
  let size = Math.max(0, value);
  let unit = 0;
  while (size >= 1024 && unit < BYTE_UNITS.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return unit === 0 ? `${Math.round(size)} B` : `${size.toFixed(1)} ${BYTE_UNITS[unit]}`;
}

const formatRate = (value) => (isNumber(value) ? `${formatBytes(value)}/s` : UNKNOWN);

/** A percent as the host sends it (37.4), one decimal. */
const formatLoad = (value) => (isNumber(value) ? `${value.toFixed(1)} %` : UNKNOWN);

/** 3 d 4 h, 4 h 12 min, 12 min 9 s, 9 s. */
function formatUptime(seconds) {
  if (!isNumber(seconds)) return UNKNOWN;
  const whole = Math.max(0, Math.floor(seconds));
  const days = Math.floor(whole / 86400);
  const hours = Math.floor((whole % 86400) / 3600);
  const minutes = Math.floor((whole % 3600) / 60);
  if (days > 0) return `${days} d ${hours} h`;
  if (hours > 0) return `${hours} h ${minutes} min`;
  return minutes > 0 ? `${minutes} min ${whole % 60} s` : `${whole} s`;
}

/** How full a disk is, in percent with one decimal; null for a disk with no size. */
const diskPercent = (disk) => (isNumber(disk.total) && disk.total > 0 && isNumber(disk.used) ? Math.round((disk.used / disk.total) * 1000) / 10 : null);

/** The disks, the fullest first. */
function disksByFill(disks) {
  return [...disks].sort((a, b) => (diskPercent(b) ?? -1) - (diskPercent(a) ?? -1) || String(a.mount).localeCompare(String(b.mount)));
}

/** The words of one core, which are also its hover text: "Core 3: 41.2 %". */
const coreText = (core, percent) => `Core ${core}: ${formatLoad(percent)}`;

/** `list` with `value` appended, at most `max` long (oldest dropped). A missing value is not kept. */
function pushHistory(list, value, max = HISTORY) {
  if (!isNumber(value)) return list;
  const next = [...list, value];
  return next.length > max ? next.slice(next.length - max) : next;
}

/** The `points` of an SVG polyline drawing `values` in a `width` x `height` box, from 0 to `top` (or the highest value). */
function sparkPoints(values, width, height, top) {
  if (values.length === 0) return "";
  const high = Math.max(top ?? 0, ...values) || 1;
  const step = values.length > 1 ? width / (values.length - 1) : 0;
  return values.map((value, n) => `${(n * step).toFixed(1)},${(height - (Math.max(0, value) / high) * height).toFixed(1)}`).join(" ");
}

/** What the page says when the host refuses a read: {kind, title, text}. UNAVAILABLE is a build that cannot sample. */
function refusal(error) {
  const code = error && error.code;
  const message = String((error && error.message) || error || "no answer").slice(0, 160);
  if (code === "UNAVAILABLE") {
    return { kind: "unavailable", title: "This server cannot read system numbers", text: `The host answered UNAVAILABLE: ${message}. Nothing is drawn until it can; the plugin does not guess.` };
  }
  if (code === "PERMISSION") {
    return { kind: "refused", title: "The host refused system.read", text: `The host answered PERMISSION: ${message}.` };
  }
  if (code === "RATE_LIMITED") {
    return { kind: "busy", title: "The host is busy", text: "The host asked to slow down. The plugin tries again." };
  }
  return { kind: "error", title: "The host could not answer", text: `${code || "Error"}: ${message}.` };
}

/** The status line for the host's tab, at most 200 characters. */
function statusOf(sample, interval) {
  if (!sample || !sample.cpu) return `Waiting for the first reading (every ${interval} s).`;
  const memory = sample.memory && isNumber(sample.memory.percent) ? `, memory ${formatLoad(sample.memory.percent)}` : "";
  return `CPU ${formatLoad(sample.cpu.percent)}${memory}, every ${interval} s.`.slice(0, 200);
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    INTERVALS_S, DEFAULT_INTERVAL_S, METRICS, UNKNOWN, readInterval, intervalQuery, formatBytes, formatRate, formatLoad, formatUptime,
    diskPercent, disksByFill, coreText, pushHistory, sparkPoints, refusal, statusOf,
  };
}

// ---- the page (runs only in the host's frame, where `window.vth` exists) ------------------------------------------

function startPage() {
  const vth = window.vth;
  const $ = (id) => document.getElementById(id);
  const quiet = (promise) => Promise.resolve(promise).catch(() => undefined);
  const view = readInterval(window.vthQuery);
  const state = { interval: view.interval, subscription: null, sample: null, cpu: [], rx: [], tx: [], run: 0, hover: {} };

  const select = $("interval");
  for (const seconds of INTERVALS_S) {
    const option = document.createElement("option");
    option.value = String(seconds);
    option.textContent = `${seconds} s`;
    select.append(option);
  }
  select.value = String(state.interval);
  if (view.fallback) {
    $("note").textContent = `The address had an interval this plugin does not have: showing every ${DEFAULT_INTERVAL_S} s.`;
  }

  let lastStatus = "";
  const status = (kind, detail) => {
    const key = `${kind}|${detail}`;
    $("state").textContent = detail;
    $("state").dataset.state = kind;
    if (key === lastStatus) return;
    lastStatus = key;
    quiet(vth.ui.setStatus({ state: kind, detail: String(detail).slice(0, 200) }));
  };

  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  // The namespace of SVG, taken from the page's own <svg> so that no address is written here.
  const SVG = $("svg-ns").namespaceURI;
  const svgEl = (tag, attrs) => {
    const node = document.createElementNS(SVG, tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    return node;
  };

  /** A line of the last readings; pointing at it shows the reading under the pointer in `readout`. */
  const spark = (values, top, label, format, readout) => {
    const box = svgEl("svg", { viewBox: "0 0 240 36", preserveAspectRatio: "none", class: "spark", role: "img", "aria-label": label });
    box.append(svgEl("polyline", { points: sparkPoints(values, 240, 34, top), transform: "translate(0 1)" }));
    box.addEventListener("pointermove", (event) => {
      const rect = box.getBoundingClientRect();
      const at = Math.round(((event.clientX - rect.left) / Math.max(1, rect.width)) * (values.length - 1));
      const value = values[Math.max(0, Math.min(values.length - 1, at))];
      const ago = (values.length - 1 - at) * state.interval;
      readout.textContent = value === undefined ? "" : `${format(value)}, ${ago === 0 ? "now" : `${ago} s ago`}`;
    });
    box.addEventListener("pointerleave", () => {
      readout.textContent = "";
    });
    return box;
  };

  const meter = (label, used, total, text) => {
    const wrap = el("div", "meter");
    wrap.setAttribute("role", "meter");
    wrap.setAttribute("aria-label", label);
    wrap.setAttribute("aria-valuemin", "0");
    wrap.setAttribute("aria-valuemax", "100");
    const percent = isNumber(used) && isNumber(total) && total > 0 ? Math.min(100, (used / total) * 100) : 0;
    wrap.setAttribute("aria-valuenow", percent.toFixed(1));
    wrap.title = text;
    const fill = el("div", "fill");
    fill.style.width = `${percent.toFixed(1)}%`;
    if (percent >= 90) fill.dataset.level = "high";
    else if (percent >= 75) fill.dataset.level = "mid";
    wrap.append(fill);
    const row = el("div", "meter-row");
    row.append(el("span", "meter-label", label), el("span", "num", text));
    const box = el("div", "meter-box");
    box.append(row, wrap);
    return box;
  };

  const card = (title, extra) => {
    const section = el("section", "card");
    const head = el("h2", null, title);
    section.append(head);
    if (extra) head.append(extra);
    return section;
  };

  const showEmpty = (title, text) => {
    const box = el("div", "empty");
    box.append(el("strong", null, title), el("p", null, text));
    $("body").replaceChildren(box);
  };

  const render = () => {
    const sample = state.sample;
    if (!sample) {
      showEmpty("No reading yet", `The host has not sent a reading yet. The first one comes within ${state.interval} s.`);
      return;
    }
    $("at").textContent = sample.at ? `Reading at ${new Date(sample.at).toLocaleTimeString()}` : "";
    const parts = [];

    // CPU: total, its last readings, and a bar for each core.
    const cpuReadout = el("span", "readout num");
    const cpu = card("CPU", cpuReadout);
    if (sample.cpu) {
      const top = el("div", "big-row");
      const cores = Array.isArray(sample.cpu.cores) ? sample.cpu.cores : [];
      top.append(el("span", "big num", formatLoad(sample.cpu.percent)), el("span", "muted", `total, ${cores.length} ${cores.length === 1 ? "core" : "cores"}`));
      top.append(spark(state.cpu, 100, "CPU total, last readings", formatLoad, cpuReadout));
      const bars = el("div", "cores");
      bars.setAttribute("role", "list");
      bars.setAttribute("aria-label", "CPU load per core");
      cores.forEach((percent, core) => {
        const bar = el("div", "core");
        bar.setAttribute("role", "listitem");
        bar.title = coreText(core, percent);
        bar.setAttribute("aria-label", bar.title);
        const fill = el("div", "core-fill");
        fill.style.height = `${Math.max(0, Math.min(100, isNumber(percent) ? percent : 0))}%`;
        bar.append(fill);
        bar.addEventListener("pointerenter", () => {
          cpuReadout.textContent = coreText(core, percent);
        });
        bar.addEventListener("pointerleave", () => {
          cpuReadout.textContent = "";
        });
        bars.append(bar);
      });
      cpu.append(top, bars);
    } else cpu.append(el("p", "muted", `CPU: ${UNKNOWN}`));
    parts.push(cpu);

    const grid = el("div", "grid");
    const memory = card("Memory");
    if (sample.memory) {
      const m = sample.memory;
      memory.append(meter("RAM", m.used, m.total, `${formatBytes(m.used)} of ${formatBytes(m.total)} (${formatLoad(m.percent)})`));
      if (!isNumber(m.swap_total) || !isNumber(m.swap_used)) memory.append(el("p", "muted", `Swap: ${UNKNOWN}`));
      else if (m.swap_total === 0) memory.append(el("p", "muted", "No swap"));
      else memory.append(meter("Swap", m.swap_used, m.swap_total, `${formatBytes(m.swap_used)} of ${formatBytes(m.swap_total)}`));
    } else memory.append(el("p", "muted", `Memory: ${UNKNOWN}`));
    grid.append(memory);

    const netReadout = el("span", "readout num");
    const network = card("Network", netReadout);
    const net = sample.network || {};
    const top = Math.max(1, ...state.rx, ...state.tx);
    for (const [label, value, list] of [["Receiving", net.rx_bytes_per_s, state.rx], ["Sending", net.tx_bytes_per_s, state.tx]]) {
      const row = el("div", "net-row");
      row.append(el("span", "meter-label", label), el("span", "num", formatRate(value)), spark(list, top, `${label}, last readings`, formatRate, netReadout));
      network.append(row);
    }
    grid.append(network);

    const proc = card("The vth process");
    if (sample.process) {
      const p = sample.process;
      const list = el("dl", "kv");
      for (const [label, value] of [
        ["Process id", isNumber(p.pid) ? String(p.pid) : UNKNOWN],
        ["CPU", formatLoad(p.cpu_percent)],
        ["Memory (rss)", formatBytes(p.rss)],
        ["Threads", isNumber(p.threads) ? String(p.threads) : UNKNOWN],
        ["Uptime", formatUptime(p.uptime_s)],
      ]) {
        list.append(el("dt", null, label), el("dd", "num", value));
      }
      proc.append(list);
    } else proc.append(el("p", "muted", `Process: ${UNKNOWN}`));
    grid.append(proc);
    parts.push(grid);

    const disks = card("Disks");
    if (!Array.isArray(sample.disk)) disks.append(el("p", "muted", `Disks: ${UNKNOWN}`));
    else if (sample.disk.length === 0) disks.append(el("p", "muted", "No disk to list."));
    else {
      const list = el("div", "disks");
      for (const disk of disksByFill(sample.disk)) {
        const percent = diskPercent(disk);
        const box = meter(String(disk.mount), disk.used, disk.total, `${formatBytes(disk.used)} of ${formatBytes(disk.total)} (${percent === null ? UNKNOWN : formatLoad(percent)})`);
        box.querySelector(".meter-label").append(el("span", "fs", ` ${disk.fs || ""}`));
        list.append(box);
      }
      disks.append(list);
    }
    parts.push(disks);
    $("body").replaceChildren(...parts);
  };

  // A hidden tab gets no readings (the host pauses it): the mark says so.
  function paused() {
    $("live").textContent = document.hidden ? "Paused" : "Live";
    $("live").classList.toggle("off", document.hidden);
  }

  const take = (sample) => {
    if (!sample || typeof sample !== "object") return;
    state.sample = sample;
    if (sample.cpu) state.cpu = pushHistory(state.cpu, sample.cpu.percent);
    if (sample.network) {
      state.rx = pushHistory(state.rx, sample.network.rx_bytes_per_s);
      state.tx = pushHistory(state.tx, sample.network.tx_bytes_per_s);
    }
    $("live").hidden = false;
    paused();
    render();
    status("running", statusOf(sample, state.interval));
  };

  const fail = (error) => {
    const why = refusal(error);
    $("live").hidden = true;
    state.sample = null;
    showEmpty(why.title, why.text);
    status("disconnected", why.title);
  };

  const stop = async () => {
    const old = state.subscription;
    state.subscription = null;
    if (old !== null) await quiet(vth.system.unsubscribe(old));
  };

  const start = async () => {
    const run = ++state.run;
    await stop();
    status("running", statusOf(state.sample, state.interval));
    if (!state.sample) render();
    try {
      // The first reading at once (the subscription's first event comes one interval later).
      if (!state.sample) take(await vth.system.sample({ metrics: METRICS }));
      const id = await vth.system.subscribe({ metrics: METRICS, interval_ms: state.interval * 1000 }, (sample) => {
        if (run === state.run) take(sample);
      });
      if (run !== state.run) quiet(vth.system.unsubscribe(id));
      else state.subscription = id;
    } catch (error) {
      if (run === state.run) fail(error);
    }
  };

  select.addEventListener("change", () => {
    const next = Number(select.value);
    if (!INTERVALS_S.includes(next) || next === state.interval) return;
    state.interval = next;
    $("note").textContent = "";
    quiet(vth.ui.setQuery(intervalQuery(next)));
    start();
  });
  document.addEventListener("visibilitychange", paused);
  vth.ui.onRetry(() => start());
  vth.ui.onTheme((theme) => {
    document.documentElement.dataset.theme = theme === "dark" ? "dark" : "light";
  });

  (async () => {
    try {
      const hello = await vth.hello();
      document.documentElement.dataset.theme = hello && hello.theme === "dark" ? "dark" : "light";
    } catch {
      // keep the browser's own theme
    }
    if (!vth.system) {
      select.disabled = true;
      showEmpty("This vth has no system numbers", "This plugin needs host API 2 (vth.system), which this host does not offer. Update vth to read the numbers of this server.");
      status("disconnected", "The host has no host API 2 (vth.system).");
      return;
    }
    await start();
  })();
}

if (typeof window !== "undefined" && window.vth) startPage();
