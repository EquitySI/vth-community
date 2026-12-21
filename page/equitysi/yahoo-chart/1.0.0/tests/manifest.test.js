"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { checkManifest, checkFolder, pluginFolders } = require("../../../../validate-manifest.js");
const { checkVersionFolder } = require("../../../../validate-catalog.js");

const folder = path.join(__dirname, "..");
const manifest = JSON.parse(fs.readFileSync(path.join(folder, "vth-plugin.json"), "utf8"));

test("the manifest of yahoo-chart is valid, and its folder is a valid plugin folder", () => {
  assert.deepEqual(checkManifest(manifest), []);
  // The folder is plugins/<name>/<version>: its name is the version, so the folder is checked by name and version.
  assert.deepEqual(checkVersionFolder(folder, "yahoo-chart", "1.0.0"), []);
});

test("connect is exactly the Yahoo stream origin, and the only permission is market.read", () => {
  assert.deepEqual(manifest.connect, ["wss://streamer.finance.yahoo.com"]);
  assert.deepEqual(manifest.permissions, ["market.read"]);
  assert.equal(manifest.name, "yahoo-chart");
  assert.match(manifest.sends, /symbols you type/);
});

test("the validator refuses what Spec 41 section 8.1 refuses", () => {
  const bad = (change, pattern) => {
    const errors = checkManifest({ ...manifest, ...change });
    assert.ok(errors.some((e) => pattern.test(e)), `${JSON.stringify(change)} -> ${errors.join("; ")}`);
  };
  bad({ schema: "vth.plugin.v2" }, /schema/);
  bad({ name: "Yahoo Chart" }, /name/);
  bad({ name: "a".repeat(49) }, /name/);
  bad({ title: "" }, /title/);
  bad({ title: "a\nb" }, /title/);
  bad({ version: "1.0" }, /version/);
  bad({ entry: "../index.html" }, /entry/);
  bad({ entry: "/index.html" }, /entry/);
  bad({ entry: "index.js" }, /entry/);
  bad({ entry: "a/./index.html" }, /entry/);
  bad({ icon: "Chart" }, /icon/);
  bad({ host_api: 2 }, /host_api/);
  bad({ permissions: ["market.read", "market.read"] }, /permissions/);
  bad({ permissions: ["orders.write"] }, /permissions/);
  bad({ sends: "" }, /sends/);
  bad({ sends: "x".repeat(301) }, /sends/);
  bad({ extra: 1 }, /unknown key/);
  for (const origin of ["ws://streamer.finance.yahoo.com", "http://example.com", "wss://*.yahoo.com", "wss://example.com/path", "wss://Example.com", "wss://example.com:0", "wss://example.com:65536", "wss://", "streamer.finance.yahoo.com"]) {
    bad({ connect: [origin] }, /connect/);
  }
  bad({ connect: ["wss://example.com", "wss://example.com"] }, /connect/);
  for (const key of ["name", "title", "version", "entry", "sends", "schema", "host_api"]) {
    const copy = { ...manifest };
    delete copy[key];
    assert.ok(checkManifest(copy).some((e) => e.includes(`missing '${key}'`)), key);
  }
  assert.deepEqual(checkManifest({ ...manifest, connect: ["https://example.com:8443", "wss://a.b-c.example.org"] }), []);
  assert.deepEqual(checkManifest("x"), ["the manifest is not a JSON object"]);
  assert.deepEqual(checkManifest([]), ["the manifest is not a JSON object"]);
});

test("a folder is refused for a wrong name, a missing entry, a file type the host refuses, or a link", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "vth-plugins-test-"));
  try {
    const make = (name, files, json = { ...manifest, name }) => {
      const dir = path.join(root, name);
      fs.mkdirSync(dir, { recursive: true });
      fs.writeFileSync(path.join(dir, "vth-plugin.json"), JSON.stringify(json));
      for (const [file, text] of Object.entries(files)) fs.writeFileSync(path.join(dir, file), text);
      return dir;
    };
    assert.deepEqual(checkFolder(make("good", { "index.html": "<p>" })), []);
    assert.ok(checkFolder(make("other", { "index.html": "<p>" }, { ...manifest })).some((e) => /folder name/.test(e)));
    assert.ok(checkFolder(make("noentry", {})).some((e) => /not in the folder/.test(e)));
    assert.ok(checkFolder(make("exe", { "index.html": "<p>", "run.sh": "#!/bin/sh" })).some((e) => /file type/.test(e)));
    const linked = make("linked", { "index.html": "<p>" });
    fs.symlinkSync("index.html", path.join(linked, "alias.html"));
    assert.ok(checkFolder(linked).some((e) => /symbolic link/.test(e)));
    fs.mkdirSync(path.join(root, "bad-json"));
    fs.writeFileSync(path.join(root, "bad-json", "vth-plugin.json"), "{");
    assert.equal(checkFolder(path.join(root, "bad-json")).length, 1);
    fs.mkdirSync(path.join(root, "_template"));
    fs.writeFileSync(path.join(root, "_template", "vth-plugin.json"), "{}");
    assert.ok(!pluginFolders(root).some((f) => f.endsWith("_template")));
    assert.ok(pluginFolders(root).some((f) => f.endsWith("good")));
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});
