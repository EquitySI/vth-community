---
kind: page
title: "Usage and cost"
summary: "Tokens and cost of your stored chat turns today, over 7 and 30 days, by day, model and harness. Unknown cost is never 0."
tags: [vth-community, usage, cost, local]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "Usage and cost, light: totals for today, 7 and 30 days, cost by day for 30 days and the table by day; partly unknown costs read at least"}
screenshots:
  - {file: assets/shot-1.webp, alt: "Usage and cost, dark, by model: turns, tokens and cost per model; a model with no reported cost reads unknown"}
  - {file: assets/shot-2.webp, alt: "Usage and cost, light, by harness: claude with its cost, codex with unknown cost and cache, and an at-least total"}
changelog:
  "1.0.0": |-
    The first version: tokens and cost today, over 7 and 30 days, by day, model and harness, through host API 2 (usage.read), updated when a new turn is stored; an unreported cost reads unknown, never 0.
---

Usage and cost shows the tokens and the cost of the chat turns your vth server has stored, today, over 7 days and over 30 days.

What it shows
- Three totals: Today, 7 days and 30 days, each with its cost, its number of turns, and its input, output and cache tokens.
- Cost by day: a bar for each of the last 30 days (UTC). Point at a bar to read the day's cost and turns.
- A table by day, by model or by harness, with turns, input, output and cache tokens and the cost, and a total row. Pick the grouping in "Group by"; it is kept in the tab's address (?by=model).

It updates by itself: when a new turn is stored, the host tells the tab within about 5 seconds, and the rows that changed are marked "new" for a moment.

Unknown is never zero
Not every harness reports a cost. A cost that was not reported reads "unknown", never $0.00, and a total that misses some costs reads "at least $12.40". A token figure that was not reported reads "unknown" the same way.

What it reads and sends
It reads through the host's usage.read permission (host API 2): only the token and cost figures of stored turns, with their harness, model and day. Never the text of a message, the title of a session or an id. Its manifest connects nowhere, so the page's content security policy lets nothing leave the browser: nothing leaves the machine.

What it needs
vth with host API 2 (the usage summary). A host without it gets a message that says so.

What it does not do
It does not read provider billing (a console's spend), does not estimate a missing cost, and does not alert.
