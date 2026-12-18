// App against a fake host: the `vth` it is given answers from fixtures, as the host's shim would.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App, closesOf, pointsOf } from "../src/App";
import type { Vth, VthDataset, VthHistory } from "../src/vth";

declare global {
  var IS_REACT_ACT_ENVIRONMENT: boolean;
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const DATASETS: VthDataset[] = [
  { id: "fixture-1d", source: "fixture", market: "spot", interval: "1d", symbols: ["AAA", "BBB"] },
];
const HISTORY: VthHistory = {
  datetime: ["2026-01-02T00:00:00Z", "2026-01-03T00:00:00Z"],
  symbol: ["AAA", "AAA"],
  open: [99.5, 100.5],
  high: [101, 102],
  low: [99, 100],
  close: [100, 101],
  volume: [1000, 1001],
};

function fakeVth(datasets: VthDataset[] = DATASETS) {
  return {
    hello: vi.fn(async () => ({ host_api: 1, theme: "dark" as const, owner: "kimnt93", name: "demo-vite", version: "1.0.0" })),
    market: {
      datasets: vi.fn(async () => datasets),
      history: vi.fn(async () => HISTORY),
      subscribe: vi.fn(async () => "sub-1"),
      unsubscribe: vi.fn(async () => null),
    },
    ui: {
      setTitle: vi.fn(async () => null),
      setStatus: vi.fn(async () => null),
      setQuery: vi.fn(async () => null),
      onTheme: vi.fn(),
      onRetry: vi.fn(),
    },
  } satisfies Vth;
}

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

async function draw(vth: Vth) {
  await act(async () => {
    root.render(<App vth={vth} />);
  });
}

describe("App", () => {
  it("shows the hello data and the closes of the first symbol, then says it runs", async () => {
    const vth = fakeVth();
    await draw(vth);

    expect(host.querySelector("[data-testid=hello]")?.textContent).toBe("demo-vite 1.0.0 · host API 1 · dark theme");
    expect(host.querySelector("option")?.textContent).toBe("fixture-1d · 1d");
    expect(vth.market.history).toHaveBeenCalledWith({ dataset: "fixture-1d", symbols: ["AAA"], limit: 200 });
    expect(host.querySelector("polyline")?.getAttribute("points")).toBe("0.0,200.0 600.0,0.0");
    expect(vth.ui.setStatus).toHaveBeenLastCalledWith({ state: "running", detail: "AAA on fixture-1d" });
  });

  it("says disconnected when there is no dataset", async () => {
    const vth = fakeVth([]);
    await draw(vth);

    expect(host.querySelector("[role=status]")?.textContent).toBe("No dataset yet: download one with vth data download.");
    expect(vth.ui.setStatus).toHaveBeenLastCalledWith({ state: "disconnected", detail: "No dataset yet: download one with vth data download." });
    expect(vth.market.history).not.toHaveBeenCalled();
  });

  it("says disconnected when the host refuses a read", async () => {
    const vth = fakeVth();
    vth.market.datasets.mockRejectedValueOnce(new Error("the manifest does not ask for market.read"));
    await draw(vth);

    expect(vth.ui.setStatus).toHaveBeenLastCalledWith({
      state: "disconnected",
      detail: "The host refused a read: the manifest does not ask for market.read",
    });
  });
});

describe("closesOf and pointsOf", () => {
  it("keeps the closes of one symbol, oldest first", () => {
    const history = { ...HISTORY, symbol: ["A", "B", "A", "A"], close: [1, 9, 2, Number.NaN] };
    expect(closesOf(history, "A", 10)).toEqual([1, 2]);
    expect(closesOf(history, "A", 1)).toEqual([2]);
  });

  it("spans the box", () => {
    expect(pointsOf([1, 2], 10, 10)).toBe("0.0,10.0 10.0,0.0");
    expect(pointsOf([], 10, 10)).toBe("");
  });
});
