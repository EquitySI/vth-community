---
kind: dataset
title: "Demo dataset"
summary: "A demo data source: made-up daily bars computed on your machine from each symbol's name; no download, no host."
tags: [vth-community, data, demo]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "0.1.1": "The code moved to `src/`; it works as before."
  "0.1.0": "The first version."
---

Demo dataset is an example of a dataset entry that is a Python data source, id
`equitysi-demo-dataset`.

Ask it for any symbol and a date range on the `spot` market at the `1d` interval, and it returns
daily bars computed on your machine: a path derived from the symbol's name, the same on every
machine and every run. The bars are made up. Never trade or backtest a decision on them.

Hosts and what it sends: none. Its manifest names `data.demo.invalid` because a dataset package
names at least one host; that name is reserved and never resolves, and no code asks for it.

To build a real source, start from the dataset template (`make new TYPE=dataset`). A dataset that
a built-in source can download needs no code at all: the template's `docs/RECIPE.md` shows the
recipe form.
