---
kind: page
title: "VN30 futures summary"
summary: "VN30F1M against the VN30 index and the next contract: price, volume, basis, its z-score and the calendar spread. Read only."
tags: [vth-community, dashboard, chart, futures, vietnam]
license: MIT
support_url: https://github.com/kimnt93/vnf-summary-chart/issues
repository: https://github.com/kimnt93/vnf-summary-chart
former_names: [drawdown-chart, kimnt93-drawdown-chart]
cover: {file: assets/live.webp, alt: "The page while the market is open: six figures at the top, the candles of VN30F1M and four smaller charts"}
changelog:
  "2.0.0": "A new page under a new name: VN30F1M against the VN30 index and the next contract."
  "1.0.1": "The code is in src/. It works as before."
  "1.0.0": "The first version: closes and drawdown from the running peak of one symbol, through host API 1 (market.read)."
---

This page shows how VN30F1M, the front contract of the VN30 index futures, trades against the VN30 index and against the next contract, VN30F2M. It reads 1-minute bars that are on your computer and moves with every new one. It is for looking only: it knows no account and no order.

## What it shows

![The page while the market is open, over made-up bars: the state and the last bar, six figures, the candles of VN30F1M with their volume, and under them the basis, its z-score, the calendar spread and the volume against usual](assets/page.webp)

The bars in all pictures here are made up. The pictures are of the installed page in vth.

At the top, the figures of now:

- **Last price**: the close of the last VN30F1M bar, in index points, with its time.
- **Change**: the last price minus the last close of the session before. It is not the change against the exchange's reference price, which vth does not give.
- **Basis**: VN30F1M minus VN30, both at the same minute. The premium is the basis as a percentage of the index.
- **z-score**: how many standard deviations the basis is away from its mean over the last 20, 60, 120 or 240 bars of 1 minute.
- **Calendar spread**: VN30F2M minus VN30F1M, both at the same minute.
- **Volume today**: the contracts of VN30F1M since the opening. "1.4× usual" compares them with the mean of the last 5 to 20 sessions up to the same time of the day.

Under them, five charts on one time axis: the candles with their volume, the basis, the z-score, the calendar spread, and the volume of each bar beside its usual volume. A thin line stands at the lunch break and at each new session. A value is never filled in: when one of two symbols has no bar in a minute, that minute has no basis or no spread, and the chart says how many bars it used.

**The roll.** A contract ends on the third Thursday of its month. From the next session on, VN30F1M is another contract. A dashed line marks that day. The change starts again there, and so does the z-score, because it never mixes two contracts. Until it has enough bars it says how many it has:

![The panel of the z-score 12 minutes after a roll, over made-up bars: Collecting, 12 of 60 bars since the roll](assets/collecting.webp)

When something is missing, its place says so, with the command that brings it. The other charts keep working:

![The panel of the calendar spread without VN30F2M, with the command that installs the dataset](assets/missing.webp)

The state at the top left is one of these: live, stopped (no new bar for more than 3 minutes), closing auction, or closed.

## How to use it

1. Install the page and the dataset (see Install), then open the page from Plugins in vth.
2. Choose 1m, 5m, 15m or 1h at the top right. The figures do not change with it, only the bars that are drawn: the last 2, 6 or 12 sessions, or all.
3. Choose the window of the z-score, 20, 60, 120 or 240 bars, in its panel. Both choices stay in the address.
4. Point at a chart to read a bar: all five charts show the same one. With the keyboard, move to a chart with Tab and use the arrow keys, Page Up, Page Down, Home and End. Escape ends it. On a touch screen, hold a finger on the chart.
5. If vth refuses a read, the page says why. Press Retry to read again. What was drawn stays.

## Install

```sh
vth plugins install kimnt93/vnf-summary-chart
```

The page needs the 1-minute bars of VN30F1M, VN30F2M and VN30 from DNSE. One recipe brings all three:

```sh
vth plugins install equitysi/vn30-basis-1m
```

New bars come only while the dataset is followed:

```sh
vth data follow vn30-basis-1m
```

If the page was open before you installed the dataset, press Reload.

## What it reads and sends

It reads through vth only (host API 1, permission `market.read`): the list of datasets, and the 1-minute bars of VN30F1M, VN30F2M and VN30 from the datasets of the source `dnse`, or of a recipe that joins several markets (`composite` in vth, as `vn30-basis-1m` is). It opens no address and sends nothing: its manifest names no host, so vth lets nothing out of the page.

## Limits

- No bid, ask or depth: vth gives a page none today.
- "Now" is the last closed minute. vth sends no bar that is still being made.
- The page cannot see whether a dataset is followed, and it cannot start that. It shows the command.
- A holiday looks the same as a day without data: the page then says "No bars today" and shows the last session.
- The day of the roll comes from the calendar rule above. No bar says which contract it is of.
- All times are Vietnam time. There is no size of one day.

Formerly `kimnt93/drawdown-chart`, a drawdown chart. If you installed it, remove it first: `vth plugins remove kimnt93/drawdown-chart`.
