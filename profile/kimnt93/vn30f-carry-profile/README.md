---
kind: profile
title: "VN30 index futures, carry"
summary: "VN30 index futures for positions held overnight and past expiry: margin, a fee per contract, rolled at expiry."
tags: [vth-community, future, vietnam, vn30]
license: MIT
support_url: https://github.com/kimnt93/vn30f-carry-profile/issues
repository: https://github.com/kimnt93/vn30f-carry-profile
former_names: [vn30f-profile, kimnt93-vn30f-profile]
changelog:
  "1.0.2": "The code is in src/, and the plugin has a new name. It works as before."
  "1.0.0": "The first version."
---

This market profile, `kimnt93_vn30f_profile`, gives vth the trading rules of the VN30 index futures for a strategy that holds its position overnight and past the end of a contract. It is for backtests of such strategies.

## The market it describes

The futures on the VN30 index (VN30F1M, VN30F2M, VN30F1Q and VN30F2Q) on the derivatives market of the Hanoi Stock Exchange. Prices are index points and money is VND. Trading runs from 08:45 to 11:30 and from 13:00 to 14:45, Vietnam time, Monday to Friday, on 250 days a year.

![The installed profile in vth, on the page Profiles: the row of kimnt93_vn30f_profile and its rules beside it](assets/profile.webp)

## The rules it sets

- **Contract**: one index point is worth 100,000 VND (`contract_multiplier`).
- **Tick and lot**: prices move by 0.1 point, and an order is a whole number of contracts.
- **Short positions**: allowed.
- **Margin**: 17% of the contract value to open a position, 13.6% to keep it.
- **Fee**: 23,000 VND for each contract and each side, for the broker, the exchange and the clearing house together. The page Profiles shows 0 bps, because this fee is not a percentage.
- **Expiry**: a position that is still open rolls to the next contract.

The margin and the fee are example values, not a broker's schedule. Compare them with your broker's figures before you rely on a backtest.

## Use it in a backtest

A futures profile runs in a book: a backtest of one or two legs on daily bars. `vth backtest -a` with `-p` does not take one yet. Save this as `book.yaml`, with your own strategy, dataset and dates:

```yaml
book:
  currency: VND
  initial_cash: 1000000000
  interval: 1d
  start: 2024-06-03
  end: 2025-12-31
  legs:
    - id: vn30f
      profile: kimnt93_vn30f_profile
      dataset: my_vn30f_bars
      alpha: my_strategy
      weight: 1.0
```

```sh
vth backtest --book book.yaml
```

The dataset holds daily bars in index points and a column `contract`, the contract each bar belongs to. vth finds the expiries with it. A download of vth has no such column yet, so you add it yourself.

## Install

```sh
vth plugins install kimnt93/vn30f-carry-profile
```

It needs nothing else to install; a backtest needs your own strategy and dataset. It holds no code, reaches no host and sends nothing.

## Limits

- Today its rules are the same as those of `equitysi/vn30f-profile`; only the id `kimnt93_vn30f_profile` differs. vth has no field for a cost of holding a position overnight, so none is charged.
- Not modelled: the daily price band, and the opening and closing auctions.
- No position is closed by force when its margin is too low.
- Public holidays are not in the calendar.
- vth also has a built-in profile of this market, `vn_futures_vn30`. It treats a contract as a simple spot market. This one uses the fields vth has for futures: the multiplier, the margin and the expiry.

Formerly `kimnt93/vn30f-profile`. If you installed it under that name, remove it first: `vth plugins remove kimnt93/vn30f-profile`.
