# Changelog

One section per released version, newest first.

## 1.0.1

- The page sets its status as soon as it loads ("Type a symbol to start."), not only once a
  symbol is open, so the host knows it rendered (the core's CON-PLUGIN rule).
- Two inner functions are renamed for what they do: cancel is stopTimer and submit is
  openSymbol. The core's HC-ORDER rule read them as order calls; a plugin sends no order.
- The recorded tick of the decoder test moves to tests/fixtures/tick.js, the one place the core's
  secret check lets a long encoded value through.
- The tests that read files of the old vth-plugins repository read the plugin's own folder.
- What the chart shows, what it sends and where it connects are unchanged.

## 1.0.0

The first version: a candlestick chart over a host dataset with ticks of Yahoo's unofficial
quote stream. It moved to this repository from vth-plugins.
