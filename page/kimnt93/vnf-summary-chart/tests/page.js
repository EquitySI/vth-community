"use strict";
// Opens the page in node: its own three scripts over a small document with the few parts of the DOM the page uses, a clock and
// timers the test moves, and the `vth` of host.js. The real document is that of the checker's mock host (`make check`) and of a
// browser with the installed page (the pull request says how that was done).

const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const SOURCE = path.join(__dirname, "..", "src");

class Element {
  constructor(tag, document) {
    this.tag = tag;
    this.ownerDocument = document;
    this.namespaceURI = "svg-namespace";
    this.parent = null;
    this.children = [];
    this.attributes = new Map();
    this.listeners = new Map();
    this.hidden = false;
    this.disabled = false;
  }
  setAttribute(name, value) {
    this.attributes.set(name, String(value));
  }
  getAttribute(name) {
    return this.attributes.has(name) ? this.attributes.get(name) : null;
  }
  append(...nodes) {
    for (const node of nodes) {
      const child = node instanceof Element ? node : Object.assign(new Element("#text", this.ownerDocument), { text: String(node) });
      if (child.parent) child.parent.children = child.parent.children.filter((other) => other !== child);
      child.parent = this;
      this.children.push(child);
    }
  }
  replaceChildren(...nodes) {
    for (const child of this.children) child.parent = null;
    this.children = [];
    this.append(...nodes);
  }
  get textContent() {
    return this.text === undefined ? this.children.map((child) => child.textContent).join("") : this.text;
  }
  set textContent(value) {
    this.replaceChildren(value);
  }
  contains(node) {
    return node === this || this.children.some((child) => child.contains(node));
  }
  addEventListener(name, listener) {
    this.listeners.set(name, [...(this.listeners.get(name) || []), listener]);
  }
  /** Runs the listeners, as a browser does: a disabled button takes no click. */
  send(name, event = {}) {
    if (this.disabled) return { stopped: false };
    const sent = { stopped: false, currentTarget: this, target: this, relatedTarget: null, preventDefault: () => (sent.stopped = true), stopPropagation: () => {}, ...event };
    for (const listener of this.listeners.get(name) || []) listener(sent);
    return sent;
  }
  focus() {
    this.ownerDocument.activeElement = this;
  }
  matches(selector) {
    if (selector !== ":focus-visible") throw new Error(`the small document does not know ${selector}`);
    return this.ownerDocument.activeElement === this;
  }
  getBoundingClientRect() {
    return { left: 0, top: 0, width: 1000, height: 100 };
  }
  selectAllChildren() {}
  removeAllRanges() {}

  // ---- for the tests ----
  /** The elements under this one, itself included, that have all these attributes. */
  all(attributes) {
    const own = Object.entries(attributes).every(([name, value]) => (name === "tag" ? this.tag === value : name === "class" ? (this.getAttribute("class") || "").split(" ").includes(value) : this.getAttribute(name) === String(value)));
    return [...(own ? [this] : []), ...this.children.flatMap((child) => child.all(attributes))];
  }
  one(attributes) {
    const found = this.all(attributes);
    if (found.length !== 1) throw new Error(`${found.length} elements for ${JSON.stringify(attributes)}`);
    return found[0];
  }
  /** The text a person sees: no hidden element, none that is only read out, and one space between two elements. */
  get seen() {
    if (this.hidden || this.getAttribute("class") === "spoken") return "";
    if (this.text !== undefined) return this.text;
    return this.children.map((child) => child.seen).filter(Boolean).join(" ");
  }
}

/** The page over `host` of host.js, with `query` as its address. */
async function openPage(host, { query = "", copies = true } = {}) {
  const document = {
    activeElement: null,
    listeners: new Map(),
    createElement: (tag) => new Element(tag, document),
    createElementNS: (_namespace, tag) => new Element(tag, document),
    getElementById: (id) => (id === "page" ? root : id === "svg" ? drawing : null),
    addEventListener: (name, listener) => document.listeners.set(name, listener),
    execCommand: () => copies,
  };
  const root = new Element("main", document);
  const drawing = new Element("svg", document);
  document.documentElement = new Element("html", document);
  let elapsed = 0;
  let timers = [];
  let ticks = [];
  const later = (run, ms) => {
    const timer = { run, at: elapsed + ms };
    timers.push(timer);
    return timer;
  };
  class Clock extends Date {
    static now() {
      return host.now;
    }
  }
  const window = {
    Date: Clock,
    URLSearchParams,
    clearTimeout: (timer) => (timers = timers.filter((other) => other !== timer)),
    document,
    getSelection: () => new Element("selection", document),
    location: { search: "" },
    matchMedia: () => ({ matches: false }),
    setInterval: (run, ms) => ticks.push({ run, ms }),
    setTimeout: later,
    vth: host.vth,
    vthQuery: query,
  };
  window.window = window;
  const context = vm.createContext(window);
  for (const [, name] of fs.readFileSync(path.join(SOURCE, "index.html"), "utf8").matchAll(/<script src="([^"]+)">/g)) {
    vm.runInContext(fs.readFileSync(path.join(SOURCE, name), "utf8"), context, { filename: name });
  }

  const page = {
    root,
    document,
    ticks,
    /** Lets every answer of the host arrive and runs the timers of the next `ms` milliseconds. */
    async settle(ms = 20) {
      const until = elapsed + ms;
      for (;;) {
        for (let turn = 0; turn < 20; turn += 1) await Promise.resolve();
        await new Promise((resolve) => setImmediate(resolve));
        const due = timers.filter((timer) => timer.at <= until).sort((a, b) => a.at - b.at)[0];
        if (!due) break;
        timers = timers.filter((timer) => timer !== due);
        elapsed = Math.max(elapsed, due.at);
        due.run();
      }
      elapsed = until;
    },
    /** Moves the clock, lets the host check its dataset and runs what the page does every few seconds. */
    async moveTo(now, { check = true } = {}) {
      host.now = now;
      if (check) host.check();
      await page.settle();
      for (const { run } of ticks) run();
      await page.settle();
    },
    tile: (id) => root.one({ "data-tile": id }).seen,
    panel: (id) => root.one({ "data-panel": id }),
    chip: () => root.one({ class: "state" }).seen,
    /** The path of a line or of the bars of a panel. */
    shape: (id, attributes) => root.one({ "data-panel": id }).all({ tag: "path", ...attributes }).map((path) => path.getAttribute("d")).join(""),
  };
  await page.settle();
  return page;
}

module.exports = { openPage };
