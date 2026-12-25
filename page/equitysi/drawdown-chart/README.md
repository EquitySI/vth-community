---
kind: page
title: "Drawdown chart"
summary: "A dashboard chart of one symbol: its closes, the drawdown from the running peak, the deepest drawdown and the bars since the peak."
tags: [vth-community, dashboard, chart, risk]
license: MIT
support_url: https://github.com/EquitySI/drawdown-chart/issues
repository: https://github.com/EquitySI/drawdown-chart
former_names: [equitysi-drawdown-chart]
changelog:
  "1.0.2": "The repository has a new name. It works as before."
  "1.0.1": "The code is in src/. It works as before."
  "1.0.0": "The first version: closes and drawdown from the running peak of one symbol, through host API 1 (market.read)."
---

Drawdown chart shows one symbol of a dataset on your computer: its closes and, under them, how far each close sits below the highest close before it. It is for anyone who wants to see how deep a symbol fell and how long it has been below its peak.

## What it shows

![The page in vth over made-up daily bars: the dataset and the symbol at the top, four figures, the line of the closes and under it the red area of the drawdown](assets/page.webp)

The bars in the picture are made up. The picture is of the installed page in vth.

- **Last close**: the close of the last bar.
- **Drawdown now**: how far the last close is below the highest close so far, as a percentage.
- **Deepest drawdown**: the largest fall from a peak in the bars shown.
- **Bars since the peak**: how many bars ago the highest close was.
- **The line** draws the closes, up to the last 500 bars.
- **The red area** under it draws the drawdown of each bar: at the top edge on a new high, below it everywhere else.

## How to use it

1. Open the page from Plugins in vth. It starts with your first dataset and its first symbol.
2. Choose another dataset at the top. The list of symbols follows it.
3. Choose a symbol. The line beside it says which symbol is drawn, and from how many bars.

## Install

```sh
vth plugins install equitysi/drawdown-chart
```

It needs one dataset on your computer. Without one, the page says "No dataset yet". `vth data download` brings one.

## What it reads and sends

It reads through vth only (host API 1, permission `market.read`): the list of datasets, and the bars of the symbol you choose. It opens no address and sends nothing: its manifest names no host, so vth lets nothing out of the page.

## Limits

- The peak is the highest close of the bars shown. A higher close before the last 500 bars does not count.
- It uses closes only, so a fall inside a bar does not show.
- The charts have no scale and no dates. The four figures give the numbers.
- In a wide and low window the line is drawn narrower than the red area, so the two do not line up. A higher window lines them up.
- It does not follow new bars by itself. Choose the symbol again or press Reload.

Formerly `equitysi-drawdown-chart`.
