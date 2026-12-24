# Writing a market profile

`profile.yaml` holds one market's rules under `profile`, the setup object of the core's
`MarketProfile`:

| Field | Means |
|---|---|
| `market_id` | the profile's id, `[a-z0-9_]`, not a built-in one |
| `kind` | `spot`, `stock` or `future` |
| `currency`, `timezone` | the quote currency and the market's time zone |
| `trading_sessions`, `weekmask`, `trading_days_per_year` | when it trades |
| `lot_size`, `min_notional`, `tick_size` | the order grid |
| `taker_fee_bps`, `maker_fee_bps` | the fees |
| `allow_short`, `max_leverage` | what a position may be |

A `stock` profile adds `settlement_days` and `sell_tax_bps`; a `future` adds
`contract_multiplier`, `initial_margin_pct`, `maintenance_margin_pct`, `fee_per_contract` and
`at_expiry`. `vth profiles validate <market_id>` checks the file as the core loads it.

Beside `profile`, the file has `schema: vth.profile.v2` and `version`, and nothing else. The
description and the change log are in `README.md`.
