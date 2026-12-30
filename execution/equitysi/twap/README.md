---
kind: execution
title: "TWAP"
summary: "Splits an order into equal slices over a time window, with the rest on the last slice."
tags: [vth-community, execution, twap]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.0.0": "The TWAP algorithm of vth as a plugin. Its name, options, plans and child orders are the same."
  "1.0.1": "The quantity step of the venue grows above a slice during a run: the run stops with a report. Before, it ended with an error and no report. The smallest quantity of the venue rises during a run: the run stops with a report and sends no later slice. When neither changes, every plan and every child order is the same."
---

TWAP sends a large order in equal parts, one at the start of each interval of a time window. It is
the algorithm `twap` that vth itself had, with the same name, so older journals and records still
match. While your vth has its own `twap`, vth runs that one, and this plugin changes nothing.

## What it does to an order

Buy 10 between 09:00 and 09:03, one slice a minute, on a market whose quantity step is 1:

| Slice | Due | Quantity |
|---|---|---|
| 1 | 09:00 | 3 |
| 2 | 09:01 | 3 |
| 3 | 09:02 | 4 |

Each slice is the order divided by the number of slices, rounded down to the quantity step. The last
slice takes the rest, so the sum is always the whole order.

Without a limit price each child is a market order. With one, each child is a limit order at your
limit price that takes what it can at once; what is left of it is cancelled (IOC).

## Options

It has none. It needs an interval (`--interval`), which with the window gives the number of slices.

## When it refuses

- `EXEC_PARAM`: the quantity is not on the quantity step, the limit price is not on the price tick,
  there is no interval, or the interval is longer than the window.
- `EXEC_SLICE_TOO_SMALL`: a slice is below the smallest quantity or value of the market. Use a longer
  interval or a larger order.

The market can change its rules while a run goes on. When a slice is due and is now 0 on a larger
quantity step, or below a larger smallest quantity, the run stops with `EXEC_SLICE_TOO_SMALL` and a
report, and sends no later slice. As in every other stop, the orders that were sent before stay as
they are.

## Install

```sh
vth plugins install equitysi/twap
vth exec run --account fake:main --symbol BTCUSDT --side buy --qty 0.3 --algo twap \
  --window 2026-01-05T09:00:00Z/2026-01-05T09:30:00Z --interval 5m
```

`vth exec run` is a dry run unless you add `--live`.

## Limits

It does not look at volume or at the price, and it cannot promise a full fill. The plugin reaches no
host, sends nothing itself and needs no credential: vth sends the child orders through your account's
connector.
