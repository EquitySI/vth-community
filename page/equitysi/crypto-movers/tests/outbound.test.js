"use strict";
// The plugin has one outbound path: the websocket to the one origin of its manifest. This test reads every file of the
// plugin and fails on any other address or any other way out. (The host's policy is the wall; this keeps the code
// honest before it reaches the wall.)
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const folder = path.join(__dirname, "..", "1.0.0");
const read = (file) => fs.readFileSync(path.join(folder, file), "utf8");
const manifest = JSON.parse(read("vth-plugin.json"));
const files = fs.readdirSync(folder).filter((file) => /\.(html|js|css|json)$/.test(file));
const ORIGIN = "wss://stream.binance.com:9443";

test("connect is exactly the Binance stream origin", () => {
  assert.deepEqual(manifest.connect, [ORIGIN]);
});

test("sends names the origin and the stream, and says nothing else is sent", () => {
  assert.ok(manifest.sends.includes(ORIGIN));
  assert.ok(manifest.sends.includes("!miniTicker@arr"));
  assert.match(manifest.sends, /IP address and user agent/);
  assert.match(manifest.sends, /no symbol, account, key or vth data/);
});

test("the source holds no other address: every one is the Binance origin", () => {
  for (const file of files) {
    const text = read(file);
    for (const url of text.match(/\b[a-z][a-z0-9+.-]*:\/\/[^\s"'`)<>,]*/gi) ?? []) {
      assert.ok(url === ORIGIN || url.startsWith(`${ORIGIN}/`), `${file}: ${url}`);
    }
    assert.doesNotMatch(text, /(?<![:\w])\/\/[a-z0-9-]+\.[a-z]{2,}/i, `${file}: a protocol-relative address`);
  }
  const main = read("main.js");
  assert.equal((main.match(/wss:\/\//g) ?? []).length, 1, "the origin is written once");
  const { STREAM_URL, ORIGIN: origin, STREAM } = require("../1.0.0/main.js");
  assert.equal(origin, ORIGIN);
  assert.equal(STREAM, "!miniTicker@arr");
  assert.equal(STREAM_URL, `${ORIGIN}/ws/!miniTicker@arr`);
});

test("one socket, and the plugin never sends on it", () => {
  const code = read("main.js");
  assert.equal((code.match(/new\s+Socket\s*\(/g) ?? []).length, 1, "one place opens a socket");
  assert.equal((code.match(/WebSocket\s*:\s*window\.WebSocket/g) ?? []).length, 1);
  assert.doesNotMatch(code, /\.send\s*\(/, "no message is sent on the stream");
});

test("the code has no other way to send data", () => {
  const code = read("main.js");
  for (const [name, pattern] of [
    ["fetch", /\bfetch\s*\(/], ["XMLHttpRequest", /XMLHttpRequest/], ["sendBeacon", /sendBeacon/], ["EventSource", /EventSource/],
    ["dynamic import", /\bimport\s*\(/], ["importScripts", /importScripts/], ["Worker", /\b(Shared)?Worker\b/], ["eval", /\beval\s*\(/],
    ["Function constructor", /\bnew\s+Function\b/], ["WebRTC", /RTCPeerConnection/], ["window.open", /window\.open/], ["location", /\blocation\b/],
    ["document.cookie", /document\.cookie/], ["storage", /localStorage|sessionStorage|indexedDB/], ["image beacon", /new\s+Image\b/],
    ["host market data", /vth\.market/],
  ]) {
    assert.doesNotMatch(code, pattern, name);
  }
});

test("the page loads nothing from outside: one local script, one local stylesheet, no inline code, no frame, no form", () => {
  const html = read("index.html");
  assert.deepEqual(html.match(/<script\b[^>]*>/gi), ['<script src="main.js">']);
  assert.deepEqual(html.match(/<link\b[^>]*>/gi), ['<link rel="stylesheet" href="style.css">']);
  assert.doesNotMatch(html, /<(iframe|form|object|embed|img|video|audio|base)\b/i);
  assert.doesNotMatch(html, /\son[a-z]+\s*=/i, "no inline event handler");
  assert.doesNotMatch(read("style.css"), /@import|url\(/i);
});
