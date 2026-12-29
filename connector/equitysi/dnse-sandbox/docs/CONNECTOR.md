# How this connector is built

## The parts

| Part | Holds |
|---|---|
| `src/vth/community_equitysi/dnse_sandbox/`, `__init__.py` | the connector's class: its id, name, environment, base URL, sign-in steps, capabilities and notes |
| `src/vth/community_equitysi/dnse_sandbox/_dnse/` | a copy of `shared/dnse/`: signing, requests, answers, errors, fills, and the venue's stand-in for tests. `NOTES.md` there names the venue pages it follows |
| `tests/_kit/` | a copy of `shared/kit/`: the tests that the four demo connectors share. It is not in the package |

The core of vth owns the account, the caps, the order journal and the right to order: its table names this
package for `dnse-sandbox`. The connector only translates.

## An order and a cancel

`check_order` and `check_cancel` say, with `GET` requests only, whether an order or a cancel would be refused.
`submit` and `cancel` use the same check: one that passed at most 60 seconds before for the same order, else they
make it themselves first. Then each sends its one request. `_dnse/NOTES.md` has the details.

`tests/test_rules.py` also has a caller that asks the check before it stores and sends
(`test_a_caller_that_checks_first_stores_no_refused_order`).

## Change it

- Never edit `_dnse/` or `tests/_kit/`. Change `shared/dnse/` or `shared/kit/`, then run `make vendor` at the
  repository root. `make check` compares every copy byte for byte and names a file that differs.
- `shared/dnse/fixtures/requests.json` holds every request that the class of vth's core made for a fixed walk and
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
| DNO-R1 | both reads of an order describe the same one: number, symbol, side, quantity, price. Else the read is `VENUE_UNAVAILABLE`, nothing is stored and the cursor stays | `test_reads_describe_same_order`, `test_dno_r1_*` |
| DNO-R2 | the creation time decides only in an environment where it was checked: the sandbox, never live. Elsewhere a time that differs is logged and the read goes on | `test_created_date_decides_only_where_checked`, `test_live_time_never_stops_a_read`, `test_dno_r2_*` |
| DNO-R3 | an order without a known answer is looked for from its send to 5 minutes after it, on DNSE's clock | `test_find_order_has_an_upper_time_limit`, `test_dno_r3_*` |
| DNO-R7 | the check refuses exactly the orders that `submit` refuses, with the same code, and sends `GET` only | `test_the_check_refuses_what_submit_refuses`, `test_dno_r7_*` |
| DNO-R8 | an order request leaves only for an order whose own check passed at most 60 seconds before | `test_submit_uses_only_its_own_check`, `test_dno_r8_*` |
| DNO-R9 | a cancel request leaves only after a check that found the order open and to be the one that was sent | `test_a_cancel_follows_its_check`, `test_dno_r9_*` |
| SPL-R9 | every copy equals its source in `shared/` | `scripts/tests/test_vendor.py` |

`tests/test_contract.py` runs the core's contract suite on the class, `tests/test_functional.py` installs the
package and uses it through vth in a new process, and `tests/test_sandbox_proof.py` is the walk of
[SANDBOX_PROOF.md](SANDBOX_PROOF.md) on recorded answers. `tests/test_created_date.py` is the step `B18-CREATED`
of the same page, on recorded answers too. No test opens a connection.
