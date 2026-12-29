---
kind: dataset
title: "DNSE market data"
summary: "Vietnamese stocks, VN30 futures and indices from DNSE's public price board, with live bars; no key and no login."
tags: [vietnam, dnse, ohlcv]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "0.1.0": |-
    The first version in the community catalog. The code is that of the source `dnse` in the vth core, so the bars are
    the same and a dataset already downloaded from it stays as it is.
---

DNSE market data is a data source for vth, id `dnse`: historical and live bars of Vietnamese stocks, VN30 futures and
indices, as DNSE's web price board shows them.

Markets: `hose`, `hnx` and `upcom` (stocks), `futures` (VN30 index futures, such as `VN30F1M`) and `index`.

- Stock prices are in VND. Indices and futures are in points; one futures contract is worth 100,000 VND a point.
- A daily bar ends at the close of its market: 14:45 in Vietnam (07:45 UTC), and 15:00 (08:00 UTC) for UPCOM.
- Minute bars of stocks go back about three months, of futures to 2019 and of indices to 2020. Daily bars go back to
  2010-2014. A minute without a trade has no bar.
- The vendor does not say whether its history is adjusted for splits and dividends, so check it before you use a long
  history.

## Install

```sh
vth plugins install equitysi/dnse-market-data
```

The source id stays `dnse`, so your datasets and recipes need no change. `vth sources list` shows the source. While
your version of vth still has a source `dnse` of its own, this package takes its place.

## What it sends

It sends no key and reaches two hosts:
- `api.dnse.com.vn`: GET requests with the symbols, the bar size and the time range you ask for;
- `datafeed-krx.dnse.com.vn`: the live feed, an anonymous WebSocket. It gets the symbols and the bar size of a dataset
  that you keep live.

The live feed asks for an `Origin` header, which names DNSE's price board, `https://banggia.dnse.com.vn`. No request goes
to that address. The source reads no account and places no order.
