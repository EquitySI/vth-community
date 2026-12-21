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
  "1.0.0": |-
    Listed in the community catalog as a built-in entry. The profile itself ships with the vth core
    and changes with it; this entry has no profile.yaml of its own.
---

VN30 futures profile: the market profile vn_futures_vn30 that ships with the vth core (Spec 07). It is built
in: there is nothing to install, and the catalog lists it so that you can find it, read what it
assumes and pick it for a backtest.

What it sets:
- currency VND, time zone Asia/Ho_Chi_Minh, sessions 09:00-11:30, 13:00-14:45, Monday to Friday, 250 trading days a year;
- shorting allowed, leverage at most 5x;
- lot size 1, minimum order value 0, tick size 100000;
- taker fee 0.5 bps, maker fee 0.5 bps.

What it does not model (from the profile's own notes): initial and maintenance margin, daily settlement and the 7% price band; download the data scaled (one point is 100,000 VND) so a price is one contract in VND.

A profile is simulation rules only: it reaches no host, sends nothing and needs no credential.
`vth profiles show vn_futures_vn30` prints every field and `vth profiles calendar vn_futures_vn30` lists its
trading days between two dates. To change a value, write your own profile that extends this one;
a copy under the same market id would silently replace the built-in.
