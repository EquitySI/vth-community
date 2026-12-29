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
