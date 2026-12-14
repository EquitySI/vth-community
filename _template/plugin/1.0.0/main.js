"use strict";
// Demo chart: lists the datasets of the host and draws the last closes of the first symbol of the one
// picked. Read only, no network: the manifest's `connect` is empty, so the page's policy blocks every
// request, and the only calls are vth.hello, vth.market.* and vth.ui.*. The top half is pure and is
// tested with `node --test`; the bottom half runs only inside the host's frame.

const MAX_POINTS = 200;

/** The closes of `symbol` in a columnar `vth.market.history` answer, oldest first, at most `count`. */
function closesOf(history, symbol, count) {
  const out = [];
  const rows = Array.isArray(history?.close) ? history.close.length : 0;
  for (let row = 0; row < rows; row += 1) {
    const close = history.close[row];
    if (history.symbol[row] === symbol && Number.isFinite(close)) out.push(close);
  }
  return out.slice(-count);
}

/** The `points` of an SVG polyline drawing `values` in a `width` x `height` box. */
function pointsOf(values, width, height) {
  if (values.length === 0) return "";
  const low = Math.min(...values);
  const span = Math.max(...values) - low || 1;
  const step = values.length > 1 ? width / (values.length - 1) : 0;
  return values
    .map((value, n) => `${(n * step).toFixed(1)},${(height - ((value - low) / span) * height).toFixed(1)}`)
    .join(" ");
}

function startPage() {
  const select = document.getElementById("dataset");
  const state = document.getElementById("state");
  const chart = document.getElementById("chart");
  const say = (kind, text) => {
    state.textContent = text;
    vth.ui.setStatus({ state: kind, detail: text.slice(0, 200) }).catch(() => {});
  };

  const draw = async (dataset) => {
    const symbol = dataset.symbols[0];
    const history = await vth.market.history({ dataset: dataset.id, symbols: [symbol], limit: MAX_POINTS });
    const line = document.createElementNS(chart.namespaceURI, "polyline");
    line.setAttribute("points", pointsOf(closesOf(history, symbol, MAX_POINTS), 600, 200));
    chart.replaceChildren(line);
    say("running", `${symbol} on ${dataset.id}`);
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
    select.addEventListener("change", () => draw(datasets.find((d) => d.id === select.value)));
    await draw(datasets[0]);
  })().catch((error) => say("disconnected", `The host refused a read: ${error.message}`));
}

if (typeof module !== "undefined") module.exports = { closesOf, pointsOf };
if (typeof window !== "undefined" && window.vth) startPage();
