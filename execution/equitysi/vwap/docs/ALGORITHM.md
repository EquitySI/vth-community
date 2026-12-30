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
| `ALG-R9` | `vwap` gives `floor_to_step` of the exact share, volume over total volume, to each slice and the rest to the last. | EquitySI/vth-community#99; core Spec 35 section 8, "VWAP quantity" | qty 9, step 1, volumes 5, 5, 5: 3, 3, 3 | the same order: 2, 2, 5 | property test against exact fractions, 1,000 random orders: `test_alg_r9_each_slice_is_the_floor_of_its_exact_share_and_the_rest_is_last` | `FINAL-5534` |
| `ALG-R10` | With the uniform profile, `vwap` gives the quantities of `twap`. | EquitySI/vth-community#99; core Spec 35 section 8 | `fallback=twap`, qty 3, step 1, 3 slices: 1, 1, 1 | the same order: refused with `EXEC_SLICE_TOO_SMALL` | property test against the `twap` rule `floor_to_step(qty / n)`: `test_alg_r10_the_uniform_profile_gives_the_quantities_of_twap` | `FINAL-5534` |
| `ALG-R11` | A session of the profile is the window shifted back by whole days, and no bar from the start of the window on is read. | EquitySI/vth-community#99; core Spec 35 section 8 | 23:00 to 01:00, 2 slices, volumes 10 and 30 on each of 3 days before: weights 1/4 and 3/4 | the same: `EXEC_NO_PROFILE`; or a bar of 23:30 of the window's own day counts | property test against a direct sum over the bars, and equality with 1.0.0 for windows inside a UTC day: `test_alg_r11_a_window_over_midnight` | `FINAL-5534` |
| `ALG-R12` | `lookback_days` below 3 is refused unless `fallback=twap` is given. | EquitySI/vth-community#99 | 3: planned; 2 with `fallback=twap`: 3 equal slices | 2 without the fallback: `EXEC_NO_PROFILE` that asks for more history | table over 0 to 21, with and without the fallback: `test_alg_r12_the_lookback` | `FINAL-5534` |
| `ALG-R13` | A plan with a slice below the smallest value, at the lower of the limit price and the last close, is refused before anything is sent. | EquitySI/vth-community#99; core Spec 35 section 8 | smallest value 5, price 10, slices 0.5, 0.5: planned | slices 0.9, 0.1: the first is sent, then the run stops | property test over volumes, prices and limits: `test_alg_r13_the_smallest_value` | `FINAL-5534` |

`ALG-R3` read the stored weight; `ALG-R9` takes its place. The plan still stores the weight, rounded
down to 18 places, but no quantity comes from it.

Session `k` holds the bars with `start - k days < bar time <= end - k days`; the time of a bar is its
end. A window longer than 24 hours has no profile. Without any price before the window, only the check
at the send looks at the smallest value. That check stays in every case, because a price can move.

**The last slice.** It takes the rest of the order. When the quantity step of the venue grew during
the run and the share of the last slice is now 0, that rest is not the planned slice; on a step above
every share it is the whole order. `decide` then refuses it with `EXEC_SLICE_TOO_SMALL`, so the run
stops with a report. On the step of the plan a last share below one step is normal, for example 10 by
the volumes 50, 50, 1, which is 4, 4, 2: it is sent. Tests:
`test_a_larger_step_at_the_last_slice_stops_the_run` and the ones after it.
