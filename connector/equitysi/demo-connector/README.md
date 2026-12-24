---
kind: connector
title: "Demo connector"
summary: "A demo broker connector: an in-memory venue that keeps a fake account, places no real order and reaches no host."
tags: [vth-community, broker, demo]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "0.1.1": "The code moved to `src/`; it works as before."
  "0.1.0": "The first version."
---

Demo connector is an example of a connector entry: a Python package that vth installs and lists
as a broker connector, id `equitysi-demo-connector`.

It is the core's in-memory fake venue under its own id. An account you add with it lives in
memory: orders fill at the price they are given, balances and fills change only in memory, and
no order leaves your machine. Nothing it does reaches a market.

Hosts and what it sends: none. Its manifest names `broker.demo.invalid` because a connector names
at least one host; that name is reserved and never resolves, and no code asks for it.

To build a real connector, start from the connector template (`make new TYPE=connector`), not
from this entry: the template's guides say how to move from the fake venue to a real one.
