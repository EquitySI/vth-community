---
kind: profile
title: "Demo profile"
summary: "A demo market profile: a spot market that trades around the clock in USD, with one 10 bps fee tier."
tags: [vth-community, spot, demo]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.0.1": "The code moved to `src/`; it works as before."
  "1.0.0": "The first version."
---

Demo profile is an example of a profile entry: a market profile, `equitysi_demo_profile`, that
backtests and the runtime of vth can use.

It describes a spot market quoted in USD that trades every day around the clock: lots of 0.001,
a tick of 0.01, a minimum order of 5 USD, no short selling, no leverage, and a fee of 10 basis
points for takers and makers alike. No real market is behind it.

It holds no code and reaches no host.

To publish a profile, start from the profile template (`make new TYPE=profile`), and look first at
the built-in profiles of `profile/equitysi`.
