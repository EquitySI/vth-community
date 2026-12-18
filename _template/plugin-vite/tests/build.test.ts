// What `npm run build` wrote to dist/ (run it first): the folder vth installs. One page, one script, one style sheet and
// the manifest; a classic script with no `import()` and no network call; and no URL but the text React DOM carries.
import { describe, expect, it } from "vitest";
import source from "../vth-plugin.json" with { type: "json" };

const files = Object.fromEntries(
  Object.entries(import.meta.glob<string>("../dist/**/*", { query: "?raw", import: "default", eager: true })).map(
    ([path, text]) => [path.replace("../dist/", ""), text],
  ),
);
const text = (name: string): string => files[name] ?? "";

// The same patterns as the catalog checker's rule JS-NET (vector_trading/extensions/check_syntax.py).
const NETWORK = /(?<![\w$.])(fetch\s*\(|WebSocket\b|XMLHttpRequest\b|EventSource\b)|sendBeacon\s*\(|(?<![\w$.])import\s*\(|window\.open\s*\(/;
const ADDRESS = /\b(?:https?|wss?):\/\/(?:[^/\s@"']*@)?([a-z0-9.-]+)/gi;
// React DOM names the XML namespaces (createElementNS) and links its error decoder in error messages; neither is a host
// the page contacts. Any other host in the build is a new outbound destination.
const REACT_TEXT_HOSTS = ["react.dev", "www.w3.org"];

describe("dist/", () => {
  it("holds the page, its one script, its styles and the manifest, and nothing else", () => {
    expect(Object.keys(files).sort(), "run `npm run build` before `npm test`").toEqual(["index.html", "main.js", "style.css", "vth-plugin.json"]);
  });

  it("carries the manifest as it is in the project", () => {
    expect(JSON.parse(text("vth-plugin.json"))).toEqual(source);
    expect(source.entry).toBe("index.html");
    expect(source.connect).toEqual([]);
  });

  it("loads its script and styles by relative path, as a classic script", () => {
    const page = text("index.html");
    expect(page).toContain('<script defer src="./main.js"></script>');
    expect(page).toContain('<link rel="stylesheet" href="./style.css">');
    expect(page).not.toMatch(/type="module"|crossorigin|<script>/);
  });

  it("keeps the text vth.ui.setStatus that the core checker looks for (CON-PLUGIN)", () => {
    expect(text("main.js")).toMatch(/\bvth\.ui\.setStatus\s*\(/);
  });

  it("makes no network call and imports no module at run time", () => {
    for (const name of ["index.html", "main.js"]) expect(text(name).match(NETWORK)?.[0], name).toBeUndefined();
  });

  it("names no host but the text React DOM carries", () => {
    const hosts = new Set(Object.values(files).flatMap((body) => [...body.matchAll(ADDRESS)].map((match) => match[1]!.toLowerCase())));
    expect([...hosts].filter((host) => !REACT_TEXT_HOSTS.includes(host))).toEqual([]);
  });

  it("links no asset: a style's image or font is a data: URL", () => {
    const links = [...text("style.css").matchAll(/url\(\s*["']?([^"')]*)/g)].map((match) => match[1]!);
    expect(links.filter((link) => !link.startsWith("data:"))).toEqual([]);
  });
});
