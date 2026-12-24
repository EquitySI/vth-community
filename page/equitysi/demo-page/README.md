---
kind: page
title: "Demo page"
summary: "A demo page: lists the datasets on your machine and draws the last closes of a symbol; read only, no network."
tags: [vth-community, chart, demo]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.0.1": "The code moved to `src/`; it works as before."
  "1.0.0": "The first version."
---

Demo page is an example of a page entry: a small web page that vth shows in its own tab, in a
sandboxed frame.

It lists the datasets on your machine through the host (`vth.market.datasets`, permission
`market.read`), and for the one you pick it draws the last closes of its first symbol as a line
(`vth.market.history`). It reports its status to the host once it has drawn.

![The demo page: the made-up daily closes of the symbol DEMO of the demo dataset, drawn as a line](assets/shot-1.webp)

Hosts and what it sends: none. Its manifest's `connect` is empty, so the frame's policy blocks
every request; it reads only what the host gives it.

To build a real page, start from the page template (`make new TYPE=page`); its `docs/WORKER.md`
covers the worker form of a page.
