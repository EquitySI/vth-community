---
kind: execution
title: "Iceberg"
summary: "The iceberg execution algorithm: a fixed visible clip at the parent limit, one per window interval, remainder on the last clip."
tags: [execution, iceberg, algorithm]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "Iceberg cover: the algorithm slices a parent order into visible clips"}
changelog:
  "0.2.0": |-
    The iceberg algorithm of vector-trading-exec 0.1.0, re-released as the package
    equitysi.iceberg with one entry point named iceberg. The algorithm is unchanged: its name,
    version, options, plan and decisions are those of 0.1.0, so a journal that names iceberg
    still matches. Do not install it beside vector-trading-exec: both register iceberg.
---

Iceberg is the package equitysi.iceberg: one execution algorithm for vth's execution seam, found
by the core through one entry point, `iceberg`.

Given a parent order with a limit price, iceberg shows a fixed visible clip (`clip_qty`) at the
parent limit, one clip per window interval, and puts the remainder on the last clip. Each clip is
LIMIT, GTC; the runtime cancels the unfilled tip before the next clip and at the end of the
window. The number of clips must fit the window, or the order is refused with `EXEC_PARAM`.

An algorithm is a pure scheduler over the core's models: it reaches no host, sends nothing, needs
no credential and reads no clock of its own. The core lints its code before loading it. It slices
an order; it is not a strategy, a signal or an alpha.

The core already has market and limit, and best-bid-ask, twap and vwap are plugins of the same
owner: prefer them when they fit.

How it was proven: the algorithm's tests run it on the core's scripted market and fake clock,
offline. No live run has been made.
