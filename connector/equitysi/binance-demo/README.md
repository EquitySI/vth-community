---
kind: connector
title: "Binance demo"
summary: "Binance spot with test money: Demo Trading (binance-demo) and the Spot Testnet (binance-sandbox)."
tags: [vth-community, broker, demo, crypto, binance]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "0.1.0": "The first version: the connectors `binance-demo` and `binance-sandbox` that came with vth, with the same ids, requests and accounts."
---

Binance demo places spot orders with test money, so you can try a strategy or an order plan before a real
account. It gives two connectors, because Binance has two test systems, each with its own keys:

## What it connects

| Connector | System | Host |
|---|---|---|
| `binance-demo` | Binance Demo Trading, spot | `demo-api.binance.com` |
| `binance-sandbox` | Binance Spot Testnet | `testnet.binance.vision` |

Both serve the `SANDBOX` environment only. Neither can use a live account.

## What it can and cannot do

- Reads balances, open orders, fills, the instrument list and the best bid and offer.
- Market and limit orders, buy and sell: good till cancelled, immediate or cancel, fill or kill. A day
  order is sent as good till cancelled, and the answer says so.
- Cancels an open order that this vth home sent.
- No margin, no futures, no withdrawal and no transfer.
- No event stream: vth reads orders and fills when it needs them.

## Install

```sh
vth plugins install equitysi/binance-demo
```

An account you made with the connector of the same id that came with vth keeps working: its key, its cap
and its order log stay as they are.

## Add an account

1. Make a key with reading and Spot trading. For `binance-demo` use the
   [Demo Trading API page](https://demo.binance.com/en/my/settings/api-management); for `binance-sandbox` use
   [testnet.binance.vision](https://testnet.binance.vision). A key of one system does not work with the
   other: sign-in fails with `-2015`.
2. Open Accounts, choose Add account and pick `binance-demo` or `binance-sandbox`. Enter the
   API key and API secret, and the most that one order may be worth. vth sends no order
   without that cap.

The same in a terminal:

```sh
vth connectors add binance-demo --account demo --env sandbox
vth connectors auth binance-demo:demo
vth connectors enable binance-demo:demo --max-order-value 100 --caps-currency USDT
vth connectors submit binance-demo:demo --order order.json          # the plan; nothing is sent
vth connectors submit binance-demo:demo --order order.json --live   # one order with test money
```

## Hosts and what it sends

It sends requests to `demo-api.binance.com` and `testnet.binance.vision` over https and to no other host. Any other address, a live
host included, is refused before a connection opens.

Each signed request carries the API key in a header and a signature of the request, never the secret. An
order request has the symbol, side, type, size, price and your order id.

## Limits

- A size or a price that does not fit the symbol's step or tick is refused before a request. It is never
  rounded.
- The testnet is reset from time to time, open orders included.
- No real money was ever used with this connector, and it cannot use any.
