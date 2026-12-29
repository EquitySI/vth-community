---
kind: profile
title: "HOSE stocks profile"
summary: "Ho Chi Minh Stock Exchange stocks and ETFs: VND, board lot 100, long only, 09:00-11:30 and 13:00-14:45."
tags: [vietnam, stocks, hose]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "HOSE stocks profile cover: sessions, fees and limits of vn_stock_hose"}
screenshots:
  - {file: assets/shot-1.webp, alt: "The Profiles page with vn_stock_hose selected: its market, orders and costs"}
  - {file: assets/shot-2.webp, alt: "The rules of vn_stock_hose scrolled to costs, shorting, leverage and what is not modelled"}
changelog:
  "1.1.0": |-
    The profile is a file of this entry now, and vth installs it from the catalog. Every value is the
    one that the vth core ships, so its hash stays the same and a backtest gives the same result.
  "1.0.0": |-
    Listed in the community catalog as a built-in entry. The profile itself ships with the vth core
    and changes with it; this entry has no profile.yaml of its own.
---

HOSE stocks profile: the market profile vn_stock_hose in vth (Spec 07).
Install it from the catalog, then pick it for a backtest:

```sh
vth plugins install equitysi/vn-stock-hose
```

The file goes to your profiles folder as `vn_stock_hose.yaml`. Its values are those of the profile that the vth core
ships under the same id, so installing it changes no result.

What it sets:
- currency VND, time zone Asia/Ho_Chi_Minh, sessions 09:00-11:30, 13:00-14:45, Monday to Friday, 250 trading days a year;
- shorting not allowed, leverage at most 1x;
- lot size 100, minimum order value 0, tick size 10;
- taker fee 15 bps, maker fee 15 bps.

What it does not model (from the profile's own notes): T+2 settlement, the 0.1% tax on sales, the 7% daily price band and margin; the fees are the broker commission only.

A profile is simulation rules only: it reaches no host, sends nothing and needs no credential.
`vth profiles show vn_stock_hose` prints every field and `vth profiles calendar vn_stock_hose` lists its
trading days between two dates. To change a value, write your own profile that extends this one
under another market id; vth does not write over a file that you changed.
