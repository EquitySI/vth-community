---
kind: page
title: "Yahoo chart"
summary: "A dense candlestick chart: history from a vth dataset, the last bar moved by Yahoo's unofficial quote stream."
tags: [chart, candlestick, yahoo, unofficial]
license: Proprietary
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "Yahoo chart cover: dataset history plus an unofficial live stream, one host"}
screenshots:
  - {file: assets/shot-1.webp, alt: "^GSPC daily candles read from the global-indices-1d dataset; the stream is disconnected and retrying"}
  - {file: assets/shot-2.webp, alt: "Yahoo chart 1.0.1 on load: status Running, a symbol box and the unofficial stream notice"}
changelog:
  "1.0.1": |-
    - The page sets its status as soon as it loads ("Type a symbol to start."), not only once a
      symbol is open, so the host knows it rendered (the core's CON-PLUGIN rule).
    - Two inner functions are renamed for what they do: cancel is stopTimer and submit is
      openSymbol. The core's HC-ORDER rule read them as order calls; a plugin sends no order.
    - The recorded tick of the decoder test moves to tests/fixtures/tick.js, the one place the core's
      secret check lets a long encoded value through.
    - The tests that read files of the old vth-plugins repository read the plugin's own folder.
    - What the chart shows, what it sends and where it connects are unchanged.
  "1.0.0": |-
    The first version: a candlestick chart over a host dataset with ticks of Yahoo's unofficial
    quote stream. It moved to this repository from vth-plugins.
---

Yahoo chart is a JS plugin for vth: a dense candlestick chart with volume bars.

You type a Yahoo symbol (for example AAPL, BTC-USD or ^GSPC) and pick one of your datasets. The
first screen is read from that dataset through the host (vth.market.history, permission
market.read): up to the last 1,000 bars of the symbol, shown as 60, 120, 240 or 500 candles.
Then ticks of Yahoo's quote stream move the last bar, and the header shows open, high, low, close,
the change and the volume.

The stream is unofficial. It is not a Yahoo API: it can be delayed, rate-limited, change or stop
without notice. When it drops, the plugin says so in its status and tries again by itself, waiting
longer each time, up to 30 seconds. Check Yahoo's terms of use, and do not trade on this chart.

Hosts and what it sends: the plugin opens one WebSocket, to wss://streamer.finance.yahoo.com, and
sends there only the symbol you typed. It sends no account data, no dataset contents and no
token. The page's policy (the manifest's connect list) allows no other origin. It runs in the
browser sandbox of the vth app, places no order and reads no account.
