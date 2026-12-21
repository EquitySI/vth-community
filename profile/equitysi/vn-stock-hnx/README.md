---
kind: profile
title: "HNX stocks profile"
summary: "Hanoi Stock Exchange stocks: VND, board lot 100, long only, 09:00-11:30 and 13:00-14:45 sessions."
tags: [vietnam, stocks, hnx]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "HNX stocks profile cover: sessions, fees and limits of vn_stock_hnx"}
screenshots:
  - {file: assets/shot-1.webp, alt: "The Profiles page with vn_stock_hnx selected: its market, orders and costs"}
  - {file: assets/shot-2.webp, alt: "The rules of vn_stock_hnx scrolled to costs, shorting, leverage and what is not modelled"}
changelog:
  "1.0.0": |-
    Listed in the community catalog as a built-in entry. The profile itself ships with the vth core
    and changes with it; this entry has no profile.yaml of its own.
---

HNX stocks profile: the market profile vn_stock_hnx that ships with the vth core (Spec 07). It is built
in: there is nothing to install, and the catalog lists it so that you can find it, read what it
assumes and pick it for a backtest.

What it sets:
- currency VND, time zone Asia/Ho_Chi_Minh, sessions 09:00-11:30, 13:00-14:45, Monday to Friday, 250 trading days a year;
- shorting not allowed, leverage at most 1x;
- lot size 100, minimum order value 0, tick size 100;
- taker fee 15 bps, maker fee 15 bps.

What it does not model (from the profile's own notes): T+2 settlement, the 0.1% sales tax, the 10% price band and margin; the fees are the broker commission only.

A profile is simulation rules only: it reaches no host, sends nothing and needs no credential.
`vth profiles show vn_stock_hnx` prints every field and `vth profiles calendar vn_stock_hnx` lists its
trading days between two dates. To change a value, write your own profile that extends this one;
a copy under the same market id would silently replace the built-in.
