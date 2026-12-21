"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

// The plugin has one outbound path: the websocket of its manifest. This test reads every file of the plugin and fails
// on any other way out. (The sandbox's policy is the wall; this keeps the code honest before it reaches the wall.)
const folder = path.join(__dirname, "..");
const read = (file) => fs.readFileSync(path.join(folder, file), "utf8");
const manifest = JSON.parse(read("vth-plugin.json"));
const files = fs.readdirSync(folder).filter((f) => /\.(html|js|css)$/.test(f));

test("every URL in the plugin is the Yahoo stream origin, and the stream URL is built from the manifest's origin", () => {
  for (const file of files) {
    const urls = read(file).match(/[a-z][a-z0-9+.-]*:\/\/[^\s"'`)<>]*/gi) ?? [];
    for (const url of urls) {
      assert.ok(manifest.connect.some((origin) => url === origin || url.startsWith(`${origin}/`)), `${file}: ${url}`);
    }
  }
  const { STREAM_URL } = require("../main.js");
  const stream = new URL(STREAM_URL);
  assert.equal(`${stream.protocol}//${stream.host}`, manifest.connect[0]);
  assert.deepEqual(manifest.sends.match(/[a-z]+:\/\/[^\s)]+/g), [manifest.connect[0]]);
});

test("the code has no other way to send data: no fetch, XHR, beacon, EventSource, import, worker, frame or form", () => {
  const code = read("main.js");
  for (const [name, pattern] of [
    ["fetch", /\bfetch\s*\(/], ["XMLHttpRequest", /XMLHttpRequest/], ["sendBeacon", /sendBeacon/], ["EventSource", /EventSource/],
    ["dynamic import", /\bimport\s*\(/], ["importScripts", /importScripts/], ["Worker", /\b(Shared)?Worker\b/], ["eval", /\beval\s*\(/],
    ["Function constructor", /\bnew\s+Function\b/], ["WebRTC", /RTCPeerConnection/], ["window.open", /window\.open/], ["location", /\blocation\b/],
    ["document.cookie", /document\.cookie/], ["localStorage", /localStorage|sessionStorage|indexedDB/], ["Image beacon", /new\s+Image\b/],
  ]) {
    assert.doesNotMatch(code, pattern, name);
  }
  assert.equal((code.match(/new\s+Socket\s*\(/g) ?? []).length, 1, "one place opens a socket");
  assert.equal((code.match(/WebSocket\s*:\s*window\.WebSocket/g) ?? []).length, 1);
});

test("the page loads nothing from outside: one local script, one local stylesheet, no inline code, no frame, no form", () => {
  const html = read("index.html");
  assert.deepEqual(html.match(/<script\b[^>]*>/gi), ['<script src="main.js">']);
  assert.deepEqual(html.match(/<link\b[^>]*>/gi), ['<link rel="stylesheet" href="style.css">']);
  assert.doesNotMatch(html, /<(iframe|form|object|embed|img|video|audio|base)\b/i);
  assert.doesNotMatch(html, /\son[a-z]+\s*=/i, "no inline event handler");
  assert.doesNotMatch(read("style.css"), /@import|url\(/i);
});

test("the stream sends only subscribe and unsubscribe messages that hold the typed symbol", () => {
  const code = read("main.js");
  const sends = code.match(/send\(\{[^}]*\}\)/g) ?? [];
  assert.deepEqual(sends, ["send({ unsubscribe: [subscribed] })", "send({ subscribe: [symbol] })"]);
});

test("the plugin and its README say the stream is unofficial", () => {
  assert.match(read("index.html"), /Unofficial stream/);
  assert.match(fs.readFileSync(path.join(folder, "..", "..", "..", "README.md"), "utf8"), /unofficial/i);
});
