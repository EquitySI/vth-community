# Changelog

One section per released version, newest first.

## 1.0.1

The candles, the basis and the calendar spread, read from the DNSE datasets; the touch panel and
the account strip are removed. Host API 3, `market.read` only, `connect: []`, read only.

## 1.0.0

The first version: VN30F1M candles with volume, the basis and premium against the VN30 index, the
VN30F2M minus VN30F1M calendar spread (both joined only on the bars the two series share), the
touch of the two contracts and a compact account strip; a missing dataset shows the command that
downloads it. Host API 3, `market.read` and `broker.read`, `connect: []`, read only.
