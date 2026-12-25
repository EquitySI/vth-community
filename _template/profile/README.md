---
kind: profile
title: "My profile"
summary: "vth-template-placeholder: one line that says what my profile does (140 characters at most)."
tags: [vth-community, spot]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.0.0": "The first version."
---

vth-template-placeholder: say in two or three sentences what the profile does and who it is for.

## The market it describes

vth-template-placeholder: name the market, its currency and its trading hours.

![vth-template-placeholder: say what this picture shows](assets/example.webp)

## The rules it sets

- vth-template-placeholder: one line for each rule: lot, tick, fees, leverage, short selling.

## Use it in a backtest

The strategies and datasets below come from `vth examples generate`. Keep the part of your profile's kind and delete the other.

A `spot` profile:

```sh
vth backtest -a demo_momentum -d example_sim -p your_login_my_profile
```

A `future` profile runs in a book, because `vth backtest -a` with `-p` takes `spot` profiles only. Save this as `book.yaml`, in the currency of your profile:

```yaml
book:
  currency: USD
  initial_cash: 1000000
  interval: 1d
  start: 2022-01-03
  end: 2024-12-30
  legs:
    - id: future
      profile: your_login_my_profile
      dataset: example_fut
      alpha: demo_trend
      weight: 1.0
```

```sh
vth backtest --book book.yaml
```

The dataset of a futures profile holds daily bars and a column `contract`, the contract each bar belongs to.

## Install

```sh
vth plugins install your-login/my-profile
```

## Limits

vth-template-placeholder: say what the profile does not model.
