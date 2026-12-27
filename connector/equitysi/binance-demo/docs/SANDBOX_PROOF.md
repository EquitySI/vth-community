# The sandbox proof

`tests/test_sandbox_proof.py` holds one scenario for `binance-sandbox`. It runs offline on recorded answers in every
test run. Only a person runs it against the sandbox, with a key of the sandbox.

## What a sandbox run does

In a temporary home, through vth's connector service, it:

1. adds an account `binance-sandbox:proof` with a cap of 100 USDT and one order a day;
2. signs in, reads the account, the instruments and the quote;
3. sends **one BUY LIMIT order** that rests: 20 % below the bid, about 10 USDT;
4. reads the open orders, cancels the order by its `client_order_id` and reads them again;
5. repeats the same id, which must answer `duplicate: true` with no order request;
6. reads the fills twice, the second time from the cursor of the first.

If a step fails after the order left, it still cancels. Ctrl+C pressed once does the same; a second press stops
the cleanup too. The temporary home is removed at the end.

The test itself also checks each request before it leaves: https to `testnet.binance.vision`, at most one
order, exactly the planned one, and no other write but its cancel.

## The keys

The proof reads the keys from these variables only and never writes them to disk:

- `VT_CONNECTORS_BINANCE_SANDBOX_API_KEY`
- `VT_CONNECTORS_BINANCE_SANDBOX_API_SECRET`

Set them in the one terminal you run the proof in, without the value in the shell history
(bash: `read -rs NAME && export NAME`), and close that terminal afterwards.

## Run it

In the entry's folder, after `make install` at the repository root:

```bash
pytest -m "network and live" tests/test_sandbox_proof.py -rs -s
```

Without every variable the scenario is skipped with `no sandbox keys`. No other choice of markers runs it, and
it is skipped when `CI` is set. Do not add `-n`, `-l` or `--full-trace`.

| Optional variable | Meaning | Default |
|---|---|---|
| `VT_SANDBOX_PROOF_BINANCE_SYMBOL` | the symbol to order | `BTCUSDT` |

## If it names an order

`AN ORDER MAY STILL BE OPEN`, or `The cancel was not confirmed`, comes with the side, size, symbol, price and
`client_order_id`. Look for that order in the sandbox's screen and cancel it if it is there.

## What to record

In the pull request or the issue: the date, the commit, and `passed` or the failing step with its error code and
the printed request lines. When an answer differs from the recorded ones, add a cleaned answer to
`shared/binance/fixtures/` with the fix in `shared/binance/`.

**Never record a key, a secret, a passphrase, a one-time code, a trading token, an account number or an order id
of the venue**: not in a fixture, a log, a picture, the pull request or a chat. Write a placeholder instead. The
proof's own output leaves them out; a venue's screen does not.

## Demo Trading by hand

`binance-demo` has no scenario. A person checks it on their own terminal, with a key made on the
[Demo Trading API page](https://demo.binance.com/en/my/settings/api-management), in a file only they can read
(`chmod 600`) that sets `BINANCE_API_KEY` and `BINANCE_API_SECRET`:

```bash
export VT_DEMO_ONLY=1
vth connectors add binance-demo --account demo --env sandbox --fields-env-file sandbox.env
vth connectors auth binance-demo:demo
vth connectors doctor binance-demo:demo
vth connectors enable binance-demo:demo --max-order-value 20 --caps-currency USDT
vth connectors submit binance-demo:demo --order order.json          # the plan; nothing is sent
vth connectors submit binance-demo:demo --order order.json --live   # one order with test money
vth connectors cancel binance-demo:demo --client-order-id ID
```

`order.json` holds a BUY LIMIT about 20 % below the bid, so it rests until the cancel.
