"use strict";
// Read only, by its source: no file of a version calls a function named like submit, cancel, amend or an order call,
// the only broker methods it calls are the five reads of host API 3, and each manifest asks for its version's permissions.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const entry = path.join(__dirname, "..");
const versions = fs.readdirSync(entry).filter((name) => fs.existsSync(path.join(entry, name, "vth-plugin.json")));
const sources = (version) =>
  fs
    .readdirSync(path.join(entry, version))
    .filter((name) => /\.(js|html)$/.test(name))
    .map((name) => [`${version}/${name}`, fs.readFileSync(path.join(entry, version, name), "utf8")]);
/** The permissions of each released version; a later version asks for market.read only. */
const PERMISSIONS = { "1.0.0": ["market.read", "broker.read"] };
const ACTING = /^(submit|cancel|amend|order|place|modify|close(?=pos))/i;

test("no source calls a function that acts on an order", () => {
  for (const version of versions) {
    for (const [file, text] of sources(version)) {
      for (const match of text.matchAll(/(?<![\w$])([A-Za-z_$][\w$]*)\s*\(/g)) {
        const name = match[1];
        assert.ok(!ACTING.test(name), `${file} calls ${name}`);
        assert.ok(!/[a-z0-9]Order/.test(name), `${file} calls ${name}`);
      }
    }
  }
});

test("the only broker methods called are the reads of host API 3", () => {
  for (const version of versions) {
    for (const [file, text] of sources(version)) {
      for (const match of text.matchAll(/vth\.broker\.([A-Za-z_$][\w$]*)/g)) {
        assert.ok(["accounts", "snapshot", "quote", "subscribe", "unsubscribe"].includes(match[1]), `${file} calls the broker method ${match[1]}`);
      }
    }
  }
});

test("a version without broker.read calls no broker method", () => {
  for (const version of versions.filter((name) => !(PERMISSIONS[name] || []).includes("broker.read"))) {
    for (const [file, text] of sources(version)) assert.doesNotMatch(text, /vth\.broker\b/, file);
  }
});

test("each manifest asks for its version's permissions, declares host API 3 and connects nowhere", () => {
  for (const version of versions) {
    const manifest = JSON.parse(fs.readFileSync(path.join(entry, version, "vth-plugin.json"), "utf8"));
    assert.deepEqual(manifest.permissions, PERMISSIONS[version] || ["market.read"], version);
    assert.equal(manifest.host_api, 3);
    assert.deepEqual(manifest.connect, []);
  }
});
