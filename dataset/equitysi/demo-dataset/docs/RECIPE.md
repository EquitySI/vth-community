# A dataset recipe

A dataset that a built-in source can download needs no code. Its version folder holds one
`dataset.json` instead of a package:

```json
{
  "schema": "vth.dataset.v1",
  "requests": [
    {
      "source": "binance",
      "market": "spot-usdt",
      "interval": "1d",
      "symbols": ["BTCUSDT"],
      "start": "2024-01-01"
    }
  ],
  "hosts": ["https://data-api.binance.vision"],
  "sends": "The symbol, the interval and the dates, to the Binance market-data mirror."
}
```

- At most 4 requests and 200 symbols. It holds no data, only the recipe; vth downloads on the
  user's machine.
- `hosts` names every URL the requests reach, and `sends` what leaves the machine.
- To make a recipe from this template, delete the version folder's package files, write
  `1.0.0/dataset.json`, and note `"1.0.0"` in the README's `changelog`.
