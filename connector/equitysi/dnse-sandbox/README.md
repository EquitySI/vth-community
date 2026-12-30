---
kind: connector
title: "DNSE sandbox"
summary: "Vietnamese shares (HOSE, HNX, UPCoM) in DNSE's sandbox, with test money and a one-time code."
tags: [vth-community, broker, demo, vietnam, dnse]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
former_names: [dnse, equitysi-dnse]
changelog:
  "2.0.5": |-
    - A finished order of DNSE's sandbox is read once and not again at every read, also when DNSE gives no price
      of its fill: 2 minutes after its last change it costs no request in the same vth process. The price and
      the fee stay unknown. When DNSE names a price later, the order is read again.
    - The error about the missing list of shares says that a limit order works for any stock with price step
      100 VND and lot 100.
    - No new request is sent to DNSE.
  "2.0.4": |-
    A stock order on DNSE's sandbox works again with a vth that ships no market profile. Without market data
    the price step is 100 VND and the lot 100 shares, as before. No request changes.
  "2.0.3": |-
    - An order at DNSE is the one you sent only when its number, symbol, side, size and price fit and DNSE
      created it at most 5 minutes before or after you sent it: DNSE may give a number again on another
      day. Any other order is shown under DNSE's number, such as dnse-1001, and vth sends no cancel for it.
      A vth that does not give the send time leaves the time out.
    - vth can now ask before it sends whether an order or a cancel would be refused. A vth that asks does
      not store a refused one as sent, and its order plan says the refusal.
    - When DNSE cannot be reached, a sign-in, a read and an order plan say that they ordered nothing and
      that you can try again. Only an order or a cancel that was sent says that its outcome is unknown.
    - An order that got no answer is looked for among the orders that DNSE created up to 5 minutes after
      it was sent.
    - When DNSE does not send the cash or the debt of an account, reading the account is an error that
      names the field. It showed zero before.
    - The fills are read only when DNSE's two answers about an order describe the same one: the same number,
      symbol, side, size and price, and the same creation time to the second. Else reading them is an error
      that says to read again, and nothing is stored.
    - Fills that have a price are read once when their order finished more than 2 minutes ago, and not again
      at every read. DNSE's sandbox gives no price, so its fills are still read each time.
    - A list of more than 100 orders is read to its end.
    - A page of fills is complete up to its cursor. While the fills of a finished order are not all there,
      the page ends before that order for up to 2 minutes, then it goes on. It names the order under the
      new key `incomplete`.
    - This page now says what DNSE's sandbox really answers: its list has orders of earlier days too, and a
      fill has no price and no fee. The tests use answers of that form.
    - No new request is sent to DNSE.
  "2.0.2": "An order is cancelled, and a fill is shown under your order id, only when the order at DNSE is the one you sent: the same symbol, side, size and price."
  "2.0.1": "An order that is marked reduce-only is refused before anything is sent, because DNSE has no such order."
  "2.0.0": "The connector `dnse-sandbox` that came with vth, with the same id, requests and accounts. It places orders in the DNSE sandbox."
  "1.0.0": "The first version: a connector with another id that only read."
---

DNSE sandbox places orders for Vietnamese shares in DNSE's sandbox, with test money, so you can try a
strategy or an order plan before a real account.

## What it connects

| Connector | System | Host |
|---|---|---|
| `dnse-sandbox` | DNSE OpenAPI sandbox: HOSE, HNX and UPCoM shares | `sb-openapi.dnse.com.vn` |

It serves the `SANDBOX` environment only. It cannot use a live account.

## What it can and cannot do

- Reads balances, positions, open orders, fills, the instrument list and the best bid and offer.
- Limit orders for the day, buy and sell, in lots of 100 shares.
- Cancels an open order that this vth home sent, while the order at DNSE still has its symbol, side,
  size and price.
- No market order: DNSE's market orders do not mean what vth's do.
- No reduce-only order: DNSE has none, so vth refuses it before a request.
- No derivatives, no odd lots, no withdrawal and no transfer.
- No event stream: vth reads orders and fills when it needs them.

## Install

```sh
vth plugins install equitysi/dnse-sandbox
```

An account you made with the connector of the same id that came with vth keeps working: its key, its cap
and its order log stay as they are.

## Add an account

1. Make a key for the [DNSE sandbox](https://developers.dnse.com.vn/docs/guide/sandbox/).
2. Open Accounts, choose Add account and pick `dnse-sandbox`. Enter the
   API key and API secret, and the most that one order may be worth. vth sends no order
   without that cap.
3. Choose the kind of one-time code, then type the code. The sandbox sends no email: its guide gives the code.

The same in a terminal:

```sh
vth connectors add dnse-sandbox --account demo --env sandbox
vth connectors auth dnse-sandbox:demo
vth connectors enable dnse-sandbox:demo --max-order-value 20000000 --caps-currency VND
vth connectors submit dnse-sandbox:demo --order order.json          # the plan; nothing is sent
vth connectors submit dnse-sandbox:demo --order order.json --live   # one order with test money
```

## Hosts and what it sends

It sends requests to `sb-openapi.dnse.com.vn` over https and to no other host. Any other address, a live
host included, is refused before a connection opens.

Each request carries the API key and a signature of the request, never the secret. Sign-in sends the
one-time code; DNSE answers with a trading token for 8 hours, which goes with each order and cancel. An
order request has the symbol, side, size, price and account number.

## Limits

- A price off the tick or a size that is no whole lot is refused before a request. It is never rounded.
- Prices must lie in the day's price band. Orders are for trading hours.
- The clock of this computer must be right within 5 minutes; if it is not, orders sent from here are shown under
  DNSE's number, such as `dnse-1001`, and vth cannot cancel them.
- DNSE keeps no order id of yours. When no answer comes to an order, vth shows it as unknown and does not
  send it again; look for it in DNSE's sandbox.
- DNSE's sandbox lists today's orders and those of earlier days too.
- It gives no price and no fee of a fill, so vth shows them as unknown. vth stores only the fills that have a price:
  each new vth process reads the others from DNSE once.
- The trading token ends after 8 hours; then the one-time code is asked again.
- No real money was ever used with this connector, and it cannot use any.
