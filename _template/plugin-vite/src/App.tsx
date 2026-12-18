// Demo vite: says who the host runs (vth.hello), lists the datasets on this machine and draws the last closes of the
// first symbol of the one picked. Read only, no network: the manifest's `connect` is empty, so the frame's policy blocks
// every request, and the only calls are vth.hello, vth.market.* and vth.ui.*. `vth` is a prop, so the tests give it a
// fake host; it is read as `props.vth`, a property name the minifier keeps, so the build still says `vth.ui.setStatus`
// where the core checker (CON-PLUGIN) looks for it.
import { useEffect, useState } from "react";
import type { Vth, VthDataset, VthHello, VthHistory } from "./vth";

const MAX_POINTS = 200;
const WIDTH = 600;
const HEIGHT = 200;

/** The closes of `symbol` in a columnar `vth.market.history` answer, oldest first, at most `count`. */
export function closesOf(history: VthHistory, symbol: string, count: number): number[] {
  const out: number[] = [];
  history.close.forEach((close, row) => {
    if (history.symbol[row] === symbol && Number.isFinite(close)) out.push(close);
  });
  return out.slice(-count);
}

/** The `points` of an SVG polyline drawing `values` in a `width` x `height` box. */
export function pointsOf(values: number[], width: number, height: number): string {
  if (values.length === 0) return "";
  const low = Math.min(...values);
  const span = Math.max(...values) - low || 1;
  const step = values.length > 1 ? width / (values.length - 1) : 0;
  return values.map((value, n) => `${(n * step).toFixed(1)},${(height - ((value - low) / span) * height).toFixed(1)}`).join(" ");
}

type View =
  | { kind: "loading" }
  | { kind: "empty" }
  | { kind: "error"; message: string }
  | { kind: "ready"; datasets: VthDataset[] };

export function App(props: { vth: Vth }) {
  const [hello, setHello] = useState<VthHello | null>(null);
  const [view, setView] = useState<View>({ kind: "loading" });
  const [picked, setPicked] = useState<string>("");
  const [closes, setCloses] = useState<number[]>([]);
  const [status, setStatus] = useState("Loading.");

  const say = (state: "running" | "disconnected", text: string) => {
    setStatus(text);
    props.vth.ui.setStatus({ state, detail: text.slice(0, 200) }).catch(() => {});
  };

  useEffect(() => {
    let live = true;
    (async () => {
      const [who, datasets] = await Promise.all([props.vth.hello(), props.vth.market.datasets()]);
      if (!live) return;
      setHello(who);
      if (datasets.length === 0) {
        setView({ kind: "empty" });
        say("disconnected", "No dataset yet: download one with vth data download.");
        return;
      }
      setView({ kind: "ready", datasets });
      setPicked(datasets[0]!.id);
    })().catch((error: unknown) => {
      if (!live) return;
      const message = error instanceof Error ? error.message : String(error);
      setView({ kind: "error", message });
      say("disconnected", `The host refused a read: ${message}`);
    });
    return () => {
      live = false;
    };
    // `vth` is the host's one object: it does not change while the page is open.
  }, []);

  useEffect(() => {
    if (view.kind !== "ready" || picked === "") return;
    const dataset = view.datasets.find((d) => d.id === picked);
    const symbol = dataset?.symbols[0];
    if (dataset === undefined || symbol === undefined) return;
    let live = true;
    props.vth.market
      .history({ dataset: dataset.id, symbols: [symbol], limit: MAX_POINTS })
      .then((history) => {
        if (!live) return;
        setCloses(closesOf(history, symbol, MAX_POINTS));
        say("running", `${symbol} on ${dataset.id}`);
      })
      .catch((error: unknown) => {
        if (live) say("disconnected", `The host refused a read: ${error instanceof Error ? error.message : String(error)}`);
      });
    return () => {
      live = false;
    };
  }, [view, picked]);

  return (
    <>
      <header className="tools">
        <span className="who" data-testid="hello">
          {hello === null ? "Connecting to vth." : `${hello.name} ${hello.version} · host API ${hello.host_api} · ${hello.theme} theme`}
        </span>
        <label>
          Dataset{" "}
          <select value={picked} disabled={view.kind !== "ready"} onChange={(event) => setPicked(event.target.value)}>
            {view.kind === "ready" &&
              view.datasets.map((dataset) => (
                <option key={dataset.id} value={dataset.id}>
                  {`${dataset.id} · ${dataset.interval}`}
                </option>
              ))}
          </select>
        </label>
        <span className="status" role="status">
          {status}
        </span>
      </header>
      <main className="plot">
        <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label="Closes of the dataset">
          <polyline points={pointsOf(closes, WIDTH, HEIGHT)} />
        </svg>
      </main>
    </>
  );
}
