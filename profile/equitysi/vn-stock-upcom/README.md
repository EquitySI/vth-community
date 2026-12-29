---
kind: profile
title: "UPCOM stocks profile"
summary: "UPCOM stocks: VND, board lot 100, long only, sessions to 15:00, 20 bps fees; liquidity is thin."
tags: [vietnam, stocks, upcom]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "UPCOM stocks profile cover: sessions, fees and limits of vn_stock_upcom"}
screenshots:
  - {file: assets/shot-1.webp, alt: "The Profiles page with vn_stock_upcom selected: its market, orders and costs"}
  - {file: assets/shot-2.webp, alt: "The rules of vn_stock_upcom scrolled to costs, shorting, leverage and what is not modelled"}
changelog:
  "1.1.0": |-
    The profile is a file of this entry now, and vth installs it from the catalog. Every value is the
    one that the vth core ships, so its hash stays the same and a backtest gives the same result.
  "1.0.0": |-
    Listed in the community catalog as a built-in entry. The profile itself ships with the vth core
    and changes with it; this entry has no profile.yaml of its own.
---

UPCOM stocks profile: the market profile vn_stock_upcom in vth (Spec 07).
Install it from the catalog, then pick it for a backtest:

```sh
vth plugins install equitysi/vn-stock-upcom
```

The file goes to your profiles folder as `vn_stock_upcom.yaml`. Its values are those of the profile that the vth core
ships under the same id, so installing it changes no result.

What it sets:
- currency VND, time zone Asia/Ho_Chi_Minh, sessions 09:00-11:30, 13:00-15:00, Monday to Friday, 250 trading days a year;
- shorting not allowed, leverage at most 1x;
- lot size 100, minimum order value 0, tick size 100;
- taker fee 20 bps, maker fee 20 bps.

What it does not model (from the profile's own notes): T+2 settlement, the 0.1% sales tax, the 15% price band and margin; raise the backtest's slippage, as UPCOM liquidity is thin.

A profile is simulation rules only: it reaches no host, sends nothing and needs no credential.
`vth profiles show vn_stock_upcom` prints every field and `vth profiles calendar vn_stock_upcom` lists its
trading days between two dates. To change a value, write your own profile that extends this one
under another market id; vth does not write over a file that you changed.
