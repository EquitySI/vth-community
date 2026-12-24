"use strict";
// The manifest and the folder of this version, read from the version folder itself. The rules of every manifest live
// in the vth core (`vector_trading.extensions.manifest`), which the community checker runs on this folder
// (`make check TYPE=plugin ENTRY=plugins/equitysi/yahoo-chart`); these tests pin what this plugin declares.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const folder = path.join(__dirname, "..");
const manifest = JSON.parse(fs.readFileSync(path.join(folder, "vth-plugin.json"), "utf8"));

test("the manifest names this plugin and this version folder, and its entry is a file of the folder", () => {
  assert.equal(manifest.schema, "vth.plugin.v1");
  assert.equal(manifest.name, "yahoo-chart");
  assert.equal(manifest.version, path.basename(folder));
  assert.equal(path.basename(path.dirname(folder)), manifest.name);
  assert.equal(manifest.entry, "index.html");
  assert.ok(fs.statSync(path.join(folder, manifest.entry)).isFile());
});

test("connect is exactly the Yahoo stream origin, and the only permission is market.read", () => {
  assert.deepEqual(manifest.connect, ["wss://streamer.finance.yahoo.com"]);
  assert.deepEqual(manifest.permissions, ["market.read"]);
  assert.equal(manifest.name, "yahoo-chart");
  assert.match(manifest.sends, /symbols you type/);
});

test("the manifest has the keys of host API 1 and nothing else", () => {
  assert.deepEqual(Object.keys(manifest).sort(), ["connect", "entry", "host_api", "icon", "name", "permissions", "schema", "sends", "title", "version"]);
  assert.equal(manifest.host_api, 1);
  assert.match(manifest.title, /^[^\n]{1,60}$/);
  assert.ok(manifest.sends.length > 0 && manifest.sends.length <= 300);
});

test("the folder holds only the page's own files, and no symbolic link", () => {
  const walk = (dir) => fs.readdirSync(dir, { withFileTypes: true }).flatMap((item) => {
    const full = path.join(dir, item.name);
    assert.ok(!item.isSymbolicLink(), `${full} is a symbolic link`);
    return item.isDirectory() ? (item.name === "tests" ? [] : walk(full)) : [path.relative(folder, full)];
  });
  assert.deepEqual(walk(folder).sort(), ["index.html", "main.js", "style.css", "vth-plugin.json"]);
});
