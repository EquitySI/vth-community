---
kind: execution
title: "TWAP"
summary: "Splits an order into equal slices over a time window, or follows an execution profile over trading time."
tags: [vth-community, execution, twap]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.0.0": "The TWAP algorithm of vth as a plugin. Its name, options, plans and child orders are the same."
  "1.0.1": "The quantity step of the venue grows above a slice during a run: the run stops with a report. Before, it ended with an error and no report. The smallest quantity of the venue rises during a run: the run stops with a report and sends no later slice. When neither changes, every plan and every child order is the same."
  "2.0.0": "Follows an execution profile: equal slices over trading time, paced from what is really filled, passive first when the profile says so. Without a profile the orders are those of 1.0.1. A vth that knows only contract revision 1 refuses this version and keeps 1.0.1."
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

It has none. Without an execution profile it needs an interval (`--interval`), which with the window
gives the number of slices. With a profile the profile says both.

## When it refuses

Without an execution profile:

- `EXEC_PARAM`: the quantity is not on the quantity step, the limit price is not on the price tick,
  there is no interval, or the interval is longer than the window.
- `EXEC_SLICE_TOO_SMALL`: a slice is below the smallest quantity or value of the market. Use a longer
  interval or a larger order.

The market can change its rules while a run goes on. When a slice is due and is now 0 on a larger
quantity step, or below a larger smallest quantity, the run stops with `EXEC_SLICE_TOO_SMALL` and a
report, and sends no later slice. As in every other stop, the orders that were sent before stay as
they are.

## By an execution profile

From 2.0.0 `twap` can follow an [execution profile](https://github.com/EquitySI/vth/blob/main/docs/extending/execution-profile.md),
a file that says how an order is worked. It adds this:

- **Trading time.** The window counts only while the market is open, not in a break or a pause.
- **A pace that follows what is filled.** What goes out is what is due less what is filled or still
  open, never what the clock alone would have due.
- **Passive first**, when the profile says so: an order rests at the best price of your own side for a
  while, then it is taken back and sent again. It crosses when the run is behind by as many slices as
  the profile allows, and for the last order.
- **Rules that no order breaks:** never more in all than the order, the largest slice, the latest
  end, a fresh quote, the quantity step and the smallest order of the venue, and your limit price.

The plan of the time, the pace, the price and these rules are vth's. `twap` only asks for an even pace.

### Example: 10 in ten minutes over the break of the day

The market is open 09:00-11:30 and 13:00-14:30, and an order of 10 is decided at 11:26. This is the
profile:

```yaml
schema: vt.exec.profile.v1
id: try
version: 1.0.0
title: Ten minutes over the break
summary: Even slices over ten minutes of trading, passive first, the rest before the close.
algorithm: {name: twap, version: "2", options: {}}
timing:
  hours: {timezone: Asia/Ho_Chi_Minh, days: [mon, tue, wed, thu, fri], sessions: ["09:00-11:30", "13:00-14:30"]}
  window: 10m
  pace: 1m
  latest_end: {after: 14m, before_close: 5m}
  pauses: none
  at_end: last-order
  last_order_before: 1m
price: {first: passive, rest_for: 20s, cross_when_behind: 1}
size: {largest_slice: {share_of_order: 0.2, value: none}, volume_share: none}
data: {max_quote_age: 3s}
```

Ten minutes of trading at a pace of one minute are 10 slices. At slice `k`, `10 x k / 10` is due,
rounded down to the quantity step, here 1. The largest slice is 2, a fifth of the order.

| Trading time | Clock | Due | Filled | What happens |
|---|---|---|---|---|
| 0:00 | 11:26:00 | 1 | 0 | 1 rests at your own side; after 20 s without a fill it is sent again |
| 1:00 | 11:27:00 | 2 | 0 | 2 cross: nothing is filled, so the run is one slice behind |
| 3:59 | 11:29:59 | 4 | 3 | the resting order is taken back: the break is about to start |
| 4:00 | 13:00:00 | 5 | 3 | 2 cross: 1 from before the break and 1 of this slice, the largest slice |
| 9:00 | 13:05:00 | 10 | 9 | the 1 that is missing rests at your own side |

- **Which slice is due when:** one more of the 10 every minute of trading. The break is not trading
  time: at 13:00 slice 5 is due, so 5 of the 10. By the clock alone all 10 would be due.
- **What is made up for:** what a slice did not fill goes into the next order, at most the largest
  slice at once.
- **What is left:** after the ten minutes what is still missing crosses. From 13:09 the last order is
  due, and at 13:10 the run ends, 14 minutes of trading after the decision. What is not filled by
  then stays unfilled, and so does a rest below the smallest order of the venue.

An order of fewer lots than slices is not refused for that: each lot goes out when it is due. The
largest slice must still hold the smallest order of the venue, so with 0.2, as here, an order below
5 lots is refused (`EXEC_RULE_SLICE`).

Save the block as `try.yaml` and run an order by it (`save` asks for a terminal of your own). This
is a dry run; add `--live` to send:

```sh
vth exec profiles save try.yaml
vth exec run --account CONNECTOR:ACCOUNT --symbol SYMBOL --side buy --qty 10 \
  --execution-profile local/try
```

## Install

```sh
vth plugins install equitysi/twap
vth exec run --account fake:main --symbol BTCUSDT --side buy --qty 0.3 --algo twap \
  --window 2026-01-05T09:00:00Z/2026-01-05T09:30:00Z --interval 5m
```

`vth exec run` is a dry run unless you add `--live`.

2.0.0 needs a vth that knows contract revision 2 of an execution algorithm. A vth that knows only
revision 1 still shows 2.0.0 as an update, because the catalog does not say which contract a version
needs. It refuses 2.0.0 before anything is installed, and 1.0.1 stays and runs. A new install on such
a vth names the version:

```sh
vth plugins install equitysi/twap --version 1.0.1
```

## Limits

The algorithm looks at no volume and no price itself, and it cannot promise a full fill. By a profile
vth chooses the price from the book, and it holds an order to a share of the volume when the profile
says so. The plugin reaches no host, sends nothing itself and needs no credential: vth sends the child
orders through your account's connector.
