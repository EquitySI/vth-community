---
kind: page
title: "Market board"
summary: "A live watchlist of every dataset's symbols: last price, change, volume and a sparkline of the last 30 closes, read through the host."
tags: [vth-community, market, watchlist, live]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "Market board, dark: 20 symbols of a VN30 1-minute and a crypto daily dataset with last, change, volume and sparklines"}
screenshots:
  - {file: assets/shot-1.webp, alt: "Market board, light, sorted by change, largest gain first, with the pointer on a sparkline"}
  - {file: assets/shot-2.webp, alt: "Market board, dark, showing one dataset sorted by volume"}
changelog:
  "1.0.0": |-
    The first version: a live watchlist of every dataset's symbols with the last price, the change against the previous bar, the volume and a sparkline, through host API 1 (market.read).
---

Market board is a watchlist of every symbol of every dataset on this machine, in one dense table that updates live.

What it shows
- One row per symbol and dataset: the last price, the change against the previous bar's close (for a daily dataset, the day's change), the last bar's volume, and a sparkline of the last 30 closes.
- Point at a sparkline for its low, high and last close; point at a row for the time of its last bar.
- A row whose price just moved is tinted for a moment, and the change keeps its arrow and sign, so colour is never the only signal.
- Sort by symbol, change or volume, and show every dataset or one. Both are kept in the tab's address (?sort=change&dataset=...), so a reload or a pasted address brings the same view back.

Live updates
The board subscribes to the host's market data. A streaming dataset (for example a DNSE live feed) moves its rows as bars arrive; a polled dataset moves at its feed's pace. The host allows 8 subscriptions of 200 symbols each; beyond that the board says how many symbols are not live. It draws at most twice a second.

What it reads and sends
It reads only through the host (host API 1, permission market.read): the list of datasets, their recent bars, and new bars. Its manifest connects nowhere, so the page's content security policy lets nothing leave the browser: nothing leaves the machine.

What it needs
At least one dataset (vth data download). With none, the board says so.

What it does not do
It places no order and reads no account. It does not download data: it shows what your datasets hold.
