---
kind: execution-profile
title: "My execution profile"
summary: "vth-template-placeholder: one line that says how my execution profile works an order."
tags: [vth-community, execution-profile]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.0.0": "The first version."
---

vth-template-placeholder: say in two or three sentences how the profile works an order, and who it
is for.

An execution profile says how one order is worked. It is not a market profile, which describes the
fees, lots and hours of a market.

## Which orders it is for

vth-template-placeholder: name the market, its currency, its hours and the size of order that the
values are meant for. Say when not to use it.

![vth-template-placeholder: say what this picture shows](assets/example.webp)

## How it works an order

- vth-template-placeholder: one line for each rule that matters, as `vth exec profiles show` says
  it: the algorithm, the slices, the price, the latest end and what happens there.

vth-template-placeholder: take one order with numbers, such as 10 contracts decided at 09:05: say
what is due when, and what is left if nothing trades.

## What it does not do

- It knows no holidays. Without a fresh quote nothing is sent.
- With trading sessions, a run stays on the day of its decision. An order that is decided when no
  trading time is left is not worked on the next day.
- The values are a starting point, not advice.
- vth-template-placeholder: say what else it does not fit.

## Install

```sh
vth plugins install your-login/my-execution-profile
vth exec profiles show your-login/my-execution-profile
```

The second command says every rule in one sentence, and which rule is hard (a run never breaks it)
and which is an aim (a run follows it when the market allows).
