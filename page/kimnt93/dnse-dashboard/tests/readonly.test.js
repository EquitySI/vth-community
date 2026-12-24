"use strict";
// Read only, by its source: no file of it calls a function named like submit, cancel, amend or an order call,
// the only broker methods it calls are the five reads of host API 3, and the manifest asks for market.read alone.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const source = path.join(__dirname, "..", "src");
const sources = () =>
  fs
    .readdirSync(source)
    .filter((name) => /\.(js|html)$/.test(name))
    .map((name) => [`src/${name}`, fs.readFileSync(path.join(source, name), "utf8")]);
const ACTING = /^(submit|cancel|amend|order|place|modify|close(?=pos))/i;

test("no source calls a function that acts on an order", () => {
  for (const [file, text] of sources()) {
    for (const match of text.matchAll(/(?<![\w$])([A-Za-z_$][\w$]*)\s*\(/g)) {
      const name = match[1];
      assert.ok(!ACTING.test(name), `${file} calls ${name}`);
      assert.ok(!/[a-z0-9]Order/.test(name), `${file} calls ${name}`);
    }
  }
});

test("the only broker methods called are the reads of host API 3", () => {
  for (const [file, text] of sources()) {
    for (const match of text.matchAll(/vth\.broker\.([A-Za-z_$][\w$]*)/g)) {
      assert.ok(["accounts", "snapshot", "quote", "subscribe", "unsubscribe"].includes(match[1]), `${file} calls the broker method ${match[1]}`);
    }
  }
});

test("without the permission broker.read no broker method is called", () => {
  for (const [file, text] of sources()) assert.doesNotMatch(text, /vth\.broker\b/, file);
});

test("the manifest asks for market.read only, declares host API 3 and connects nowhere", () => {
  const manifest = JSON.parse(fs.readFileSync(path.join(source, "vth-plugin.json"), "utf8"));
  assert.deepEqual(manifest.permissions, ["market.read"]);
  assert.equal(manifest.host_api, 3);
  assert.deepEqual(manifest.connect, []);
});
