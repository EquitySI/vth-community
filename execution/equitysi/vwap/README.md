---
kind: execution
title: "VWAP"
summary: "Splits an order over a time window in proportion to the volume of the same minutes on earlier days."
tags: [vth-community, execution, vwap]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.0.0": "The VWAP algorithm of vth as a plugin. Its name, options, plans and child orders are the same."
---

VWAP sends more of an order when the market usually trades more. It is the algorithm `vwap` that vth
itself had, with the same name, so older journals and records still match. While your vth has its own
`vwap`, vth runs that one, and this plugin changes nothing.

## What it does to an order

Buy 10 in three slices on a market whose quantity step is 1, when on earlier days a quarter of the
volume traded in the first slice, half in the second and a quarter in the third:

| Slice | Weight | Quantity |
|---|---|---|
| 1 | 0.25 | 2 |
| 2 | 0.5 | 5 |
| 3 | 0.25 | 3 |

Each slice is the order times its weight, rounded down to the quantity step. The last slice takes the
rest, so the sum is always the whole order.

Without a limit price each child is a market order. With one, each child is a limit order at your
limit price that takes what it can at once; what is left of it is cancelled (IOC).

## Options

- `lookback_days`: how many earlier days the weights come from, 1 to 20; 5 when you do not say. At
  least 3 of them must have volume, so 1 and 2 work only with the fallback.
- `fallback`: `twap` gives every slice the same weight when there is no usable volume. Without it
  such an order is refused.

It needs an interval (`--interval`), which with the window gives the number of slices.

## When it refuses

- `EXEC_NO_PROFILE`: fewer than 3 earlier days have volume, or one slice had none on one of them.
- `EXEC_PARAM`: the quantity is not on the quantity step, the limit price is not on the price tick,
  an option is wrong, there is no interval, or the interval is longer than the window.
- `EXEC_SLICE_TOO_SMALL`: a slice is below the smallest quantity or value of the market. Use a longer
  interval or a larger order.

## Install

```sh
vth plugins install equitysi/vwap
vth exec run --account fake:main --symbol BTCUSDT --side buy --qty 0.3 --algo vwap \
  --window 2026-01-05T09:00:00Z/2026-01-05T09:30:00Z --interval 5m --fallback twap
```

`vth exec run` is a dry run unless you add `--live`.

## Limits

- The weights are rounded down to 18 places. When every slice should get a whole number of steps, a
  slice can get one step less and the last slice more: 9 in three equal slices is 2, 2 and 5.
- A day is a UTC day. A window that reaches or crosses 00:00 UTC has no volume for the slices from
  there on, so it needs the fallback.
- It cannot promise a full fill.

The plugin reaches no host, sends nothing itself and needs no credential: vth reads the volume and
sends the child orders through your account's connector.
