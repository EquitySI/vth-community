# Writing an execution algorithm

An algorithm turns a parent order into child orders. It decides; the runtime sends.

1. `validate(parent, constraints)` refuses what it cannot do, raising `ExecutionParam` with the
   field's name.
2. `plan(parent, constraints)` returns the `Slice`s it means to send.
3. `decide(snapshot, state)` returns one `Decision`: `Send` a `Child`, `Wait` until a time, or
   `Finish`.
4. Options are a JSON schema in `options_schema`; `validate` reads them.
5. With contract revision 2, `next_step(view)` gives the steps of a run by an execution profile:
   `Place`, `TakeBack`, `Wait` or `Finish`. `twap` answers with the core's even pace, `follow(view)`.

It is pure: the snapshot carries the time, and nothing reads a clock, the network, a file or
randomness. Quantities are `Decimal`, rounded to `constraints.step_size`. A test drives it over
recorded snapshots and checks every child it sends.

## Rules

| ID | Rule | Source | Allowed | Refused | Check | Package |
|---|---|---|---|---|---|---|
| `ALG-R14` | `twap` stops with `EXEC_SLICE_TOO_SMALL` when the slice of now is 0 or below the smallest quantity. | EquitySI/vth#1293; core Spec 35 section 4 | qty 9, 3 slices, step 1: 3 is sent; step 5 at the second slice: refused, 0 sent after it | the same: `ValueError`, or a child of 0 or 5 | property test over quantities and steps, 1,000 cases: `test_alg_r14_a_larger_step_stops_the_run` | `PROOF-00r` |
| `ALG-R15` | By a profile each step of `twap` is the core's even pace: the same for the same view, and vth takes it. | EquitySI/vth-community#114; core Spec 44 section 11 | 2 due, nothing filled, `cross_when_behind: 1`: 2 cross | a step of its own, such as 2 that rest there, or a curve that is not even | property test over drawn runs, 1,000 cases: `test_alg_r15_every_step_is_the_even_pace_of_the_core_and_the_core_takes_it` | `FINAL-7613` |
| `ALG-R16` | When each order fills at once and no rule holds one back, each part of the order goes out at the slice in which it is due: the order x `k` / `n` down to the step, less the parts before. | the same | 3 lots in 10 slices: one at slice 4, one at 7, one at 10 | a lot at slice 1 | property test over drawn runs in which every order fills, 1,000 cases: `test_alg_r16_each_part_goes_out_at_the_slice_in_which_it_is_due` | `FINAL-7613` |
| `ALG-R17` | What was not filled is made up for: an order is at most what is due less what is filled, and at most the largest slice; none goes out while one is open or its result is not known. | the same | 5 due, 3 filled, largest slice 2: 2 | 7 at once; a second order beside a resting one | property test over drawn runs, 1,000 cases: `test_alg_r17_to_r19_hold_over_drawn_runs` | `FINAL-7613` |
| `ALG-R18` | `twap` ends a run only when the order is filled or what is left is below the venue's smallest order, and no order of it is below that. At the latest end vth ends the run. | the same | 97 of 100 filled on a step of 7: it ends, 3 are left | an end with 3 of 10 left; an order of 1 when the smallest is 2 | the same test | `FINAL-7613` |
| `ALG-R19` | Each order is a whole number of the venue's quantity step of that moment. | the same | the step grows to 7: 7 or 14 | 10 after it | the same test | `FINAL-7613` |

The slice of now is worked out again from the step and the smallest quantity of the reading at which
it is due. On a step above the even slice it is 0, on the last slice too: the rest there would be the
whole order. The smallest quantity counts alone as well: when it rises above a slice on the same
step, the run stops there and sends no later slice.
