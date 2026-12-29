---
kind: dataset
title: "Binance market data"
summary: "Binance spot and USDT perpetual futures bars from Binance's public market-data API; no key and no login."
tags: [crypto, binance, ohlcv]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "0.1.0": |-
    The first version in the community catalog. The code is that of the source `binance` in the vth core, so the bars are
    the same and a dataset already downloaded from it stays as it is.
---

Binance market data is a data source for vth, id `binance`: historical bars of Binance spot pairs quoted in USDT
and of USDT-margined perpetual futures.

Markets:
- `spot-usdt`: spot pairs, such as `BTCUSDT`;
- `perp-usdt`: perpetual futures. The symbols are those of the spot market, so a panel names them
  `BTCUSDT.PERP`.

Bars of `1m` and `1d` come from Binance; vth makes every other size from the 1m bars. Prices are in USDT. A daily bar
ends at 00:00 UTC of the next day.

## Install

```sh
vth plugins install equitysi/binance-market-data
```

The source id stays `binance`, so your datasets and recipes need no change. `vth sources list` shows the source. While
your version of vth still has a source `binance` of its own, this package takes its place.

## What it sends

It sends GET requests with no key: the symbols, the bar size and the time range you ask for. Spot data comes from
`data-api.binance.vision` and perpetual futures from `fapi.binance.com`. It reaches no other host, reads no account and
places no order.
