---
kind: connector
title: "OKX sandbox"
summary: "OKX spot demo trading with test money. Every request is marked as demo trading."
tags: [vth-community, broker, demo, crypto, okx]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "0.1.0": "The first version: the connector `okx-sandbox` that came with vth, with the same id, requests and accounts."
---

OKX sandbox places spot orders in OKX demo trading, with test money, so you can try a strategy or an order
plan before a real account.

## What it connects

| Connector | System | Host |
|---|---|---|
| `okx-sandbox` | OKX demo trading, spot | `openapi.okx.com` |

OKX uses one host for demo and live trading. The header `x-simulated-trading: 1` selects demo trading: the
connector puts it on every request and stops a request without it before it is sent. It serves the
`SANDBOX` environment only.

## What it can and cannot do

- Reads balances, open orders, fills, the instrument list and the best bid and offer.
- Market and limit orders, buy and sell: good till cancelled, immediate or cancel, fill or kill. A day
  order is sent as good till cancelled, and the answer says so.
- Cancels an open order that this vth home sent.
- No margin, no futures, no options, no withdrawal and no transfer.
- No event stream: vth reads orders and fills when it needs them.

## Install

```sh
vth plugins install equitysi/okx-sandbox
```

An account you made with the connector of the same id that came with vth keeps working: its key, its cap
and its order log stay as they are.

## Add an account

1. In OKX, switch to Demo Trading and make a V5 API key there with Read and Trade. Keep the passphrase you
   set. A live key does not work.
2. Open Accounts, choose Add account and pick `okx-sandbox`. Enter the
   API key, API secret and passphrase, and the most that one order may be worth. vth sends no order
   without that cap.
3. Enable the account for orders. Until then vth reads it and sends no order.

The same in a terminal:

```sh
vth connectors add okx-sandbox --account demo --env sandbox
vth connectors auth okx-sandbox:demo
vth connectors enable okx-sandbox:demo --max-order-value 100 --caps-currency USDT
vth connectors submit okx-sandbox:demo --order order.json          # the plan; nothing is sent
vth connectors submit okx-sandbox:demo --order order.json --live   # one order with test money
```

## Hosts and what it sends

It sends requests to `openapi.okx.com` over https and to no other host. Any other address, a live
host included, is refused before a connection opens.

Each signed request carries the API key, the passphrase and a signature of the request, never the
secret. An order request has the symbol, side, type, size, price and your order id.

## Limits

- A size or a price that does not fit the instrument's lot or tick is refused before a request. It is never
  rounded.
- No real money was ever used with this connector, and it cannot use any.
