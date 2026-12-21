---
kind: profile
title: "Binance perpetual profile"
summary: "Binance USDT-margined perpetuals: 5 and 2 bps fees, shorting allowed, a cautious 3x leverage cap."
tags: [crypto, binance, perpetual]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "Binance perpetual profile cover: sessions, fees and limits of binance_perp"}
screenshots:
  - {file: assets/shot-1.webp, alt: "The Profiles page with binance_perp selected: its market, orders and costs"}
  - {file: assets/shot-2.webp, alt: "The rules of binance_perp scrolled to costs, shorting, leverage and what is not modelled"}
changelog:
  "1.0.0": |-
    Listed in the community catalog as a built-in entry. The profile itself ships with the vth core
    and changes with it; this entry has no profile.yaml of its own.
---

Binance perpetual profile: the market profile binance_perp that ships with the vth core (Spec 07). It is built
in: there is nothing to install, and the catalog lists it so that you can find it, read what it
assumes and pick it for a backtest.

What it sets:
- currency USDT, time zone UTC, sessions 00:00-24:00, every day, 365 trading days a year;
- shorting allowed, leverage at most 3x;
- lot size 0.001, minimum order value 5, tick size 0.1;
- taker fee 5 bps, maker fee 2 bps.

What it does not model (from the profile's own notes): funding payments, margin calls, liquidation and mark-price gaps; the 3x leverage cap stands in for the margin requirement.

A profile is simulation rules only: it reaches no host, sends nothing and needs no credential.
`vth profiles show binance_perp` prints every field and `vth profiles calendar binance_perp` lists its
trading days between two dates. To change a value, write your own profile that extends this one;
a copy under the same market id would silently replace the built-in.
