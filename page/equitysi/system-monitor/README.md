---
kind: page
title: "System monitor"
summary: "Live CPU per core, memory, swap, disks, network rate and the vth process of this server, every 1 to 10 s. Nothing leaves the machine."
tags: [vth-community, system, monitor, local]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "System monitor, dark: CPU total with its recent line and 16 core bars, memory, swap, network rates, the vth process and disks"}
screenshots:
  - {file: assets/shot-1.webp, alt: "System monitor, light, every 5 s, with the pointer on core 9 showing its load"}
  - {file: assets/shot-2.webp, alt: "System monitor, dark, when the host answers UNAVAILABLE: this server cannot read system numbers"}
changelog:
  "1.0.0": |-
    The first version: CPU total and per core, memory and swap, disks, network rate and the vth process, through host API 2 (system.read), every 1, 2, 5 or 10 s, with a clear state when the host answers UNAVAILABLE.
---

System monitor shows the live numbers of the machine that runs your vth server, in one dense tab.

What it shows
- CPU: the total load, a line of the last readings, and one bar per core. Point at a core or at the line to read its value.
- Memory: RAM used of total, and swap (or "No swap").
- Network: the bytes received and sent per second, summed over every interface, with a line of the last readings.
- The vth process: its process id, CPU, resident memory, threads and uptime.
- Disks: every real filesystem, the fullest first, with used of total.

It reads a new sample every 2 seconds by default. Pick 1, 2, 5 or 10 seconds in "Refresh every"; the choice is kept in the tab's address (?interval=5), so a reload or a pasted address brings it back. While the tab is hidden the host sends no readings and the tab says Paused.

The numbers describe the machine that runs the vth server ("this server"). On a remote or paired page that is not the computer in front of you.

What it reads and sends
It reads through the host's system.read permission (host API 2) and nothing else. Its manifest connects nowhere, so the page's content security policy lets nothing leave the browser: nothing leaves the machine. The network figure is a total only: no address and no list of connections. The process figure is the vth server process only; no other process is ever listed.

What it needs
vth with host API 2 (the system sampler). A build that cannot sample answers UNAVAILABLE, and the tab says "This server cannot read system numbers" instead of guessing. A host without host API 2 gets a message that says so.

What it does not do
It does not store readings, does not alert, and does not show other processes, addresses or files.
