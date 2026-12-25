---
kind: page
title: "Trading stats"
summary: "One table per dataset: each symbol's last close, change, low, high, place in the range and average volume over 20, 60 or 250 bars."
tags: [vth-community, dashboard, table, market]
license: MIT
support_url: https://github.com/kimnt93/trading-stats/issues
repository: https://github.com/kimnt93/trading-stats
former_names: [period-stats, kimnt93-period-stats]
changelog:
  "1.0.2": "The plugin has a new name. It works as before."
  "1.0.1": "The code is in src/. It works as before."
  "1.0.0": "The first version: per-symbol stats of one dataset over the last 20, 60 or 250 bars, through host API 1 (market.read)."
---

Trading stats is one table for one dataset on your computer, with a row for each symbol over its last 20, 60 or 250 bars. It reads market bars, not a person's trades or profit: it knows no account and no order.

## What it shows

![The page in vth over made-up daily bars: the dataset and the number of bars at the top, and one row for each symbol with its last close, change, low, high, a bar for the place in the range and the average volume](assets/page.webp)

The bars in the picture are made up. The picture is of the installed page in vth.

One row for each symbol of the dataset, over the last 20, 60 or 250 bars:

- **Last**: the close of the last bar.
- **Change**: from the first close of the period to the last, with an arrow and a sign, so that colour is never the only signal.
- **Low** and **High**: the lowest low and the highest high of the period.
- **Where in the range**: a mark between the low, at the left, and the high, at the right, for the last close.
- **Avg volume**: the mean volume of a bar in the period.

## How to use it

1. Open the page from Plugins in vth. It starts with your first dataset and 60 bars.
2. Choose another dataset at the top.
3. Choose 20, 60 or 250 bars. The line beside it says how many symbols the table has.

## Install

```sh
vth plugins install kimnt93/trading-stats
```

It needs one dataset on your computer. Without one, the page says "No dataset yet". `vth data download` brings one.

## What it reads and sends

It reads through vth only (host API 1, permission `market.read`): the list of datasets, and the last bars of the dataset you choose. It opens no address and sends nothing: its manifest names no host, so vth lets nothing out of the page.

## Limits

- The period is a number of bars, not of days: 60 bars of a dataset of 1 hour are 60 hours of trading.
- The rows are sorted by symbol. The table has no search and no other order.
- It does not follow new bars by itself. Choose the dataset again or press Reload.

Formerly `kimnt93/period-stats`. If you installed it under that name, remove it first: `vth plugins remove kimnt93/period-stats`.
