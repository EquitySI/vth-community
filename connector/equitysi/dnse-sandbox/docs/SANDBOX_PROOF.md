# The sandbox proof

`tests/test_sandbox_proof.py` holds one scenario for `dnse-sandbox`. It runs offline on recorded answers in every
test run. Only a person runs it against the sandbox, with a key of the sandbox.

## What a sandbox run does

In a temporary home, through vth's connector service, it:

1. adds an account `dnse-sandbox:proof` with a cap of 20,000,000 VND and one order a day;
2. signs in, reads the account, the instruments and the quote;
3. sends **one BUY LIMIT order** that rests: 10 % below the bid, one lot of 100 shares;
4. reads the open orders, cancels the order by its `client_order_id` and reads them again;
5. repeats the same id, which must answer `duplicate: true` with no order request;
6. reads the fills twice, the second time from the cursor of the first.

If a step fails after the order left, it still cancels. Ctrl+C pressed once does the same; a second press stops
the cleanup too. The temporary home is removed at the end.

The test itself also checks each request before it leaves: https to `sb-openapi.dnse.com.vn`, at most one
order, exactly the planned one, and no other write but its cancel and the two sign-in calls.

## The keys

The proof reads the keys from these variables only and never writes them to disk:

- `VT_CONNECTORS_DNSE_SANDBOX_API_KEY`
- `VT_CONNECTORS_DNSE_SANDBOX_API_SECRET`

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
| `VT_SANDBOX_PROOF_DNSE_SYMBOL` | the symbol to order | `VGI` |
| `VT_SANDBOX_PROOF_DNSE_OTP_TYPE` | `email_otp` or `smart_otp` | `email_otp` |

- Run it in a terminal, in trading hours. It asks for the 6-digit code at a hidden prompt. The
  [DNSE sandbox](https://developers.dnse.com.vn/docs/guide/sandbox/) sends no email and no app code; its guide
  gives the code to type.
- The order must lie inside the day's price band. A HOSE stock (7 %) has no room for a distance of 10 %, so use
  an UPCoM stock (15 %). Without room the run stops with `ORDER_REJECTED` and sends nothing.
- The quote must be at most 5 s old. A quiet stock stops the run with `no usable touch ... stale`.
- A sandbox order may fill by itself. A cancel after the fill answers `ORDER_UNKNOWN` (`is FILLED at DNSE, not
  cancelable`). That is the sandbox's normal answer: record it as it is.

## The step `B18-CREATED`: the two reads of one order

`tests/test_created_date.py` compares the order book's row of one order with the order's own detail. A tester
runs it in the order test on the sandbox, right after one order was filled, with the two variables above:

```bash
pytest -m "network and live" tests/test_created_date.py -rs -s
```

It takes the newest filled order of today. It sends `GET /accounts`, `GET /accounts/{accountNo}/orders` and
`GET /accounts/{accountNo}/orders/{orderId}` to `sb-openapi.dnse.com.vn` and nothing else, and it needs no
one-time code. It prints three words and no value:

| Word | Meaning |
|---|---|
| `content=<same\|differs>` | number, symbol, side, quantity and price are equal |
| `created_date=<same\|differs\|missing>` | `same`: the two creation times are at most 1 second apart |
| `created_recently=<yes\|no>` | `yes`: created at most 5 minutes before the `Date` header of DNSE's answer |

Record the three words, the date and the commit as a comment on
[issue 82](https://github.com/EquitySI/vth-community/issues/82). No developer and no CI job runs the step; every
test run has it on recorded answers.

## If it names an order

`AN ORDER MAY STILL BE OPEN`, or `The cancel was not confirmed`, comes with the side, size, symbol, price and
`client_order_id`. Look for that order in the sandbox's screen and cancel it if it is there.
DNSE's order carries no id of yours, so after a lost answer the run cannot tell which order is its own and
touches none.

## What to record

In the pull request or the issue: the date, the commit, and `passed` or the failing step with its error code and
the printed request lines. When an answer differs from the recorded ones, add a cleaned answer to
`shared/dnse/fixtures/` with the fix in `shared/dnse/`.

**Never record a key, a secret, a passphrase, a one-time code, a trading token, an account number or an order id
of the venue**: not in a fixture, a log, a picture, the pull request or a chat. Write a placeholder instead. The
proof's own output leaves them out; a venue's screen does not.
