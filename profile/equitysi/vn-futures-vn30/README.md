---
kind: profile
title: "VN30 futures profile"
summary: "VN30 index futures: VND per contract, shorting allowed, a rough 5x leverage stand-in for margin."
tags: [vietnam, futures, vn30]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "VN30 futures profile cover: sessions, fees and limits of vn_futures_vn30"}
screenshots:
  - {file: assets/shot-1.webp, alt: "The Profiles page with vn_futures_vn30 selected: its market, orders and costs"}
  - {file: assets/shot-2.webp, alt: "The rules of vn_futures_vn30 scrolled to costs, shorting, leverage and what is not modelled"}
changelog:
  "1.1.0": |-
    The profile is a file of this entry now, and vth installs it from the catalog. Every value is the
    one that the vth core ships, so its hash stays the same and a backtest gives the same result.
  "1.0.0": |-
    Listed in the community catalog as a built-in entry. The profile itself ships with the vth core
    and changes with it; this entry has no profile.yaml of its own.
---

VN30 futures profile: the market profile vn_futures_vn30 in vth (Spec 07).
Install it from the catalog, then pick it for a backtest:

```sh
vth plugins install equitysi/vn-futures-vn30
```

The file goes to your profiles folder as `vn_futures_vn30.yaml`. Its values are those of the profile that the vth core
ships under the same id, so installing it changes no result.

What it sets:
- currency VND, time zone Asia/Ho_Chi_Minh, sessions 09:00-11:30, 13:00-14:45, Monday to Friday, 250 trading days a year;
- shorting allowed, leverage at most 5x;
- lot size 1, minimum order value 0, tick size 100000;
- taker fee 0.5 bps, maker fee 0.5 bps.

What it does not model (from the profile's own notes): initial and maintenance margin, daily settlement and the 7% price band; download the data scaled (one point is 100,000 VND) so a price is one contract in VND.

The exchange opens this market 15 minutes before the stock market, at 08:45. This profile counts the session from
09:00, so `vth data validate` with this profile warns that a bar of the first 15 minutes is outside the session. A
backtest still uses the bar.

A profile is simulation rules only: it reaches no host, sends nothing and needs no credential.
`vth profiles show vn_futures_vn30` prints every field and `vth profiles calendar vn_futures_vn30` lists its
trading days between two dates. To change a value, write your own profile that extends this one
under another market id; vth does not write over a file that you changed.
