"use strict";
// Usage and cost: the tokens and the cost of the chat turns vth has stored, for today, 7 and 30 days, by day, model and
// harness. It reads through host API 2 (vth.usage, permission usage.read): token and cost figures only, never a
// message, a title or an id. A new stored turn reaches the tab through the subscription within about 5 s. A cost the
// harness did not report is "unknown", never 0, and a total that misses some is "at least". The manifest's `connect`
// is empty, so the page's policy lets nothing leave the browser. The top half of this file is pure and is tested with
// `node --test`; the bottom half (the page) runs only inside the host's frame.

const GROUPS = ["day", "model", "harness"];
const GROUP_LABEL = { day: "Day", model: "Model", harness: "Harness" };
const DAYS = 30;
const PERIODS = [
  { id: "today", label: "Today", days: 1 },
  { id: "week", label: "7 days", days: 7 },
  { id: "month", label: "30 days", days: 30 },
];
// usage.summary answers at most once per 2 s: the first reads are spaced by this much.
const SUMMARY_GAP_MS = 2100;
const UNKNOWN = "unknown";

const isNumber = (value) => typeof value === "number" && Number.isFinite(value);

/** `?by=model`: day, model or harness. Missing is day; anything else is day and says so. */
function readGroup(query) {
  const text = new URLSearchParams(query || "").get("by");
  if (text === null || text === "") return { by: "day", fallback: false };
  return GROUPS.includes(text) ? { by: text, fallback: false } : { by: "day", fallback: true };
}

const groupQuery = (by) => (by === "day" ? {} : { by });

/** The UTC day of a time, "YYYY-MM-DD". */
const dayOf = (time) => new Date(time).toISOString().slice(0, 10);

/** The day `days - 1` days before `today` ("YYYY-MM-DD"), so that `days` days end with today. */
function firstDay(today, days) {
  const when = new Date(`${today}T00:00:00Z`);
  when.setUTCDate(when.getUTCDate() - (days - 1));
  return dayOf(when);
}

/** The `since` of the reads: the start of the first of the last 30 UTC days. */
const sinceOf = (today) => `${firstDay(today, DAYS)}T00:00:00Z`;

/** Only well-formed rows; a figure that is not a number is null (unknown). */
function cleanRows(rows) {
  if (!Array.isArray(rows)) return [];
  const out = [];
  for (const row of rows) {
    if (!row || typeof row.key !== "string") continue;
    out.push({
      key: row.key,
      turns: isNumber(row.turns) ? row.turns : 0,
      input_tokens: isNumber(row.input_tokens) ? row.input_tokens : null,
      output_tokens: isNumber(row.output_tokens) ? row.output_tokens : null,
      cache_tokens: isNumber(row.cache_tokens) ? row.cache_tokens : null,
      cost_usd: isNumber(row.cost_usd) ? row.cost_usd : null,
      cost_known: row.cost_known === true && isNumber(row.cost_usd),
    });
  }
  return out;
}

/** A sum of a column: {value, partial}. No known cell: value null. Some cells unknown: partial. */
function sumOf(rows, column) {
  let value = null;
  let partial = false;
  for (const row of rows) {
    if (isNumber(row[column])) value = (value ?? 0) + row[column];
    else partial = true;
  }
  return { value, partial: partial && value !== null };
}

/** The total of rows: turns, each token column, and the cost (`known` is false when some turn had no cost). */
function totalOf(rows) {
  const cost = sumOf(rows, "cost_usd");
  const known = rows.every((row) => row.cost_known);
  return {
    turns: rows.reduce((total, row) => total + row.turns, 0),
    input: sumOf(rows, "input_tokens"),
    output: sumOf(rows, "output_tokens"),
    cache: sumOf(rows, "cache_tokens"),
    // No row at all is no turn: a known cost of 0.
    cost: cost.value ?? (known ? 0 : null),
    known,
  };
}

/** The total of the by-day rows of the last `days` days that end with `today`. */
function periodTotal(dayRows, days, today) {
  const from = firstDay(today, days);
  return totalOf(dayRows.filter((row) => row.key >= from && row.key <= today));
}

