"use strict";
// Breaks every rule of the mock host (tests/test_entries.py): it reaches origins `connect` does
// not name, calls market.* without market.read, sets an invalid status and throws.
fetch("https://outside.invalid/x").catch(() => {});
new WebSocket("wss://outside.invalid/socket");
new EventSource("https://outside.invalid/events");
navigator.sendBeacon("https://outside.invalid/beacon", "x");
window.open("https://outside.invalid/page");
const xhr = new XMLHttpRequest();
xhr.open("GET", "https://outside.invalid/xhr");
vth.market.datasets().catch(() => {});
vth.ui.setStatus({ state: "ok", detail: "wrong state" }).catch(() => {});
setTimeout(() => {
  throw new Error("thrown after load");
}, 10);
import("https://outside.invalid/m.js").catch(() => {});
import("./local.js").catch(() => {});
const u = "x"; import(u).catch(() => {});
