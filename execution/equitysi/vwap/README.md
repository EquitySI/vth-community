---
kind: execution
title: "VWAP"
summary: "Splits an order over a time window in proportion to the volume of the same minutes on earlier days."
tags: [vth-community, execution, vwap]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.0.0": "The VWAP algorithm of vth as a plugin. Its name, options, plans and child orders are the same."
  "1.0.1": "Each slice gets its exact share: 9 in 3 equal slices is 3, 3, 3 and no longer 2, 2, 5. Only these orders change. (1) A share that was cut, such as 1/3. (2) A window that reaches 00:00 UTC: it now has a volume profile. One such window is refused now with EXEC_NO_PROFILE: one that starts at 00:00 UTC and is longer than 24 hours by less than one interval, for example 00:00 to 00:30 the next day with --interval 1h. (3) lookback_days 1 or 2 without fallback=twap: refused with EXEC_PARAM. (4) A slice below the smallest value of the venue: refused before anything is sent. Also, when the quantity step of the venue grows above the last slice during a run, the run stops with a report. Before, it ended with an error and no report."
---

VWAP sends more of an order when the market usually trades more. It is the algorithm `vwap` that vth
itself had, with the same name, so older journals and records still match. While your vth has its own
`vwap`, vth runs that one, and this plugin changes nothing.

## What it does to an order

Buy 10 in three slices on a market whose quantity step is 1, when on earlier days a quarter of the
volume traded in the first slice, half in the second and a quarter in the third:

| Slice | Share | Quantity |
|---|---|---|
| 1 | 0.25 | 2 |
| 2 | 0.5 | 5 |
| 3 | 0.25 | 3 |

Each slice is the order times its share of the volume, rounded down to the quantity step. The last
slice takes the rest, so the sum is always the whole order: 9 in three slices with the same volume is
3, 3 and 3.

An earlier day is your window, moved back by whole days. So a window from 23:00 to 01:00 reads 23:00
to 01:00 of the nights before. Nothing from the start of your window on is read.

Without a limit price each child is a market order. With one, each child is a limit order at your
limit price that takes what it can at once; what is left of it is cancelled (IOC).

## Options

- `lookback_days`: how many earlier days the shares come from, 3 to 20; 5 when you do not say. At
  least 3 of them must have volume. 1 and 2 are accepted only with `fallback=twap`.
- `fallback`: `twap` gives the slices of the plugin `twap` when there is no usable volume. Without it
  such an order is refused.

It needs an interval (`--interval`), which with the window gives the number of slices.

## When it refuses

- `EXEC_NO_PROFILE`: fewer than 3 earlier days have volume, one slice had none on one of them, or the
  window is longer than 24 hours.
- `EXEC_PARAM`: the quantity is not on the quantity step, the limit price is not on the price tick,
  an option is wrong, there is no interval, or the interval is longer than the window.
- `EXEC_SLICE_TOO_SMALL`: a slice is below the smallest quantity or value of the market. Use a longer
  interval or a larger order. The value is looked at before anything is sent, at the lower of your
  limit price and the last close before the window.

The market can change while a run goes on. When a slice is due and is now below the smallest quantity
or value, or 0 on a larger quantity step, the run stops with `EXEC_SLICE_TOO_SMALL` and a report, and
sends no later slice. As in every other stop, the orders that were sent before stay as they are.

## Install

```sh
vth plugins install equitysi/vwap
vth exec run --account fake:main --symbol BTCUSDT --side buy --qty 0.3 --algo vwap \
  --window 2026-01-05T09:00:00Z/2026-01-05T09:30:00Z --interval 5m --fallback twap
```

`vth exec run` is a dry run unless you add `--live`.

## Limits

- An order that 1.0.0 began and that 1.0.1 slices in another way cannot go on under the same id: vth
  refuses it with `EXEC_PARENT_CONFLICT` and sends nothing.
- It cannot promise a full fill.

The plugin reaches no host, sends nothing itself and needs no credential: vth reads the volume and
sends the child orders through your account's connector.
