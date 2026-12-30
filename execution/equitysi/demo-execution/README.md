---
kind: execution
title: "Demo execution"
summary: "A demo execution algorithm: half of the parent order at the start of the window, the rest at its midpoint."
tags: [vth-community, execution, demo]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "0.1.0": "The first version."
  "0.1.1": "The code is in src/. An order whose quantity is not a multiple of the step is refused."
---

Demo execution is an example of an execution entry: a Python package with one execution
algorithm, `equitysi-demo-execution`.

Given a parent order and a time window, it sends two market children: half of the quantity,
rounded down to the lot step, at the start of the window, and the rest at its midpoint. It takes
no options and refuses a parent with a limit price.

The algorithm only decides; the runtime of vth sends the children through the account's
connector. It reads no clock, opens no connection and reaches no host, and it sends nothing.

To build a real algorithm, start from the execution template (`make new TYPE=execution`), and
look first at the built-ins (`market`, `limit`) and at the algorithms that are plugins in
`execution/equitysi`: `best-bid-ask`, `twap`, `vwap` and `iceberg`.
