"use strict";
// Trading stats: one row per symbol of the dataset picked, over its last N bars: the last close, the
// change over the period, the period's low and high, where the last close sits in that range, and
// the average volume. Read only, no network: the manifest's `connect` is empty, so the page's policy
// blocks every request, and the only calls are vth.market.* and vth.ui.*. The top half is pure and
// is tested with `node --test`; the bottom half runs only inside the host's frame.

/** The stats of each symbol of a columnar `vth.market.history` answer, sorted by symbol. */
function statsOf(history) {
  const bySymbol = new Map();
  const rows = Array.isArray(history?.close) ? history.close.length : 0;
  for (let row = 0; row < rows; row += 1) {
    const close = history.close[row];
    if (!Number.isFinite(close)) continue;
    const symbol = history.symbol[row];
    if (!bySymbol.has(symbol)) bySymbol.set(symbol, { closes: [], lows: [], highs: [], volumes: [] });
    const item = bySymbol.get(symbol);
    item.closes.push(close);
    item.lows.push(Number.isFinite(history.low?.[row]) ? history.low[row] : close);
    item.highs.push(Number.isFinite(history.high?.[row]) ? history.high[row] : close);
    if (Number.isFinite(history.volume?.[row])) item.volumes.push(history.volume[row]);
  }
  return [...bySymbol.entries()]
    .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
    .map(([symbol, item]) => {
      const first = item.closes[0];
      const last = item.closes[item.closes.length - 1];
      const low = Math.min(...item.lows);
      const high = Math.max(...item.highs);
      return {
        symbol,
        last,
        change: first ? (last - first) / first : null,
        low,
        high,
        place: high > low ? (last - low) / (high - low) : null,
        volume: item.volumes.length ? item.volumes.reduce((s, v) => s + v, 0) / item.volumes.length : null,
        bars: item.closes.length,
      };
    });
}

/** A number for the table: grouped digits, at most `digits` decimals, or an en dash. */
function formatNumber(value, digits = 2) {
  if (!Number.isFinite(value)) return "–";
  return value.toLocaleString("en-US", { maximumFractionDigits: digits });
}

/** A signed percentage with its arrow, so colour is never the only signal. */
function formatChange(change) {
  if (!Number.isFinite(change)) return "–";
  const percent = (change * 100).toFixed(2);
  if (change > 0) return `▲ +${percent}%`;
  if (change < 0) return `▼ ${percent}%`;
  return `${percent}%`;
}

function startPage() {
  const select = document.getElementById("dataset");
  const bars = document.getElementById("bars");
  const state = document.getElementById("state");
  const body = document.querySelector("#board tbody");
  const say = (kind, text) => {
    state.textContent = text;
    vth.ui.setStatus({ state: kind, detail: text.slice(0, 200) }).catch(() => {});
  };
  const cell = (text, className) => {
    const td = document.createElement("td");
    td.textContent = text;
    if (className) td.className = className;
    return td;
  };

  const draw = async (dataset) => {
    const limit = Number(bars.value);
    const history = await vth.market.history({ dataset: dataset.id, symbols: dataset.symbols, limit });
    const stats = statsOf(history);
    body.replaceChildren(
      ...stats.map((item) => {
        const tr = document.createElement("tr");
        const th = document.createElement("th");
        th.scope = "row";
        th.textContent = item.symbol;
        const range = document.createElement("td");
        const track = document.createElement("div");
        track.className = "range";
        track.setAttribute("role", "img");
        track.setAttribute("aria-label", item.place === null ? "no range" : `${Math.round(item.place * 100)}% of the range`);
        if (item.place !== null) {
          const mark = document.createElement("span");
          mark.style.left = `calc(${(item.place * 100).toFixed(1)}% - 2px)`;
          track.append(mark);
        }
        range.append(track);
        const tone = item.change > 0 ? "num up" : item.change < 0 ? "num down" : "num";
        tr.append(
          th,
          cell(formatNumber(item.last), "num"),
          cell(formatChange(item.change), tone),
          cell(formatNumber(item.low), "num"),
          cell(formatNumber(item.high), "num"),
          range,
          cell(formatNumber(item.volume, 0), "num"),
        );
        return tr;
      }),
    );
    say("running", `${stats.length} symbols of ${dataset.id}, last ${limit} bars`);
  };

  (async () => {
    const datasets = await vth.market.datasets();
    if (datasets.length === 0) {
      select.disabled = true;
      say("disconnected", "No dataset yet: download one with vth data download.");
      return;
    }
    for (const dataset of datasets) {
      const option = document.createElement("option");
      option.value = dataset.id;
      option.textContent = `${dataset.id} · ${dataset.interval}`;
      select.append(option);
    }
    const current = () => datasets.find((d) => d.id === select.value) ?? datasets[0];
    const redraw = () => draw(current()).catch((error) => say("disconnected", `The host refused a read: ${error.message}`));
    select.addEventListener("change", redraw);
    bars.addEventListener("change", redraw);
    await draw(datasets[0]);
  })().catch((error) => say("disconnected", `The host refused a read: ${error.message}`));
}

if (typeof module !== "undefined") module.exports = { statsOf, formatNumber, formatChange };
if (typeof window !== "undefined" && window.vth) startPage();
