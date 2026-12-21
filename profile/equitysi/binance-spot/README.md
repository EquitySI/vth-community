---
kind: profile
title: "Binance spot profile"
summary: "Binance spot, USDT quote, 10 bps fees, long only, trading every day around the clock."
tags: [crypto, binance, spot]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "Binance spot profile cover: sessions, fees and limits of binance_spot"}
screenshots:
  - {file: assets/shot-1.webp, alt: "The Profiles page with binance_spot selected: its market, orders and costs"}
  - {file: assets/shot-2.webp, alt: "The rules of binance_spot scrolled to costs, shorting, leverage and what is not modelled"}
changelog:
  "1.0.0": |-
    Listed in the community catalog as a built-in entry. The profile itself ships with the vth core
    and changes with it; this entry has no profile.yaml of its own.
---

Binance spot profile: the market profile binance_spot that ships with the vth core (Spec 07). It is built
in: there is nothing to install, and the catalog lists it so that you can find it, read what it
assumes and pick it for a backtest.

What it sets:
- currency USDT, time zone UTC, sessions 00:00-24:00, every day, 365 trading days a year;
- shorting not allowed, leverage at most 1x;
- lot size 1e-05, minimum order value 5, tick size 0.01;
- taker fee 10 bps, maker fee 10 bps.

What it does not model (from the profile's own notes): a fee tier other than the default; check your own fees.

A profile is simulation rules only: it reaches no host, sends nothing and needs no credential.
`vth profiles show binance_spot` prints every field and `vth profiles calendar binance_spot` lists its
trading days between two dates. To change a value, write your own profile that extends this one;
a copy under the same market id would silently replace the built-in.
