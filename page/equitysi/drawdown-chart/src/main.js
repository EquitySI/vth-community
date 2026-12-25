"use strict";
// Drawdown chart: the closes of one symbol and, under them, how far each close sits below the highest
// close before it (the drawdown from the running peak), with the deepest drawdown and the bars since
// the last peak. Read only, no network: the manifest's `connect` is empty, so the page's policy
// blocks every request, and the only calls are vth.market.* and vth.ui.*. The top half is pure and is
// tested with `node --test`; the bottom half runs only inside the host's frame.

const MAX_POINTS = 500;

/** The closes of `symbol` in a columnar `vth.market.history` answer, oldest first. */
function closesOf(history, symbol) {
  const out = [];
  const rows = Array.isArray(history?.close) ? history.close.length : 0;
  for (let row = 0; row < rows; row += 1) {
    const close = history.close[row];
    if (history.symbol[row] === symbol && Number.isFinite(close) && close > 0) out.push(close);
  }
  return out;
}

/** The drawdown of each close from the highest close up to it (0 or negative), the deepest one,
 * and the number of bars since the last peak. */
function drawdownOf(closes) {
  const series = [];
  let peak = -Infinity;
  let peakAt = 0;
  let deepest = 0;
  closes.forEach((close, n) => {
    if (close >= peak) {
      peak = close;
      peakAt = n;
    }
    const depth = close / peak - 1;
    series.push(depth);
    if (depth < deepest) deepest = depth;
  });
  return {
    series,
    now: series.length ? series[series.length - 1] : null,
    deepest: series.length ? deepest : null,
    sincePeak: series.length ? closes.length - 1 - peakAt : null,
  };
}

/** The `points` of an SVG polyline drawing `values` in a `width` x `height` box, between `low`
 * and `high` (the values' own range when not given). */
function pointsOf(values, width, height, low = Math.min(...values), high = Math.max(...values)) {
  if (values.length === 0) return "";
  const span = high - low || 1;
  const step = values.length > 1 ? width / (values.length - 1) : 0;
  return values
    .map((value, n) => `${(n * step).toFixed(1)},${(height - ((value - low) / span) * height).toFixed(1)}`)
    .join(" ");
}

/** A percentage with one decimal, or an en dash. */
function percent(value) {
  return Number.isFinite(value) ? `${(value * 100).toFixed(1)}%` : "–";
}

function startPage() {
  const datasetSelect = document.getElementById("dataset");
  const symbolSelect = document.getElementById("symbol");
  const state = document.getElementById("state");
  const price = document.getElementById("price");
  const area = document.getElementById("drawdown");
  const say = (kind, text) => {
    state.textContent = text;
    vth.ui.setStatus({ state: kind, detail: text.slice(0, 200) }).catch(() => {});
  };
  const show = (id, text) => {
    document.getElementById(id).textContent = text;
  };

  const draw = async (dataset, symbol) => {
    const history = await vth.market.history({ dataset: dataset.id, symbols: [symbol], limit: MAX_POINTS });
    const closes = closesOf(history, symbol);
    const result = drawdownOf(closes);
    const line = document.createElementNS(price.namespaceURI, "polyline");
    line.setAttribute("points", pointsOf(closes, 600, 160));
    price.replaceChildren(line);
    const floor = Math.min(result.deepest ?? 0, -0.01);
    const curve = pointsOf(result.series, 600, 100, floor, 0);
    const shape = document.createElementNS(area.namespaceURI, "polygon");
    shape.setAttribute("points", curve ? `0,0 ${curve} 600,0` : "");
    area.replaceChildren(shape);
    show("last", closes.length ? closes[closes.length - 1].toLocaleString("en-US") : "–");
    show("now", percent(result.now));
    show("deepest", percent(result.deepest));
    show("since", result.sincePeak === null ? "–" : String(result.sincePeak));
    say("running", `${symbol} on ${dataset.id}: ${closes.length} bars`);
  };

  const fillSymbols = (dataset) => {
    symbolSelect.replaceChildren(
      ...dataset.symbols.map((symbol) => {
        const option = document.createElement("option");
        option.value = symbol;
        option.textContent = symbol;
        return option;
      }),
    );
  };

  (async () => {
    const datasets = (await vth.market.datasets()).filter((d) => Array.isArray(d.symbols) && d.symbols.length > 0);
    if (datasets.length === 0) {
      datasetSelect.disabled = true;
      symbolSelect.disabled = true;
      say("disconnected", "No dataset yet: download one with vth data download.");
      return;
    }
    for (const dataset of datasets) {
      const option = document.createElement("option");
      option.value = dataset.id;
      option.textContent = `${dataset.id} · ${dataset.interval}`;
      datasetSelect.append(option);
    }
    const current = () => datasets.find((d) => d.id === datasetSelect.value) ?? datasets[0];
    const redraw = () =>
      draw(current(), symbolSelect.value).catch((error) => say("disconnected", `The host refused a read: ${error.message}`));
    datasetSelect.addEventListener("change", () => {
      fillSymbols(current());
      redraw();
    });
    symbolSelect.addEventListener("change", redraw);
    fillSymbols(datasets[0]);
    await draw(datasets[0], datasets[0].symbols[0]);
  })().catch((error) => say("disconnected", `The host refused a read: ${error.message}`));
}

if (typeof module !== "undefined") module.exports = { closesOf, drawdownOf, pointsOf, percent };
if (typeof window !== "undefined" && window.vth) startPage();
