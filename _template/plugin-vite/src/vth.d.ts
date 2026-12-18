// The types of `window.vth`, host API 1, as the host's shim gives it to a plugin page that runs in its frame
// (Spec 41 section 8.4; the core's `vector_trading/services/js_plugins.py` SHIM_SOURCE and the web host's
// `web/src/plugins/host.ts`). Every call is a message to the host and returns a promise; a refused call rejects with a
// `VthError`. `vth.market.*` needs the permission `market.read` in vth-plugin.json. Host API 2 and 3 (`vth.system`,
// `vth.usage`, `vth.broker`) are served to the official owner's iframe plugins only, so they are not typed here.

export type VthErrorCode = "PERMISSION" | "NOT_FOUND" | "INVALID" | "RATE_LIMITED" | "TOO_LARGE" | "INTERNAL" | "UNAVAILABLE";

/** The error a refused call rejects with. */
export interface VthError extends Error {
  code: VthErrorCode;
}

export type VthTheme = "light" | "dark";

/** `vth.hello()`: who the host runs and how. */
export interface VthHello {
  /** The host API the host serves this plugin: 1 for a community iframe plugin. */
  host_api: number;
  theme: VthTheme;
  owner: string;
  name: string;
  version: string;
}

/** One dataset on this machine, as `vth data list` shows it. */
export interface VthDataset {
  id: string;
  source: string;
  market: string;
  interval: string;
  symbols: string[];
}

export interface VthHistoryQuery {
  /** An id `vth.market.datasets()` listed. */
  dataset: string;
  /** Symbols of that dataset; all of them when left out (at most 200). */
  symbols?: string[];
  /** ISO-8601 UTC times, such as 2026-01-02T00:00:00Z. */
  start?: string;
  end?: string;
  /** The most recent rows, 1 to 5000 (default 1000). */
  limit?: number;
}

/** Bars as columns, sorted by symbol then time: row `n` of every array is one bar. */
export interface VthHistory {
  datetime: string[];
  symbol: string[];
  open: number[];
  high: number[];
  low: number[];
  close: number[];
  volume: number[];
}

export interface VthSubscribeQuery {
  dataset: string;
  symbols: string[];
}

/** One new bar of a subscription. */
export interface VthBar {
  symbol: string;
  interval: string;
  /** The bar's time, ISO-8601 UTC. */
  end: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface VthStatus {
  state: "running" | "disconnected";
  /** At most 200 characters. */
  detail?: string;
}

export interface Vth {
  hello(): Promise<VthHello>;
  market: {
    datasets(): Promise<VthDataset[]>;
    history(query: VthHistoryQuery): Promise<VthHistory>;
    /** Resolves to the subscription id; `onBar` is called with every new bar. */
    subscribe(query: VthSubscribeQuery, onBar: (bar: VthBar) => void): Promise<string>;
    unsubscribe(subscription: string): Promise<null>;
  };
  ui: {
    /** The tab's title, at most 80 characters. */
    setTitle(text: string): Promise<null>;
    /** What the tab shows of the plugin; call it once the page has rendered. */
    setStatus(status: VthStatus): Promise<null>;
    /** Replaces the query of the host's address (at most 20 keys, values of 200 characters). */
    setQuery(params: Record<string, string>): Promise<null>;
    onTheme(callback: (theme: VthTheme) => void): void;
    /** The person pressed Retry on the tab. */
    onRetry(callback: () => void): void;
  };
}

declare global {
  interface Window {
    vth: Vth;
    /** The query of the host's address when the page opened, such as "?symbol=AAA". */
    vthQuery?: string;
  }
}
