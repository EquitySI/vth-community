// The build vth installs: `npm run build` writes dist/ with index.html, its one script and its styles, and the
// manifest. Base `./` (the host serves the folder under its own path), one chunk and no `import()` (a plugin loads no
// module at run time), a classic script (the host's frame and the checker's jsdom run it), every asset a style uses
// written into the file as a `data:` URL (the frame loads nothing else), and no module preload polyfill (it calls fetch).
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";
import manifest from "./vth-plugin.json" with { type: "json" };

/** Copies vth-plugin.json into the build and makes the page's script a classic one. */
function vthPlugin(): Plugin {
  return {
    name: "vth-plugin",
    apply: "build",
    transformIndexHtml: {
      order: "post",
      handler: (html) => html.replace(/<script type="module" crossorigin src=/g, "<script defer src=").replace(/ crossorigin(?=[ >])/g, ""),
    },
    generateBundle() {
      this.emitFile({ type: "asset", fileName: "vth-plugin.json", source: `${JSON.stringify(manifest, null, 2)}\n` });
    },
  };
}

export default defineConfig({
  base: "./",
  plugins: [react(), vthPlugin()],
  build: {
    outDir: "dist",
    emptyOutDir: true,
    assetsDir: "",
    assetsInlineLimit: Number.MAX_SAFE_INTEGER,
    cssCodeSplit: false,
    modulePreload: false,
    sourcemap: false,
    rolldownOptions: {
      output: {
        format: "iife",
        codeSplitting: false,
        entryFileNames: "main.js",
        assetFileNames: "[name][extname]",
      },
    },
  },
  test: {
    environment: "jsdom",
    include: ["tests/**/*.test.{ts,tsx}"],
  },
});
