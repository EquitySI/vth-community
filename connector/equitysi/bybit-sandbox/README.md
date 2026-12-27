---
kind: connector
title: "Bybit sandbox"
summary: "Bybit spot demo trading with test money, on Bybit's own demo host."
tags: [vth-community, broker, demo, crypto, bybit]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "0.1.0": "The first version: the connector `bybit-sandbox` that came with vth, with the same id, requests and accounts."
---

Bybit sandbox places spot orders in Bybit demo trading, with test money, so you can try a strategy or an
order plan before a real account.

## What it connects

| Connector | System | Host |
|---|---|---|
| `bybit-sandbox` | Bybit demo trading, spot, unified account | `api-demo.bybit.com` |

It serves the `SANDBOX` environment only. It cannot use a live account, and Bybit's testnet is another
system that it does not use.

## What it can and cannot do

- Reads balances, open orders, fills, the instrument list and the best bid and offer.
- Market and limit orders, buy and sell: good till cancelled, immediate or cancel, fill or kill. A day
  order is sent as good till cancelled, and the answer says so.
- Cancels an open order that this vth home sent.
- No margin, no futures, no options, no withdrawal and no transfer.
- No event stream: vth reads orders and fills when it needs them.

## Install

```sh
vth plugins install equitysi/bybit-sandbox
```

An account you made with the connector of the same id that came with vth keeps working: its key, its cap
and its order log stay as they are.

## Add an account

1. Log in to Bybit, switch to Demo Trading, then make a key from the avatar menu, API, with Read and Orders.
   A mainnet key and a testnet key do not work.
2. Open Accounts, choose Add account and pick `bybit-sandbox`. Enter the
   API key and API secret, and the most that one order may be worth. vth sends no order
   without that cap.
3. Enable the account for orders. Until then vth reads it and sends no order.

The same in a terminal:

```sh
vth connectors add bybit-sandbox --account demo --env sandbox
vth connectors auth bybit-sandbox:demo
vth connectors enable bybit-sandbox:demo --max-order-value 100 --caps-currency USDT
vth connectors submit bybit-sandbox:demo --order order.json          # the plan; nothing is sent
vth connectors submit bybit-sandbox:demo --order order.json --live   # one order with test money
```

## Hosts and what it sends

It sends requests to `api-demo.bybit.com` over https and to no other host. Any other address, a live
host included, is refused before a connection opens.

Each signed request carries the API key and a signature of the request, never the secret. An order
request has the symbol, side, type, size, price and your order id.

## Limits

- A size or a price that does not fit the instrument's step or tick is refused before a request. It is never
  rounded.
- No real money was ever used with this connector, and it cannot use any.
