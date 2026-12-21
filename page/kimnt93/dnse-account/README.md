---
kind: page
title: "DNSE account"
summary: "Read-only live view of a connected DNSE account: cash, positions, open orders, the newest fills and the touch of each symbol."
tags: [vth-community, dnse, vietnam, account, read-only]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "DNSE account: a read-only view of a connected DNSE account through vth, with no order button and no network"}
screenshots:
  - {file: assets/shot-1.webp, alt: "A sandbox DNSE account read through a dev host that grants broker.read: cash, positions with the touch, open orders and fills"}
  - {file: assets/shot-2.webp, alt: "The tab as vth shows it today: the host refuses broker.read to a community plugin, so nothing is read"}
changelog:
  "1.0.0": |-
    The first version: a read-only view of a connected DNSE account (cash, positions with the touch,
    open orders, the newest 200 fills, the touch of each symbol held or worked), a snapshot every 2
    seconds, and the refused, no-API, no-account, connector-down and paused states. Host API 3,
    `broker.read`, `connect: []`, no call that places, changes or cancels an order.
---

DNSE account is a live, read-only view of a DNSE account you already connected in vth, as a
sandbox or a live account: the cash, the positions, the open orders, the newest fills and the
touch (best bid and ask with their sizes) of each symbol you hold or work.

What it shows
- The account, chosen from the DNSE accounts vth has, with its SANDBOX or LIVE chip. For a LIVE
  account vth itself shows the banner "LIVE account, read only" above the tab.
- A summary (cash in VND, the number of open orders and positions, the time of the snapshot) and
  three tables: positions with the touch, open orders (id, symbol, side, type, quantity, filled,
  price, status, time) and fills, newest first, at most 200. A new fill is marked.
- The touch of each symbol held or worked. When the connector cannot prove a touch the cell says
  No quote: a missing quote is never a zero. Depth is not available.
- A new snapshot every 2 seconds; the touch of each symbol in turn, within the host's limit of
  one account call a second. When the connector stops answering, the last snapshot stays, in
  grey, with the connector's message, and the view comes back by itself. A hidden tab pauses.
- Decimals are shown as vth sends them, with their digits kept. There is no profit and loss: the
  snapshot has no mark price. Times are Vietnam time.

Availability today
- vth gives account data (the permission broker.read, host API 3) only to the official plugins,
  of the owner equitysi, for now. In vth this community plugin therefore shows "The host refused:
  PERMISSION" and reads nothing, until vth allows community plugins to read an account. The
  second screenshot is that state; the first was taken in a development host that grants the
  permission, over a fake sandbox account.

What it reads and sends
- It reads through vth only: vth.broker.accounts, snapshot, quote, subscribe and unsubscribe. It
  never holds a credential, a token or an account number: vth signs in with the credentials it
  keeps, and the plugin sees an opaque account alias. Its manifest's connect list is empty, as vth
  requires for broker.read, so the page's policy blocks every network request: account data
  cannot leave the computer.

What it does not do
- It cannot place, change or cancel an order: host API 3 has no such call and the plugin has
  none, which its tests check. It does not read a password, a key or a token.
