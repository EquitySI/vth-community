# Writing an execution algorithm

An algorithm turns a parent order into child orders. It decides; the runtime sends.

1. `validate(parent, constraints)` refuses what it cannot do, raising `ExecutionParam` with the
   field's name.
2. `plan(parent, constraints)` returns the `Slice`s it means to send.
3. `decide(snapshot, state)` returns one `Decision`: `Send` a `Child`, `Wait` until a time, or
   `Finish`.
4. Options are a JSON schema in `options_schema`; `validate` reads them.

It is pure: the snapshot carries the time, and nothing reads a clock, the network, a file or
randomness. Quantities are `Decimal`, rounded to `constraints.step_size`. A test drives it over
recorded snapshots and checks every child it sends.

## Rules

| ID | Rule | Source | Allowed | Refused | Check | Package |
|---|---|---|---|---|---|---|
| `ALG-R14` | `twap` stops with `EXEC_SLICE_TOO_SMALL` when the slice of now is 0 or below the smallest quantity. | EquitySI/vth#1293; core Spec 35 section 4 | qty 9, 3 slices, step 1: 3 is sent; step 5 at the second slice: refused, 0 sent after it | the same: `ValueError`, or a child of 0 or 5 | property test over quantities and steps, 1,000 cases: `test_alg_r14_a_larger_step_stops_the_run` | `PROOF-00r` |

The slice of now is worked out again from the step and the smallest quantity of the reading at which
it is due. On a step above the even slice it is 0, on the last slice too: the rest there would be the
whole order. The smallest quantity counts alone as well: when it rises above a slice on the same
step, the run stops there and sends no later slice.
