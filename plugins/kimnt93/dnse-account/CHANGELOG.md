# Changelog

One section per released version, newest first.

## 1.0.0

The first version: a read-only view of a connected DNSE account (cash, positions with the touch,
open orders, the newest 200 fills, the touch of each symbol held or worked), a snapshot every 2
seconds, and the refused, no-API, no-account, connector-down and paused states. Host API 3,
`broker.read`, `connect: []`, no call that places, changes or cancels an order.
