// The small page of the functional test of src/figures.js: it shows that the module works as an installed plugin loads it, a
// plain script in a page, over the fake host of bars.js.
//
//   node tests/check-page.mjs make <folder>             write the page `figures-check` into a new or empty folder
//   vth plugins js-install kimnt93/figures-check --path <folder>
//   node tests/check-page.mjs open <installed folder>   open that copy in the checker's jsdom (`make install` first)
//
// `open` prints the numbers the page draws. Exit 0 when they are the ones of tests/figures.functional.test.js, 1 when they are
// not or the page fails, 2 on a usage error. Nothing reaches a network: only the folder's own files are served.

import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const { EXPECTED, NOW, fakeHost, readBars, shown } = require("./bars.js");
// A name that never resolves; the loader below answers it from the folder.
const ORIGIN = "https://plugin.vth.invalid";
const WAIT_MS = 5000;

const MANIFEST = {
  schema: "vth.plugin.v1",
  name: "figures-check",
  title: "Figures check",
  version: "1.0.0",
  entry: "index.html",
  icon: "chart",
  host_api: 1,
  permissions: ["market.read"],
  connect: [],
  sends: "Nothing: it reads the datasets on this machine through the host.",
};

const HTML = `<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Figures check</title></head>
<body>
<dl id="figures"></dl>
<p id="state">reading</p>
<script src="figures.js"></script>
<script src="main.js"></script>
</body>
</html>
`;

const MAIN = `"use strict";
const NOW = ${NOW};
${readBars.toString()}
${shown.toString()}
(async () => {
  const bars = await readBars(window.vth, VnfFigures);
  const numbers = shown(VnfFigures.figuresOf({ ...bars, now: NOW }));
  for (const [name, value] of Object.entries(numbers)) {
    const term = document.createElement("dt");
    const text = document.createElement("dd");
    term.textContent = name;
    text.textContent = value;
    document.getElementById("figures").append(term, text);
  }
  document.getElementById("state").textContent = "drawn";
  await window.vth.ui.setStatus({ state: "running", detail: "drawn" });
})().catch((error) => {
  document.getElementById("state").textContent = "failed: " + error.message;
  window.vth.ui.setStatus({ state: "disconnected", detail: "failed" });
});
`;

function make(folder) {
  if (fs.existsSync(folder) && fs.readdirSync(folder).length > 0) {
    process.stderr.write("the folder is not empty; name a new one\n");
    return 2;
  }
  fs.mkdirSync(folder, { recursive: true });
  fs.writeFileSync(path.join(folder, "vth-plugin.json"), `${JSON.stringify(MANIFEST, null, 2)}\n`);
  fs.writeFileSync(path.join(folder, "index.html"), HTML);
  fs.writeFileSync(path.join(folder, "main.js"), MAIN);
  fs.copyFileSync(path.join(HERE, "..", "src", "figures.js"), path.join(folder, "figures.js"));
  process.stdout.write("figures-check: vth-plugin.json, index.html, main.js, figures.js\n");
  return 0;
}

async function open(folder) {
  const tools = path.join(HERE, "..", ".vth-tools", "vth-community", "scripts", "js-host", "package.json");
  if (!fs.existsSync(path.join(path.dirname(tools), "node_modules", "jsdom"))) {
    process.stderr.write("jsdom is not here: run make install first\n");
    return 2;
  }
  const { JSDOM, VirtualConsole, requestInterceptor } = createRequire(tools)("jsdom");
  const files = new Set(fs.readdirSync(folder));
  const failures = [];
  const loader = requestInterceptor((request) => {
    const url = new URL(request.url);
    const name = url.pathname.slice(1);
    if (url.origin !== ORIGIN || !files.has(name)) {
      failures.push(`loads ${request.url}`);
      return new Response("", { status: 404 });
    }
    return new Response(fs.readFileSync(path.join(folder, name)), { headers: { "Content-Type": "text/javascript" } });
  });
  const virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", (error) => failures.push(error.message));
  const host = fakeHost();
  const dom = new JSDOM(fs.readFileSync(path.join(folder, "index.html"), "utf8"), {
    url: `${ORIGIN}/index.html`,
    runScripts: "dangerously",
    resources: { interceptors: [loader] },
    virtualConsole,
    beforeParse: (window) => {
      window.vth = host.vth;
    },
  });
  const until = Date.now() + WAIT_MS;
  while (host.status.length === 0 && Date.now() < until) await new Promise((resolve) => setTimeout(resolve, 20));
  const page = dom.window.document;
  const drawn = Object.fromEntries([...page.querySelectorAll("dt")].map((term) => [term.textContent, term.nextElementSibling.textContent]));
  const state = page.getElementById("state").textContent;
  dom.window.close();
  process.stdout.write(`${JSON.stringify(drawn, null, 2)}\n`);
  if (state !== "drawn") failures.push(`the page says "${state}"`);
  for (const name of new Set([...Object.keys(EXPECTED), ...Object.keys(drawn)])) {
    if (drawn[name] !== EXPECTED[name]) failures.push(`${name} is ${drawn[name]}, not ${EXPECTED[name]}`);
  }
  for (const failure of failures) process.stderr.write(`${failure}\n`);
  process.stdout.write(failures.length === 0 ? "ok: the numbers of functional test 1\n" : "failed\n");
  return failures.length === 0 ? 0 : 1;
}

const [command, folder, ...rest] = process.argv.slice(2);
if (!folder || rest.length > 0 || !["make", "open"].includes(command)) {
  process.stderr.write("usage: node tests/check-page.mjs make <folder> | open <installed folder>\n");
  process.exitCode = 2;
} else {
  process.exitCode = command === "make" ? make(path.resolve(folder)) : await open(path.resolve(folder));
}
