// The mock host of the community checker (Spec 41 section 17, step 4 for a JS plugin): it opens one
// version folder of a plugin in jsdom, offline, with the host's own shim (window.vth over
// postMessage), answers host API 1 from fixtures, and reports what a real host would refuse.
//
//   node scripts/js-host/host.mjs --dir <plugins/<owner>/<name>/<version>> --shim <shim.js> [--ms 2000]
//
// It asserts: the page renders without an uncaught error within the time; it calls
// vth.ui.setStatus with a valid state; it calls only the host methods its permissions open; and it
// uses no fetch, WebSocket, XMLHttpRequest, EventSource, sendBeacon or window.open unless the
// manifest's `connect` names the origin. Nothing reaches a network: the loader serves only the
// folder's own files and the shim, and every network API is replaced by a stub that records the
// call and never connects. Output: one JSON object per finding on stdout, {path, line, message}.
// Exit 0 when there is none, 1 when there is one, 2 on a usage error.

import fs from "node:fs";
import path from "node:path";
import jsdom from "jsdom";

const { JSDOM, VirtualConsole, requestInterceptor } = jsdom;

const PROTOCOL = "vth.plugin.v1";
// A name that never resolves: the loader answers it from the folder, nothing is fetched.
const ORIGIN = "https://plugin.vth.invalid";
const SHIM_PATH = "/__vth__/shim.js";
const MARKET = new Set(["market.datasets", "market.history", "market.subscribe"]);
const STATES = new Set(["running", "disconnected"]);
const FIXTURE_SYMBOLS = ["AAA", "BBB"];

function args(argv) {
  const out = { ms: 2000 };
  for (let n = 0; n < argv.length; n += 2) {
    const [key, value] = [argv[n], argv[n + 1]];
    if (key === "--dir") out.dir = value;
    else if (key === "--shim") out.shim = value;
    else if (key === "--ms") out.ms = Number(value);
    else return null;
  }
  return out.dir && out.shim && out.ms > 0 ? out : null;
}

