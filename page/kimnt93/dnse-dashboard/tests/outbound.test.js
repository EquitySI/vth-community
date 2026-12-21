"use strict";
// The plugin reaches nothing: its manifest's `connect` is empty, and no file of a version holds a network call, a URL
// or a file loaded from elsewhere. The names of the network calls are spelt in parts here so that the core checker's own
// scan of this file (JS-NET) does not read this test as a call.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const entry = path.join(__dirname, "..");
const versions = fs.readdirSync(entry).filter((name) => fs.existsSync(path.join(entry, name, "vth-plugin.json")));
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

test("there is a version, and each manifest connects nowhere, reads the market and says it sends nothing", () => {
  assert.ok(versions.length > 0);
  for (const version of versions) {
    const manifest = JSON.parse(fs.readFileSync(path.join(entry, version, "vth-plugin.json"), "utf8"));
    assert.deepEqual(manifest.connect, [], version);
    assert.deepEqual(manifest.permissions, version === "1.0.0" ? ["market.read", "broker.read"] : ["market.read"], version);
    assert.equal(manifest.host_api, 3, version);
    assert.match(manifest.sends, /^Nothing/, version);
  }
});

test("no file of a version names a network call, a URL scheme or a dynamic import", () => {
  for (const version of versions) {
    for (const name of fs.readdirSync(path.join(entry, version))) {
      if (!/\.(js|html|css)$/.test(name)) continue;
      const text = fs.readFileSync(path.join(entry, version, name), "utf8");
      for (const word of NETWORK) assert.ok(!text.includes(word), `${version}/${name} names ${word}`);
      assert.doesNotMatch(text, /\b[a-z][a-z0-9+.-]*:\/\//i, `${version}/${name} holds a URL`);
      assert.doesNotMatch(text, new RegExp(join("\\bimport", "\\s*\\(")), `${version}/${name} imports`);
      assert.doesNotMatch(text, /\beval\s*\(|new\s+Function\b/, `${version}/${name} evaluates text`);
    }
  }
});

test("the page loads only its own two scripts and stylesheet, with no inline code, frame, form or image", () => {
  for (const version of versions) {
    const html = fs.readFileSync(path.join(entry, version, "index.html"), "utf8");
    assert.deepEqual(html.match(/<script\b[^>]*>/gi), ['<script src="chart.js">', '<script src="main.js">']);
    assert.deepEqual(html.match(/<link\b[^>]*>/gi), ['<link rel="stylesheet" href="style.css">']);
    assert.doesNotMatch(html, /<(iframe|form|object|embed|img|video|audio|base)\b/i);
    assert.doesNotMatch(html, /\son[a-z]+\s*=/i);
    assert.doesNotMatch(fs.readFileSync(path.join(entry, version, "style.css"), "utf8"), /@import|url\(/i);
  }
});