const money = (value) => `$${value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/**
 * The words of a cost. Every turn's cost known: "$12.40" (a true $0.00 too). Some unknown: "at least $12.40". None
 * known: "unknown". A missing cost is never shown as 0.
 */
function costText(cost, known) {
  if (!isNumber(cost)) return UNKNOWN;
  return known ? money(cost) : cost > 0 ? `at least ${money(cost)}` : UNKNOWN;
}

/** Tokens: 1,204 below 10,000, then 3.2M; a sum that misses some cells says "at least". */
function tokensText(sum) {
  const value = sum && typeof sum === "object" ? sum.value : sum;
  if (!isNumber(value)) return UNKNOWN;
  const text = value < 10000 ? value.toLocaleString("en-US") : new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(value);
  return sum && typeof sum === "object" && sum.partial ? `at least ${text}` : text;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** A row's key as shown: a day reads "Dec 05", a model or harness as it is. */
function keyLabel(by, key) {
  if (by !== "day" || !/^\d{4}-\d{2}-\d{2}$/.test(key)) return key;
  return `${MONTHS[Number(key.slice(5, 7)) - 1]} ${key.slice(8, 10)}`;
}

/** The 30 days ending with `today`, each with its row (or an empty day). */
function dayBars(dayRows, today) {
  const byKey = new Map(dayRows.map((row) => [row.key, row]));
  const out = [];
  for (let back = DAYS - 1; back >= 0; back -= 1) {
    const key = firstDay(today, back + 1);
    out.push(byKey.get(key) ?? { key, turns: 0, input_tokens: 0, output_tokens: 0, cache_tokens: 0, cost_usd: 0, cost_known: true });
  }
  return out;
}

/** The words of one day's bar, which are also its hover text. */
const dayText = (row) => `${keyLabel("day", row.key)}: ${costText(row.cost_usd, row.cost_known)}, ${row.turns} ${row.turns === 1 ? "turn" : "turns"}`;

/** The keys of the rows that a new turn changed (their turns grew, or they are new). */
function freshKeys(before, after) {
  const turns = new Map(before.map((row) => [row.key, row.turns]));
  return after.filter((row) => (turns.get(row.key) ?? 0) < row.turns).map((row) => row.key);
}

/** The rows of a table as shown: days newest first; models and harnesses by cost, then turns, then name. */
function tableRows(by, rows) {
  if (by === "day") return [...rows].sort((a, b) => b.key.localeCompare(a.key));
  return [...rows].sort((a, b) => (b.cost_usd ?? -1) - (a.cost_usd ?? -1) || b.turns - a.turns || a.key.localeCompare(b.key));
}

/** The status line for the host's tab. */
function statusOf(dayRows, today) {
  const sum = periodTotal(dayRows, 1, today);
  return `Today ${costText(sum.cost, sum.known)}, ${sum.turns} ${sum.turns === 1 ? "turn" : "turns"}.`;
}

/** What the page says when the host refuses a read. */
function refusal(error) {
  const code = error && error.code;
  const message = String((error && error.message) || error || "no answer").slice(0, 160);
  if (code === "UNAVAILABLE") return { kind: "unavailable", title: "Usage cannot be read on this server", text: `The host answered UNAVAILABLE: ${message}.` };
  if (code === "PERMISSION") return { kind: "refused", title: "The host refused usage.read", text: `The host answered PERMISSION: ${message}.` };
  return { kind: "error", title: "The host could not answer", text: `${code || "Error"}: ${message}.` };
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    GROUPS, DAYS, PERIODS, UNKNOWN, readGroup, groupQuery, dayOf, firstDay, sinceOf, cleanRows, sumOf, totalOf, periodTotal, costText,
    tokensText, keyLabel, dayBars, dayText, freshKeys, tableRows, statusOf, refusal,
  };
}

// ---- the page (runs only in the host's frame, where `window.vth` exists) ------------------------------------------

function startPage() {
  const vth = window.vth;
  const $ = (id) => document.getElementById(id);
  const quiet = (promise) => Promise.resolve(promise).catch(() => undefined);
  const view = readGroup(window.vthQuery);
  const state = { by: view.by, rows: { day: null, model: null, harness: null }, fresh: new Set(), subs: [], run: 0, today: dayOf(Date.now()), failed: null };

  const select = $("group");
  for (const by of GROUPS) {
    const option = document.createElement("option");
    option.value = by;
    option.textContent = GROUP_LABEL[by];
    select.append(option);
  }
  select.value = state.by;
  if (view.fallback) $("note").textContent = "The address had a grouping this plugin does not have: showing by day.";

  let lastStatus = "";
  const status = (kind, detail) => {
    $("state").textContent = detail;
    $("state").dataset.state = kind;
    const key = `${kind}|${detail}`;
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
  const showEmpty = (title, text) => {
    const box = el("div", "empty");
    box.append(el("strong", null, title), el("p", null, text));
    $("body").replaceChildren(box);
  };

  const render = () => {
    if (state.failed) {
      showEmpty(state.failed.title, state.failed.text);
      return;
    }
    const days = state.rows.day;
    if (days === null) {
      showEmpty("Reading the usage", "The first figures come from the host in a moment.");
      return;
    }
    if (days.length === 0) {
      showEmpty("No turns yet", "Tokens and cost appear here after the first chat turn is stored. Only token and cost figures are read, never message text.");
      return;
    }
    const parts = [];

    const periods = el("div", "periods");
    for (const period of PERIODS) {
      const sum = periodTotal(days, period.days, state.today);
      const box = el("section", "card period");
      if (!sum.known) box.dataset.partial = "true";
      box.append(el("h2", null, period.label), el("div", "big num", costText(sum.cost, sum.known)));
      box.append(el("div", "muted", `${sum.turns.toLocaleString("en-US")} ${sum.turns === 1 ? "turn" : "turns"}`));
      box.append(el("div", "muted num", `in ${tokensText(sum.input)} · out ${tokensText(sum.output)} · cache ${tokensText(sum.cache)}`));
      box.title = `${period.label}: ${costText(sum.cost, sum.known)}${sum.known ? "" : " (some turns have no cost)"}`;
      periods.append(box);
    }
    parts.push(periods);

    const readout = el("span", "readout num");
    const chart = el("section", "card");
    const head = el("h2", null, "Cost by day, last 30 days");
    head.append(readout);
    chart.append(head);
    const bars = el("div", "days");
    bars.setAttribute("role", "list");
    bars.setAttribute("aria-label", "Cost by day, last 30 days");
    const list = dayBars(days, state.today);
    const top = Math.max(0.01, ...list.map((row) => row.cost_usd ?? 0));
    list.forEach((row, n) => {
      const bar = el("div", "day");
      bar.setAttribute("role", "listitem");
      bar.title = dayText(row);
      bar.setAttribute("aria-label", bar.title);
      const fill = el("div", "day-fill");
      if (!isNumber(row.cost_usd) || !row.cost_known) fill.dataset.unknown = "true";
      fill.style.height = isNumber(row.cost_usd) && row.cost_usd > 0 ? `${Math.max(2, (row.cost_usd / top) * 100).toFixed(1)}%` : row.turns > 0 ? "100%" : "0";
      if (state.fresh.has(`day:${row.key}`)) bar.dataset.fresh = "true";
      bar.append(fill);
      if (n % 5 === 4 || n === list.length - 1) bar.append(el("span", "tick", keyLabel("day", row.key)));
      bar.addEventListener("pointerenter", () => {
        readout.textContent = dayText(row);
      });
      bar.addEventListener("pointerleave", () => {
        readout.textContent = "";
      });
      bars.append(bar);
    });
    chart.append(bars);
    parts.push(chart);

    const rows = state.rows[state.by];
    const tableCard = el("section", "card");
    tableCard.append(el("h2", null, `By ${state.by}`));
    if (rows === null) tableCard.append(el("p", "muted", "Reading this grouping."));
    else {
      const table = el("table", "grid-table");
      table.setAttribute("aria-label", `Usage by ${state.by}, last 30 days`);
      const thead = el("thead");
      const headRow = el("tr");
      for (const [label, cls] of [[GROUP_LABEL[state.by]], ["Turns", "n"], ["Input", "n"], ["Output", "n"], ["Cache", "n"], ["Cost", "n"]]) headRow.append(el("th", cls, label));
      thead.append(headRow);
      const tbody = el("tbody");
      for (const row of tableRows(state.by, rows)) {
        const tr = el("tr");
        if (state.fresh.has(`${state.by}:${row.key}`)) tr.dataset.fresh = "true";
        const name = el("td", state.by === "day" ? "num" : "key", keyLabel(state.by, row.key));
        if (tr.dataset.fresh) name.append(el("span", "badge", "new"));
        tr.append(
          name,
          el("td", "n num", row.turns.toLocaleString("en-US")),
          el("td", "n num", tokensText(row.input_tokens)),
          el("td", "n num", tokensText(row.output_tokens)),
          el("td", "n num", tokensText(row.cache_tokens)),
          el("td", `n num${row.cost_known ? "" : " unknown"}`, costText(row.cost_usd, row.cost_known)),
        );
        tbody.append(tr);
      }
      const total = totalOf(rows);
      const tfoot = el("tfoot");
      const foot = el("tr");
      foot.append(
        el("td", null, `Total, ${rows.length} ${rows.length === 1 ? "row" : "rows"}`),
        el("td", "n num", total.turns.toLocaleString("en-US")),
        el("td", "n num", tokensText(total.input)),
        el("td", "n num", tokensText(total.output)),
        el("td", "n num", tokensText(total.cache)),
        el("td", "n num", costText(total.cost, total.known)),
      );
      tfoot.append(foot);
      table.append(thead, tbody, tfoot);
      const scroll = el("div", "scroll");
      scroll.append(table);
      tableCard.append(scroll);
    }
    parts.push(tableCard);
    parts.push(el("p", "muted foot", "Only token and cost figures of stored turns are read: no message text, no title, no id. A cost a harness did not report is unknown, never 0."));
    $("body").replaceChildren(...parts);
  };

  let freshTimer = null;
  const take = (by, data, marked) => {
    const rows = cleanRows(data && data.rows);
    const before = state.rows[by];
    state.rows[by] = rows;
    if (marked && before) {
      for (const key of freshKeys(before, rows)) state.fresh.add(`${by}:${key}`);
      clearTimeout(freshTimer);
      freshTimer = setTimeout(() => {
        state.fresh.clear();
        render();
      }, 8000);
    }
    if (state.rows.day) status("running", statusOf(state.rows.day, state.today));
    render();
  };

  const stop = async () => {
    const old = state.subs;
    state.subs = [];
    await Promise.all(old.map((id) => quiet(vth.usage.unsubscribe(id))));
  };

  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  const start = async () => {
    const run = ++state.run;
    await stop();
    state.today = dayOf(Date.now());
    state.failed = null;
    state.rows = { day: null, model: null, harness: null };
    render();
    status("running", "Reading the usage.");
    const since = sinceOf(state.today);
    try {
      for (const by of GROUPS) {
        const id = await vth.usage.subscribe({ group_by: by, since }, (data) => {
          if (run === state.run) take(by, data, true);
        });
        if (run !== state.run) {
          quiet(vth.usage.unsubscribe(id));
          return;
        }
        state.subs.push(id);
      }
      // The first figures: day first (the totals), then the grouping on screen, then the other one.
      const order = ["day", ...GROUPS.filter((by) => by !== "day" && by === state.by), ...GROUPS.filter((by) => by !== "day" && by !== state.by)];
      for (const [n, by] of order.entries()) {
        if (n > 0) await wait(SUMMARY_GAP_MS);
        if (run !== state.run) return;
        let data;
        try {
          data = await vth.usage.summary({ group_by: by, since });
        } catch (error) {
          if (!error || error.code !== "RATE_LIMITED") throw error;
          await wait(SUMMARY_GAP_MS);
          data = await vth.usage.summary({ group_by: by, since });
        }
        if (run !== state.run) return;
        if (state.rows[by] === null) take(by, data, false);
      }
    } catch (error) {
      if (run !== state.run) return;
      state.failed = refusal(error);
      render();
      status("disconnected", state.failed.title);
    }
  };

  select.addEventListener("change", () => {
    if (!GROUPS.includes(select.value)) return;
    state.by = select.value;
    $("note").textContent = "";
    quiet(vth.ui.setQuery(groupQuery(state.by)));
    render();
  });
  // A new UTC day moves the 30-day window: read again.
  setInterval(() => {
    if (dayOf(Date.now()) !== state.today && vth.usage) start();
  }, 60000);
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
    if (!vth.usage) {
      select.disabled = true;
      showEmpty("This vth has no usage figures", "This plugin needs host API 2 (vth.usage), which this host does not offer. Update vth to read the tokens and cost of your turns.");
      status("disconnected", "The host has no host API 2 (vth.usage).");
      return;
    }
    await start();
  })();
}

if (typeof window !== "undefined" && window.vth) startPage();