/** Bars of the fixture dataset, columnar like vth.market.history: one a day, closes rising. */
function history(symbols, limit) {
  const out = { datetime: [], symbol: [], open: [], high: [], low: [], close: [], volume: [] };
  const wanted = symbols && symbols.length > 0 ? symbols : FIXTURE_SYMBOLS;
  for (const symbol of wanted.filter((s) => FIXTURE_SYMBOLS.includes(s))) {
    for (let day = 0; day < Math.min(limit ?? 30, 30); day += 1) {
      const close = 100 + day;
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
}

/** What a browser has and jsdom does not, as inert stand-ins: a 2D canvas context that draws
 *  nothing, ResizeObserver and IntersectionObserver that never fire, and matchMedia that matches
 *  nothing. A plugin that uses them renders here as it would in the host's frame. */
function browser(win) {
  const inert = () => new Proxy(function () {}, {
    get: (_target, key) => (key === "canvas" ? null : key === Symbol.toPrimitive ? () => 0 : inert()),
    set: () => true,
    apply: () => inert(),
  });
  const context = () => new Proxy({}, {
    get: (_target, key) => (key === "measureText" ? () => ({ width: 0 }) : key in {} ? undefined : () => inert()),
    set: () => true,
  });
  Object.defineProperty(win.HTMLCanvasElement.prototype, "getContext", { value: () => context() });
  Object.defineProperty(win.HTMLCanvasElement.prototype, "toDataURL", { value: () => "data:," });
  class Observer {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  win.ResizeObserver ??= Observer;
  win.IntersectionObserver ??= Observer;
  win.matchMedia ??= (query) => ({ matches: false, media: String(query), addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} });
}

function main() {
  const options = args(process.argv.slice(2));
  if (options === null) {
    process.stderr.write("usage: host.mjs --dir <version folder> --shim <shim.js> [--ms 2000]\n");
    return 2;
  }
  const dir = path.resolve(options.dir);
  const version = path.basename(dir);
  const manifest = JSON.parse(fs.readFileSync(path.join(dir, "vth-plugin.json"), "utf8"));
  const permissions = new Set(manifest.permissions ?? []);
  const connect = new Set(manifest.connect ?? []);
  const shim = fs.readFileSync(options.shim);
  const findings = [];
  const seen = new Set();
  const find = (file, message) => {
    const key = `${file}\u0000${message}`;
    if (!seen.has(key)) {
      seen.add(key);
      findings.push({ path: `${version}/${file}`, line: 0, message });
    }
  };
  const status = [];

  const inside = (pathname) => {
    const file = path.resolve(dir, `.${decodeURIComponent(pathname)}`);
    return file.startsWith(dir + path.sep) && fs.existsSync(file) && fs.statSync(file).isFile() ? file : null;
  };

  // Every request is answered here, never by the network: the folder's own files and the shim, and a
  // 404 for anything else (a real host's policy blocks it).
  const types = { ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".html": "text/html", ".json": "application/json" };
  const loader = requestInterceptor((request) => {
    const parsed = new URL(request.url);
    if (parsed.origin === ORIGIN && parsed.pathname === SHIM_PATH) {
      return new Response(shim, { headers: { "Content-Type": "text/javascript" } });
    }
    const file = parsed.origin === ORIGIN ? inside(parsed.pathname) : null;
    if (file !== null) {
      const type = types[path.extname(file)] ?? "application/octet-stream";
      return new Response(fs.readFileSync(file), { headers: { "Content-Type": type } });
    }
    find(manifest.entry, `loads ${request.url.slice(0, 120)}, which is not a file of the plugin; the host's policy blocks it.`);
    return new Response("", { status: 404 });
  });

  const virtualConsole = new VirtualConsole();
  // An uncaught error reaches the host the way it reaches a real one: the shim reports it (below).
  // jsdom's own reports are about jsdom (a method it does not implement, CSS it cannot parse, a
  // load the interceptor refused, already a finding), so they are not findings.
  virtualConsole.on("jsdomError", () => {});
  process.on("unhandledRejection", (reason) => {
    find(manifest.entry, `leaves a promise rejection unhandled: ${String(reason?.message ?? reason).slice(0, 300)}`);
  });

  const entry = fs.readFileSync(path.join(dir, manifest.entry), "utf8");
  const tag = `<script src="${ORIGIN}${SHIM_PATH}"></script>`;
  const head = /<head[^>]*>/i.exec(entry);
  const html = head ? entry.slice(0, head.index + head[0].length) + tag + entry.slice(head.index + head[0].length) : tag + entry;

  let window = null;
  const reply = (message) => {
    setTimeout(() => {
      if (window === null) return;
      const event = new window.MessageEvent("message", { data: { protocol: PROTOCOL, ...message }, source: window });
      window.dispatchEvent(event);
    }, 0);
  };
  const refuse = (id, code, message) => reply({ id, error: { code, message } });

  const answer = (request) => {
    const { id, method, params } = request;
    if (MARKET.has(method) && !permissions.has("market.read")) {
      find(manifest.entry, `calls ${method} without the permission market.read.`);
      return refuse(id, "PERMISSION", "the manifest does not ask for market.read");
    }
    switch (method) {
      case "hello":
        return reply({ id, result: { host_api: 1, theme: "light", name: manifest.name, version: manifest.version } });
      case "market.datasets":
        return reply({ id, result: [{ id: "fixture-1d", source: "fixture", market: "spot", interval: "1d", symbols: FIXTURE_SYMBOLS }] });
      case "market.history":
        if (params?.dataset !== "fixture-1d") return refuse(id, "NOT_FOUND", "no such dataset");
        return reply({ id, result: history(params.symbols, params.limit) });
      case "market.subscribe":
        return reply({ id, result: "fixture-subscription" });
      case "market.unsubscribe":
      case "ui.setTitle":
      case "ui.setQuery":
        return reply({ id, result: null });
      case "ui.setStatus":
        if (!params || !STATES.has(params.state) || (params.detail !== undefined && typeof params.detail !== "string")) {
          find(manifest.entry, `calls vth.ui.setStatus with ${JSON.stringify(params).slice(0, 80)}; state is "running" or "disconnected".`);
          return refuse(id, "INVALID", 'ui.setStatus: state is "running" or "disconnected"');
        }
        status.push(params.state);
        return reply({ id, result: null });
      default:
        find(manifest.entry, `calls ${String(method).slice(0, 40)}, which host API 1 does not have.`);
        return refuse(id, "INVALID", "unknown method");
    }
  };

  const receive = (data) => {
    if (!data || data.protocol !== PROTOCOL) return;
    if (data.event === "error") find(manifest.entry, `reports an error: ${String(data.data).slice(0, 300)}`);
    else if (data.event === "violation") find(manifest.entry, `is stopped by the host's policy: ${String(data.data).slice(0, 200)}`);
    else if (typeof data.id === "number") answer(data);
  };

  const network = (what, url) => {
    let origin = "";
    try {
      origin = new URL(String(url), `${ORIGIN}/`).origin;
    } catch {
      origin = String(url);
    }
    if (!connect.has(origin)) {
      find(manifest.entry, `uses ${what} to ${String(url).slice(0, 120)}, an origin its manifest's connect does not name.`);
    }
  };

  const stubs = (win) => {
    win.postMessage = (data) => receive(JSON.parse(JSON.stringify(data)));
    win.fetch = (url) => {
      network("fetch", url);
      return win.Promise.reject(new win.TypeError("offline: the checker has no network"));
    };
    class Closed {
      constructor(url) {
        network(this.constructor.label, url);
        this.readyState = 3;
      }
      send() {}
      close() {}
      open() {}
      abort() {}
      setRequestHeader() {}
      addEventListener() {}
      removeEventListener() {}
    }
    win.WebSocket = class extends Closed {
      static label = "WebSocket";
    };
    win.EventSource = class extends Closed {
      static label = "EventSource";
    };
    win.XMLHttpRequest = class {
      open(_method, url) {
        network("XMLHttpRequest", url);
      }
      send() {}
      abort() {}
      setRequestHeader() {}
      addEventListener() {}
      removeEventListener() {}
    };
    Object.defineProperty(win.navigator, "sendBeacon", {
      value: (url) => {
        network("sendBeacon", url);
        return false;
      },
    });
    win.open = (url) => {
      network("window.open", url);
      return null;
    };
    browser(win);
  };

  // import() is not a request jsdom makes (its vm refuses it), so it is read from the source: a
  // module of the folder ("./x.js") is the host's script-src 'self'; any other is a finding.
  for (const file of fs.readdirSync(dir, { recursive: true })) {
    if (!/\.(m?js|html?)$/.test(file)) continue;
    const text = fs.readFileSync(path.join(dir, file), "utf8");
    for (const match of text.matchAll(/(?<![\w$.])import\s*\(\s*(?:(["'`])([^"'`]*)\1\s*\))?/g)) {
      const target = match[2];
      if (target === undefined) {
        find(file.split(path.sep).join("/"), "uses import() of a computed URL; import only the folder's own modules, by literal path.");
      } else if (!/^\.{1,2}\//.test(target) || new URL(target, `${ORIGIN}/${file}`).origin !== ORIGIN) {
        network("import()", target);
      }
    }
  }

  const dom = new JSDOM(html, {
    url: `${ORIGIN}/${manifest.entry}`,
    runScripts: "dangerously",
    resources: { interceptors: [loader] },
    pretendToBeVisual: true,
    virtualConsole,
    beforeParse: stubs,
  });
  window = dom.window;

  return new Promise((resolve) => {
    setTimeout(() => {
      if (status.length === 0) {
        find(manifest.entry, `never called vth.ui.setStatus within ${options.ms} ms of loading; call it once it has rendered.`);
      }
      window.close();
      window = null;
      for (const item of findings) process.stdout.write(`${JSON.stringify(item)}\n`);
      resolve(findings.length === 0 ? 0 : 1);
    }, options.ms);
  });
}

const code = await main();
process.exit(code);
