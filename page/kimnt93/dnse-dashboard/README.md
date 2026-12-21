---
kind: page
title: "DNSE dashboard"
summary: "VN30F1M candles, the basis and premium against VN30 and the VN30F2M calendar spread, from the DNSE datasets, read only."
tags: [vth-community, dnse, vietnam, futures, basis, dashboard]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "DNSE dashboard: VN30 futures candles, basis and calendar spread on one page, from the DNSE datasets, read only"}
screenshots:
  - {file: assets/shot-1.webp, alt: "VN30F1M 5-minute candles with volume, the basis and premium against VN30 and the VN30F2M calendar spread"}
  - {file: assets/shot-2.webp, alt: "The dashboard, dark, with no VN30 index dataset: the basis panel shows the command that downloads it"}
changelog:
  "1.0.1": |-
    The candles, the basis and the calendar spread, read from the DNSE datasets; the touch panel and
    the account strip are removed. Host API 3, `market.read` only, `connect: []`, read only.
  "1.0.0": |-
    The first version: VN30F1M candles with volume, the basis and premium against the VN30 index, the
    VN30F2M minus VN30F1M calendar spread (both joined only on the bars the two series share), the
    touch of the two contracts and a compact account strip; a missing dataset shows the command that
    downloads it. Host API 3, `market.read` and `broker.read`, `connect: []`, read only.
---

DNSE dashboard puts the VN30 futures on one dense page: a candle chart of VN30F1M, its basis
against the VN30 index and the calendar spread to VN30F2M. It only reads.

What it shows
- VN30F1M candles with volume at 1m, 5m, 15m, 1h or 1D, made from the dataset's 1-minute bars,
  with a read-out (time, open, high, low, close, volume, change) by pointer or arrow keys.
- The basis: VN30F1M close minus VN30 close, in index points, and the premium in percent of the
  index. The calendar spread: VN30F2M close minus VN30F1M close. Both are drawn only at the times
  both series have a bar; a time only one has is left out, never filled in, and the panel says
  how many bars it used ("Basis uses 714 of 750 bars").
- Futures are compared in index points: vth stores a futures dataset as the value of one contract
  in VND (points times 100,000) by default, and the dashboard divides it back.
- New bars move the candles, the basis and the spread as the dataset's live feed brings them. The
  address keeps the interval.

What it needs
- Datasets of the dnse source with VN30F1M, VN30F2M and VN30. The dataset recipe
  equitysi/vn30-basis-1m has all three (vth plugins install equitysi/vn30-basis-1m). A missing
  one leaves its panels empty with the command that downloads it; the others still draw.
- The permission market.read (host API 3). The screenshots were taken over generated bars; the
  second shows the page with the VN30 dataset missing.

What it reads and sends
- It reads through vth only (vth.market.datasets, history and subscribe). It holds no credential.
  Its manifest's connect list is empty, so the page's policy blocks every network request:
  nothing leaves the computer.

What it does not do
- It reads no account and has no call that places, changes or cancels an order.
