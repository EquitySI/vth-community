---
kind: page
title: "System glance"
summary: "CPU, memory, disks and network of your vth server, live, and the token use of your agent sessions, in a worker plugin."
tags: [vth-community, system, usage, worker]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "System glance: CPU and memory gauges, network figures and a two-minute CPU and memory chart"}
screenshots:
  - {file: assets/shot-1.webp, alt: "System glance, System tab: gauges, a CPU and memory chart and the disks of the server"}
  - {file: assets/shot-2.webp, alt: "System glance, Usage tab: tokens per model as stacked bars and a table of turns, tokens and cost"}
changelog:
  "1.0.0": |-
    The first version: the CPU, memory, network and disks of the vth server, live every 2 seconds with
    a two-minute chart, and the token use of your agent sessions by model, day or harness. A worker
    plugin with `system.read` and `usage.read` and an empty `connect`.
---

System glance shows how the machine that runs vth is doing and what your agent sessions cost, on
one page with two tabs.

System: the CPU and memory of the vth server as two gauges, the bytes received and sent per
second, a chart of CPU and memory over the last two minutes, and a table of the disks with their
used space, size and how full each is. It updates every 2 seconds; the Live switch pauses it.

Usage: the tokens of your agent sessions as stacked bars (input, output, cache) and a table of
turns, tokens and cost, by model, by day or by harness. It updates when a session adds a turn.

What it reads: system.read (CPU, memory, disks, network of this server) and usage.read (the
token use of your agent sessions), both through the vth host.

What it sends: nothing. It is a worker plugin: one script that vth runs with no page, no
storage and no network of its own, and its connect list is empty. It draws by handing vth a tree
of figures and text, which vth draws with its own components. It cannot read your broker
account, and it never places an order.

Needs: vth with host API 4 (worker plugins). It does not run on a phone or a tablet, which have
no Plugins page.
