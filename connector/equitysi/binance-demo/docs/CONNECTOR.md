# How this connector is built

## The parts

| Part | Holds |
|---|---|
| `src/vth/community_equitysi/binance_demo/`, `demo.py` and `sandbox.py` | the connector's class: its id, name, environment, base URL, sign-in steps, capabilities and notes |
| `src/vth/community_equitysi/binance_demo/_binance/` | a copy of `shared/binance/`: signing, requests, answers, errors, fills, and the venue's stand-in for tests. `NOTES.md` there names the venue pages it follows |
| `tests/_kit/` | a copy of `shared/kit/`: the tests that the four demo connectors share. It is not in the package |

The core of vth owns the account, the caps, the order journal and the right to order: its table names this
package for `binance-demo` and `binance-sandbox`. The connector only translates.

## Change it

- Never edit `_binance/` or `tests/_kit/`. Change `shared/binance/` or `shared/kit/`, then run `make vendor` at the
  repository root. `make check` compares every copy byte for byte and names a file that differs.
- `shared/binance/fixtures/requests.json` holds every request that the class of vth's core made for a fixed walk and
  for 1,000 drawn orders, with a made-up key and a fixed clock. `tests/test_rules.py` compares this connector's
  requests with it. It is not written again to make a test pass.
- The id, the hosts and the meaning of an order, a fill or a balance do not change in a released version.

## The rules and their tests

| Rule | In short | Test |
|---|---|---|
| SPL-R1 | a request equals the one the core's class made | `test_r1_*` |
| SPL-R2 | an amount is never rounded; one that does not fit is refused before a request | `test_r2_*` |
| SPL-R3 | one submit sends at most one order request, whatever comes back | `test_r3_*` |
| SPL-R4 | a used-up limit is a rate limit: the sign-in stays and nothing is sent again | `test_r4_*` |
| SPL-R5 | a fill is given once and its size never changes | `test_r5_*` |
| SPL-R6 | a state the connector does not know is `UNKNOWN` | `test_r6_*` |
| SPL-R7 | requests go to the demo environment only | `test_r7_*` |
| SPL-R8 | a cancel goes out only for an order this vth home sent; a new process sends one only while the order is open | `test_r8_*` |
| SPL-R9 | every copy equals its source in `shared/` | `scripts/tests/test_vendor.py` |

`tests/test_contract.py` runs the core's contract suite on the class, `tests/test_functional.py` installs the
package and uses it through vth in a new process, and `tests/test_sandbox_proof.py` is the walk of
[SANDBOX_PROOF.md](SANDBOX_PROOF.md) on recorded answers. No test opens a connection.
