---
kind: page
title: "Crypto movers"
summary: "Binance 24 h top gainers, top losers and the 20 most active spot USDT pairs, live from the public mini-ticker stream."
tags: [vth-community, crypto, binance, live]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "Crypto movers, dark: top gainers, top losers and the 20 most active spot USDT pairs by 24 h value, marked Live"}
screenshots:
  - {file: assets/shot-1.webp, alt: "Crypto movers, light, with the pointer on the most active pair to show every figure of its row"}
  - {file: assets/shot-2.webp, alt: "Crypto movers, dark, when the stream cannot connect: Not live, no numbers, and the time of the next retry"}
changelog:
  "1.0.0": |-
    The first version: Binance 24 h top gainers, top losers and the 20 most active spot USDT pairs from the public stream !miniTicker@arr, drawn at most twice a second, with retry and back-off.
---

Crypto movers shows the 24-hour top gainers, the top losers and the 20 most active spot USDT pairs of Binance, live.

What it shows
- Top gainers: the 20 pairs with the largest 24 h gain.
- Top losers: the 20 pairs with the largest 24 h loss.
- Most active: the 20 pairs with the largest 24 h traded value in USDT.
- Each change has its sign and an arrow, so colour is never the only signal. Point at a row for its last price, 24 h open, high, low, volume and value.

Live updates
It reads Binance's public all-market mini-ticker stream, which sends about one message a second with the pairs that changed. The tables are drawn at most twice a second. A lost stream (an error, a close, or 30 seconds of silence) is retried with back-off: 1, 2, 4, 8, 16 and then every 30 seconds. The tab shows "disconnected" with the next retry meanwhile, and Retry now tries at once. When the stream is down the numbers turn grey and the header says Not live with the time of the last message.

What it reads and sends
It connects to one origin only: wss://stream.binance.com:9443. It opens one websocket to the stream !miniTicker@arr and never sends a message on it. So what reaches Binance is the stream name in the address, plus the connection metadata any website sees (your IP address and your browser's user agent). It sends no symbol list, no account, no key and no vth data. It reads nothing from vth. The page's content security policy allows no other origin.

What it needs
A network that reaches Binance. Binance refuses some regions; there the tab stays disconnected and keeps retrying.

What it does not do
It places no order, needs no account or key, and is not advice. Check Binance's terms of use.
