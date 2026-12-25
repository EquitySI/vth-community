"use strict";
// The page reaches nothing: its manifest's `connect` is empty, and no file of it holds a network call, an address or a file loaded
// from elsewhere. Copied from the dnse-dashboard plugin of kimnt93. The names of the network calls are spelt in parts here, so that
// the core checker's own scan of this file (JS-NET) does not read this test as a call.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const source = path.join(__dirname, "..", "src");
const join = (...parts) => parts.join("");
const NETWORK = [
  join("fe", "tch"),
  join("Web", "Socket"),
  join("XMLHttp", "Request"),
  join("Event", "Source"),
  join("send", "Beacon"),
  join("RTCPeer", "Connection"),
  join("Shared", "Worker"),
  join("import", "Scripts"),
  join("window", ".open"),
  join("document", ".cookie"),
  join("local", "Storage"),
  join("session", "Storage"),
  join("indexed", "DB"),
];

test("the manifest connects nowhere, reads the market and says it sends nothing", () => {
  const manifest = JSON.parse(fs.readFileSync(path.join(source, "vth-plugin.json"), "utf8"));
  assert.deepEqual(manifest.connect, []);
  assert.deepEqual(manifest.permissions, ["market.read"]);
  assert.equal(manifest.host_api, 1);
  assert.match(manifest.sends, /^Nothing/);
});

test("no file of it names a network call, an address or a dynamic import", () => {
  for (const name of fs.readdirSync(source)) {
    if (!/\.(js|html|css)$/.test(name)) continue;
    const text = fs.readFileSync(path.join(source, name), "utf8");
    for (const word of NETWORK) assert.ok(!text.includes(word), `src/${name} names ${word}`);
    assert.doesNotMatch(text, /\b[a-z][a-z0-9+.-]*:\/\//i, `src/${name} holds an address`);
    assert.doesNotMatch(text, new RegExp(join("\\bimport", "\\s*\\(")), `src/${name} imports`);
    assert.doesNotMatch(text, /\beval\s*\(|new\s+Function\b/, `src/${name} evaluates text`);
  }
});

test("the page loads only its own three scripts and stylesheet, with no inline code, frame, form or image", () => {
  const html = fs.readFileSync(path.join(source, "index.html"), "utf8");
  assert.deepEqual(html.match(/<script\b[^>]*>/gi), ['<script src="figures.js">', '<script src="chart.js">', '<script src="main.js">']);
  assert.deepEqual(html.match(/<link\b[^>]*>/gi), ['<link rel="stylesheet" href="style.css">']);
  assert.doesNotMatch(html, /<(iframe|form|object|embed|img|video|audio|base)\b/i);
  assert.doesNotMatch(html, /\son[a-z]+\s*=/i);
  assert.doesNotMatch(fs.readFileSync(path.join(source, "style.css"), "utf8"), /@import|url\(/i);
});

test("it calls the market and its own tab, and has no word for an order or for what the host does not give", () => {
  const text = ["main.js", "chart.js", "index.html"].map((name) => fs.readFileSync(path.join(source, name), "utf8")).join("\n");
  const calls = new Set([...text.matchAll(/\bvth\.([a-z]+\.?[a-zA-Z]*)\(/g)].map(([, name]) => name));
  assert.deepEqual([...calls].sort(), ["hello", "market.datasets", "market.history", "market.subscribe", "ui.onRetry", "ui.onTheme", "ui.setQuery", "ui.setStatus"]);
  assert.doesNotMatch(text, /\b(buy|sell|order book|bid|ask price|imbalance|depth|1D)\b/i);
});
