---
kind: page
title: "DNSE data"
summary: "Explorer and live candle chart of your DNSE datasets: coverage, last bar and feed state for stocks, indices and VN30 futures."
tags: [vth-community, dnse, vietnam, ohlcv, chart]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "DNSE data: an OHLCV explorer and candle chart for the DNSE datasets, reading through vth and connecting nowhere"}
screenshots:
  - {file: assets/shot-1.webp, alt: "The DNSE datasets table with coverage, bars and live feed, beside a 5-minute candle chart of VN30F1M with volume"}
  - {file: assets/shot-2.webp, alt: "The VN30 index charted at 15 minutes in the dark theme, with the indices filter on in the datasets table"}
changelog:
  "1.0.0": |-
    The first version: the DNSE datasets table (coverage, bars, last bar, feed state, kind filter), the
    symbol and interval pickers (1m, 5m, 15m, 1h and 1D made from the dataset's bars), and a candle
    chart with volume and a read-out that follows the source's live bars. Host API 1, `market.read`,
    `connect: []`.
---

DNSE data is an explorer and a live candle chart for the DNSE datasets on this machine: the OHLCV
bars that vth's built-in dnse source downloads for Vietnamese stocks (HOSE, HNX, UPCOM), indices
(VN30, VNINDEX and others) and the VN30 index futures (VN30F1M, VN30F2M, VN30F1Q, VN30F2Q).

What it shows
- A table of every symbol of the datasets whose source is dnse: its kind (stock, index, future),
  its coverage (first and last bar of the newest 5,000 bars), the bar count and the feed state:
  Live while the exchange trades and the last bar is recent, Closed outside the session (Monday
  to Friday, 09:00 to 11:30 and 13:00 to 14:45, Vietnam time), or how long ago it was updated.
  Chips filter it by kind.
- A candle chart with the volume under it for the symbol you pick, at 1m, 5m, 15m, 1h or 1D. The
  longer intervals are made from the dataset's 1-minute bars; a daily dataset draws 1D only. Point
  at a candle, or use the arrow keys, to read its time, open, high, low, close, volume and change.
- New bars arrive through vth's live feed of the dataset and move the chart and the table as they
  come. The address keeps the view (symbol, interval and kind), so a reload brings it back.
- VN30 futures are drawn in index points. vth stores a futures dataset as the value of one
  contract in VND (points times 100,000) by default; the plugin divides it back.

What it needs
- vth with the JS plugin host (host API 1) and at least one dataset of the dnse source, for
  example: vth data download --id dnse-futures-1m -s dnse -m futures --symbols VN30F1M,VN30F2M
  --interval 1m. With none, the tab says so and shows the commands.

What it reads and sends
- It reads the datasets through vth only (vth.market.datasets, history and subscribe; permission
  market.read). Its manifest's connect list is empty, so the page's policy blocks every network
  request: it reaches no host and sends nothing anywhere. It needs no key and no account.

What it does not do
- It does not read the order book: bid, ask and depth are not part of a dataset. The touch of a
  connected account is in the DNSE account and DNSE dashboard plugins.
- It does not download data and does not change a dataset.
