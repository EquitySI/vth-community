---
kind: execution
title: "Best bid/ask"
summary: "Spreads an order over a time window as limit orders at the best bid or the best ask."
tags: [vth-community, execution, best-bid-ask]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.0.0": "The best-bid-ask algorithm of vth as a plugin. Its name, options, plans and child orders are the same."
---

Best bid/ask splits an order into equal slices over a time window and prices each one from the best
bid and ask at that moment. It is the algorithm `best-bid-ask` that vth itself had, with the same name,
so older journals and records still match. While your vth has its own `best-bid-ask`, vth runs that one,
and this plugin changes nothing.

## What it does to an order

Buy 10 in three slices on a market whose quantity step is 1: the slices are 3, 3 and 4. The price of
each child comes from the option `touch`. With a bid of 100.07, an ask of 100.20 and a price tick of
0.05:

| `touch` | A buy is priced at | A sell is priced at | How long it stays |
|---|---|---|---|
| `join` | 100.05, the bid rounded down | 100.20, the ask rounded up | until the next slice (GTC, then vth cancels it) |
| `take` | 100.20, the ask rounded up | 100.05, the bid rounded down | it takes what it can at once, the rest is cancelled (IOC) |

With a limit price no child is ever priced worse than the limit: a buy never above it, a sell never
below it.

## Options

- `touch`: `join` waits on your own side of the market, `take` trades against the other side. `join`
  when you do not say.

It needs an interval (`--interval`), which with the window gives the number of slices.

## When it refuses

- `EXEC_NO_QUOTE`: there is no bid and ask, the bid is not below the ask, or they are too old. Nothing
  more is sent; it never falls back to a market order.
- `EXEC_PARAM`: the quantity is not on the quantity step, the limit price is not on the price tick,
  an option is wrong, there is no interval, or the interval is longer than the window.
- `EXEC_SLICE_TOO_SMALL`: a slice is below the smallest quantity of the market. Use a longer interval
  or a larger order.

## Install

```sh
vth plugins install equitysi/best-bid-ask
vth exec run --account fake:main --symbol BTCUSDT --side buy --qty 0.3 --algo best-bid-ask \
  --window 2026-01-05T09:00:00Z/2026-01-05T09:30:00Z --interval 5m --touch join
```

`vth exec run` is a dry run unless you add `--live`.

## Limits

The connector of your account must serve the best bid and ask. A `join` order may never fill, and what
is left at the end of the window stays unfilled. The plugin reaches no host, sends nothing itself and
needs no credential: vth reads the quotes and sends the child orders through your account's connector.
