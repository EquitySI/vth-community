"use strict";
// The manifest in src/, against Spec 41 section 8.1 and the card: host API 2, system.read only, no connect.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const folder = path.join(__dirname, "..", "src");
const manifest = JSON.parse(fs.readFileSync(path.join(folder, "vth-plugin.json"), "utf8"));
const KEYS = ["schema", "name", "title", "version", "entry", "icon", "host_api", "permissions", "connect", "sends"];

test("the manifest states its version", () => {
  assert.match(manifest.version, /^\d+\.\d+\.\d+$/);
});

test("the manifest names this plugin, with only the keys Spec 41 allows", () => {
  assert.equal(manifest.schema, "vth.plugin.v1");
  assert.equal(manifest.name, "system-monitor");
  assert.match(manifest.title, /^[^\n]{1,80}$/);
  assert.equal(manifest.entry, "index.html");
  assert.ok(fs.statSync(path.join(folder, manifest.entry)).isFile());
  for (const key of Object.keys(manifest)) assert.ok(KEYS.includes(key), `unknown key ${key}`);
});

test("host API 2 with system.read only, an empty connect, and nothing sent", () => {
  assert.equal(manifest.host_api, 2);
  assert.deepEqual(manifest.permissions, ["system.read"]);
  assert.deepEqual(manifest.connect, []);
  assert.ok(manifest.sends.length > 0 && manifest.sends.length <= 300);
  assert.match(manifest.sends, /^Nothing leaves the machine/);
});

test("the folder holds only the file types the host installs", () => {
  for (const file of fs.readdirSync(folder, { recursive: true })) {
    const full = path.join(folder, file);
    assert.ok(!fs.lstatSync(full).isSymbolicLink(), `${file} is a link`);
    if (fs.statSync(full).isFile()) assert.match(file, /\.(html|js|css|json|svg|png|woff2|txt)$/, file);
  }
});
