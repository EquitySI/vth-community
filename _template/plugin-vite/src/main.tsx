// The page's one script: it draws App into #root with the host's `window.vth` (the shim the host loads first). Under
// `npm run dev` there is no host, so a fixture host answers instead; the build drops it (`import.meta.env.DEV` is false).
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import type { Vth, VthHistory } from "./vth";
import "./style.css";

function fixtureHost(): Vth {
  const symbols = ["AAA", "BBB"];
  const history = (wanted: string[] = symbols, limit = 30): VthHistory => {
    const out: VthHistory = { datetime: [], symbol: [], open: [], high: [], low: [], close: [], volume: [] };
    for (const symbol of wanted) {
      for (let day = 0; day < Math.min(limit, 30); day += 1) {
        const close = 100 + day + (day % 3);
        out.datetime.push(new Date(Date.UTC(2026, 0, 2 + day)).toISOString().replace(".000Z", "Z"));
        out.symbol.push(symbol);
        out.open.push(close - 0.5);
        out.high.push(close + 1);
        out.low.push(close - 1);
        out.close.push(close);
        out.volume.push(1000 + day);
      }
    }
    return out;
  };
  const done = async () => null;
  return {
    hello: async () => ({ host_api: 1, theme: "light", owner: "kimnt93", name: "demo-vite", version: "1.0.0" }),
    market: {
      datasets: async () => [{ id: "fixture-1d", source: "fixture", market: "spot", interval: "1d", symbols }],
      history: async (query) => history(query.symbols, query.limit),
      subscribe: async () => "fixture-subscription",
      unsubscribe: done,
    },
    ui: { setTitle: done, setStatus: done, setQuery: done, onTheme: () => {}, onRetry: () => {} },
  };
}

if (import.meta.env.DEV && window.vth === undefined) window.vth = fixtureHost();

const root = document.getElementById("root");
if (root !== null) {
  createRoot(root).render(
    <StrictMode>
      <App vth={window.vth} />
    </StrictMode>,
  );
}
