# `iceberg`: the rule, the parameters, the failure modes

## The rule

An iceberg shows a small visible tip and hides the rest. Core's seam has no venue hidden-reserve
order type, so this algorithm emulates the tip at the execution layer:

1. `clip_qty` is the visible tip. The plan repeats it and puts the arithmetic remainder on the
   **last** slice, exactly where core's `twap` and `vwap` put theirs.
2. Clips are due on the window's grid: `window.start + i * window.interval`. One clip per
   interval, never faster.
3. Every child is `LIMIT@parent.limit_price` with `GTC`, so the tip rests. Before the next slice
   and at window end the runtime cancels its own unfilled child through `service.cancel`; the
   algorithm never cancels and never sees a connector.
4. The algorithm returns `Finish("plan-complete")` after the last clip, or
   `Finish("window-end")` while clips remain. The runtime owns the terminal state and the
   reconciliation; `Finish` is not `DONE`.

`n = ceil(qty / clip_qty)`, and the last clip is `qty - clip_qty * (n - 1)`, which lies in
`(0, clip_qty]`. Example: `qty=1.0`, `clip_qty=0.3`, step `0.1` gives four clips
`0.3, 0.3, 0.3, 0.1`, due at `start + 0, 5, 10, 15` minutes. The slice index is the child id
suffix (`<parent_id>-<index:04d>`, built by core), so the ids repeat on a rerun.

## Why an iceberg and not POV

A POV schedule sizes each child from the volume actually traded while the parent works. That
quantity does not exist when the plan is made. This seam persists the **whole** slice list before
the first send (Spec 35 §4 and §7) and the runtime refuses a `Send` that deviates from it
(`EXEC_PLUGIN`). A POV algorithm here would therefore be one of two dishonest things:

- a schedule sized from a **historical** volume profile, which is VWAP under another name — and
  core already ships VWAP; or
- a plan it cannot honour, which the runtime stops as a plugin violation.

An iceberg's inputs are all in the parent: the tip size, the price and the interval. The plan is
complete, deterministic and executable before the first send. It is the right reference algorithm
for a seam whose contract is "plan once, then decide".

## Parameters

| Where | Name | Type | Rule |
|---|---|---|---|
| `options` | `clip_qty` | `decimal` | Required. `> 0`; a whole multiple of `step_size`; at least `min_qty`; at most `max_qty` when that is positive; strictly below `qty` (one clip is the `limit` algorithm, not an iceberg). |
| `ParentOrder` | `limit_price` | `Decimal` | Required. A whole multiple of `tick_size`. The tip rests here. |
| `ParentOrder.window` | `interval` | `timedelta` | Required. Positive whole seconds; the window must fit the plan: `(n - 1) * interval < end - start`. |
| `ParentOrder` | `qty` | `Decimal` | A whole multiple of `step_size`. |

`options_schema` is `{"clip_qty": "decimal"}`. An unknown key, a wrong type, a `float`, a `bool`,
a non-finite decimal or a missing `clip_qty` is `EXEC_PARAM`; `details.field` is the offending key
(the unknown key itself for an unknown option, otherwise `clip_qty`). `clip_qty` is parsed from a
decimal string or an `int`; core's `ParentOrder` already refuses a `float` anywhere in `options`,
and the parser refuses it again.

The plan is reproducible: the same `(parent, constraints)` gives the same indexes, due times,
quantities, price rule, price and `content_hash`. There is no clock, random source or state
outside the parent.

## Failure modes

| Condition | Error / decision | Who sees it |
|---|---|---|
| An unknown option key | `EXEC_PARAM`, `details.field = "<the key>"` (e.g. `tip`) | `validate`, before any send |
| Missing, wrong-typed, float, `bool`, non-finite or non-positive `clip_qty` | `EXEC_PARAM`, `details.field = "clip_qty"` | `validate`, before any send |
| `clip_qty` off `step_size`, below `min_qty`, above `max_qty`, or not below `qty` | `EXEC_PARAM`, `details.field = "clip_qty"` | `validate` |
| No `limit_price` | `EXEC_PARAM`, `details.field = "limit_price"` | `validate` |
| Window without an interval | `EXEC_PARAM`, `details.field = "interval"` | `validate` |
| `ceil(qty / clip_qty)` clips do not fit the window | `EXEC_PARAM`, `details.field = "clip_qty"` with `slices`, `fit` and `interval` | `validate` |
| The last clip is below `min_qty` | `EXEC_SLICE_TOO_SMALL` with `qty`, `clip_qty`, `slices`, `min_qty` | `validate` / `plan` |
| `qty` off `step_size`, `limit_price` off `tick_size`, symbol mismatch | `EXEC_PARAM`, `details.field = qty` / `limit_price` / `symbol` | `validate` |
| A clip's notional at `snapshot.reference_price` is below `min_notional` | `Refuse("EXEC_SLICE_TOO_SMALL", ...)` | `decide`, before the runtime submits |
| The window ends with clips unsent | `Finish("window-end")`; the runtime cancels its own open tip and reconciles | `decide` then the runtime |
| The parent is not filled by `window.end` | `EXPIRED` / `EXEC_UNFILLED` | core runtime, not this package |

The last-clip minimum is the one arithmetic surprise: `qty=1.0` and `clip_qty=0.6` plan
`0.6, 0.4`, and a `min_qty` above `0.4` refuses the parent. The fix is a different `clip_qty`, not
a silently larger tip and not a remainder dropped into the previous clip.

## What it does not do

- **No venue hidden reserve.** The venue sees each clip as a normal `LIMIT` order; the hidden
  quantity is the unsent part of the plan. No exchange iceberg flag is set.
- **No price discovery.** The tip is the parent's limit price. There is no touch read, no join,
  no take, no forecast and no signal. A parent without a limit price is refused.
- **No cancellation of its own.** The runtime cancels its own unfilled GTC children before the
  next slice and at window end; the algorithm has no service handle and could not cancel.
- **No live proof.** See the README's honesty line: fixture-proven on `run_algo`, no live run.

## Seam notes

- An external algorithm may not import `vector_trading.connectors` (Spec 35 §12). The subset of
  core's `Constraints` this algorithm reads is declared as the structural
  `InstrumentConstraints` protocol in `iceberg.py`; core's frozen model satisfies it.
- The execution package does not re-export `OrderType` and `TimeInForce`, which a `Child` needs.
  Core's `Child` coerces the enum member strings, so `_tip` passes `"LIMIT"`/`"GTC"` through
  `cast(Any, ...)` with a comment. If core exports the enums, replace the casts with the members.
  This is a seam gap, not a strategy decision; it is reported on the card.
- The core at the pinned commit has the `ExecutionAlgo` protocol, the models and `run_algo`, but
  not the entry-point loader (`discover_algos`/`lint_algo`, Spec 35 §12). The package's entry
  point is therefore proven by `importlib.metadata` and by running the algorithm through
  `run_algo`; `pbt exec run --algo iceberg` needs the core loader to land first.
