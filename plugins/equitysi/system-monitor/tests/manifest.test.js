"use strict";
// The manifest of every version, against Spec 41 section 8.1 and the card: host API 2, system.read only, no connect.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const entry = path.join(__dirname, "..");
const versions = fs.readdirSync(entry).filter((name) => /^\d+\.\d+\.\d+$/.test(name));
const KEYS = ["schema", "name", "title", "version", "entry", "icon", "host_api", "permissions", "connect", "sends"];

test("there is a version folder", () => {
  assert.ok(versions.includes("1.0.0"));
});

for (const version of versions) {
  const folder = path.join(entry, version);
  const manifest = JSON.parse(fs.readFileSync(path.join(folder, "vth-plugin.json"), "utf8"));

  test(`${version}: the manifest names this plugin and this folder, with only the keys Spec 41 allows`, () => {
    assert.equal(manifest.schema, "vth.plugin.v1");
    assert.equal(manifest.name, "system-monitor");
    assert.equal(manifest.version, version);
    assert.match(manifest.title, /^[^\n]{1,80}$/);
    assert.equal(manifest.entry, "index.html");
    assert.ok(fs.statSync(path.join(folder, manifest.entry)).isFile());
    for (const key of Object.keys(manifest)) assert.ok(KEYS.includes(key), `unknown key ${key}`);
  });

  test(`${version}: host API 2 with system.read only, an empty connect, and nothing sent`, () => {
    assert.equal(manifest.host_api, 2);
    assert.deepEqual(manifest.permissions, ["system.read"]);
    assert.deepEqual(manifest.connect, []);
    assert.ok(manifest.sends.length > 0 && manifest.sends.length <= 300);
    assert.match(manifest.sends, /^Nothing leaves the machine/);
  });

  test(`${version}: the folder holds only the file types the host installs`, () => {
    for (const file of fs.readdirSync(folder, { recursive: true })) {
      const full = path.join(folder, file);
      assert.ok(!fs.lstatSync(full).isSymbolicLink(), `${file} is a link`);
      if (fs.statSync(full).isFile()) assert.match(file, /\.(html|js|css|json|svg|png|woff2|txt)$/, file);
    }
  });
}
