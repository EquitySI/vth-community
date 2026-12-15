"use strict";
// Nothing leaves the machine: the manifest's connect is empty, no file of the plugin names an address, the code has no
// network call and no storage, and the page loads only its own script and stylesheet. (The host's policy is the wall;
// this keeps the code honest before it reaches the wall.)
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const folder = path.join(__dirname, "..", "1.0.0");
const read = (file) => fs.readFileSync(path.join(folder, file), "utf8");
const manifest = JSON.parse(read("vth-plugin.json"));
const files = fs.readdirSync(folder).filter((file) => /\.(html|js|css|json)$/.test(file));
// The names are split so that this file does not itself hold them.
const word = (...parts) => new RegExp(parts.join(""));

test("connect is empty", () => {
  assert.deepEqual(manifest.connect, []);
});

test("no file of the plugin holds an address", () => {
  for (const file of files) {
    assert.doesNotMatch(read(file), /\b[a-z][a-z0-9+.-]*:\/\//i, file);
    assert.doesNotMatch(read(file), /\/\/[a-z0-9-]+\.[a-z]{2,}/i, file);
  }
});

test("the code has none of the three network calls, and no other way out", () => {
  const code = read("main.js");
  for (const [name, pattern] of [
    ["fetch", word("\\bfe", "tch\\b")],
    ["Web" + "Socket", word("Web", "Socket")],
    ["XMLHttp" + "Request", word("XMLHttp", "Request")],
    ["Event" + "Source", word("Event", "Source")],
    ["sendBeacon", word("send", "Beacon")],
    ["dynamic import", word("\\bimport\\s*", "\\(")],
    ["importScripts", word("import", "Scripts")],
    ["Worker", /\b(Shared)?Worker\b/],
    ["eval", /\beval\s*\(/],
    ["Function constructor", /\bnew\s+Function\b/],
    ["WebRTC", /RTCPeerConnection/],
    ["window.open", word("window\\.", "open")],
    ["location", /\blocation\b/],
    ["document.cookie", /document\.cookie/],
    ["storage", /localStorage|sessionStorage|indexedDB/],
    ["image beacon", /new\s+Image\b/],
  ]) {
    assert.doesNotMatch(code, pattern, name);
  }
});

test("the code calls only vth.hello, vth.market and vth.ui", () => {
  const calls = new Set(read("main.js").match(/\bvth\.[a-z]+(?:\.[a-zA-Z]+)?/g));
  assert.deepEqual([...calls].sort(), [
    "vth.hello", "vth.market.datasets", "vth.market.history", "vth.market.subscribe", "vth.market.unsubscribe",
    "vth.ui.onRetry", "vth.ui.onTheme", "vth.ui.setQuery", "vth.ui.setStatus",
  ]);
});

test("the page loads nothing from outside: one local script, one local stylesheet, no inline code, no frame, no form", () => {
  const html = read("index.html");
  assert.deepEqual(html.match(/<script\b[^>]*>/gi), ['<script src="main.js">']);
  assert.deepEqual(html.match(/<link\b[^>]*>/gi), ['<link rel="stylesheet" href="style.css">']);
  assert.doesNotMatch(html, /<(iframe|form|object|embed|img|video|audio|base)\b/i);
  assert.doesNotMatch(html, /\son[a-z]+\s*=/i, "no inline event handler");
  assert.doesNotMatch(read("style.css"), /@import|url\(/i);
});
