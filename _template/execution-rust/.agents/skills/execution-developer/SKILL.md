---
name: execution-developer
description: Build or change a vth community execution entry (an execution algorithm) in this folder, from the template to a pull request that `make check` passes. Use when asked to write, fix or release this entry.
---

# execution-developer

## Purpose

This entry is an execution algorithm: a pure class (Python, with a Rust core) that turns one parent order into child orders. It lives in `execution/<owner>.<slug>` of EquitySI/vth-community. `vth plugins
install` installs it after the repository's checks pass.

## When to use

- You are asked to build, change, fix or release this execution entry.
- You are starting a new execution entry with a Rust core: run `make new TYPE=execution
  TEMPLATE=execution-rust OWNER=<login> SLUG=<slug>` at the repository root first. It copies
  `_template/execution-rust` and writes your identity.

## The contract

Files: pyproject.toml (`[tool.vth] kind = "execution"`, one entry point in `vector_trading.execution`), src/vth/community_<owner_>/<slug_>/__init__.py, tests/test_contract.py.

- One class with `name` (lower-case letters, digits, hyphens; not a built-in name), `version`,
  `options_schema`, `contract_revision = EXEC_CONTRACT_REVISION` and `plan_with_history`.
- `validate(parent, constraints)` raises `ExecutionParam` naming the field it refuses.
- `plan(parent, constraints)` returns the `Slice`s; `decide(snapshot, state)` returns a
  `Decision`: `Send`, `Wait` or `Finish`.
- It is pure: no clock (the snapshot carries `at`), no network, no file, no random. `lint_algo`
  refuses imports of `vector_trading.connectors`, `httpx`, `socket`, `time` and `random`.
- The runtime sends the child orders, not the algorithm.

Every entry also has `entry.json` (`schema: "vth.entry.v1"`, a title, a summary of 140
characters at most, the `vth-community` tag, a license and alt texts), `DESCRIPTION.txt`,
`CHANGELOG.md`, `LICENSE` and three images in `assets/`. The images are a cover and two
screenshots, WebP, PNG or JPEG, 1280x720 each, cover at most 300 KB, each screenshot at most
400 KB.

## Native code (Rust)

This template puts a Rust core behind the same Python interface: Cargo.toml, Cargo.lock and native/lib.rs (the Rust code; the Python binding behind the `python` feature).
`[tool.vth]` says `native = true` and `languages`. The Python package keeps the contract; the
compiled module `_native` sits next to it, and a Python stand-in of the same function lets the
checker's contract step and the tests run from the source folder, where nothing is built. The
tests hold the two to the same answers.

- `make build` builds the wheel with maturin offline, on Python's stable ABI (`cp311-abi3`), checks
  its file list against the stage rule (only `vth/community_<owner_>/<slug_>/` and the
  dist-info), loads the compiled module in a clean virtual environment, then imports the package
  and loads its entry point from the wheel.
- After the merge the catalog workflow builds the wheels for Linux (x86_64, aarch64), macOS arm64
  and Windows x86_64 from the merged commit, commits them under `wheels/<id>/<version>/` and lists
  them in the catalog line. `vth plugins install` installs the wheel for the person's platform
  and never builds Rust on their machine; a platform with no wheel is refused.
- Every dependency comes from crates.io with its `Cargo.lock` committed (NAT-LOCK, NAT-DEPS), or
  is vendored C++ source in the entry: no git dependency, no other registry, no download.
- A build script or CMake file reaches no network (HC-BUILDNET); native code opens no socket
  unless the entry is a data source or broker whose `hosts` names them (HC-NATIVE-NET).
- The checker builds and tests it (NAT-BUILD): `cargo check`, `cargo clippy -- -D warnings` and `cargo test` (default features, offline, after `cargo fetch --locked`).

## Start

1. Read this file, the repository's `AGENTS.md` and the template's code comments.
2. `make new TYPE=execution TEMPLATE=execution-rust OWNER=<login> SLUG=<slug>`. The owner is your GitHub login in lower
   case. A pull request may only touch folders of its author's login.
3. `make check TYPE=execution ENTRY=execution/<owner>.<slug>` fails on the placeholder rule (ENT-PLACEHOLDER). That is
   expected until step 4 of Build it.

## Build it

1. Change the example behaviour to yours, smallest step first, and keep `make check` green after
   each step.
2. Replace every value that names the example (the vendor, host or market) with yours.
3. Write the tests for what you added.
4. Replace every placeholder: `DESCRIPTION.txt`, the `summary` in `entry.json`, and
   `assets/cover.webp`, `assets/shot-1.webp` and `assets/shot-2.webp` with real 1280x720 images
   of your entry. Write alt texts that say what each image shows.
5. Bump `[project].version` in pyproject.toml and add a CHANGELOG.md line for every change; the catalog workflow adds the version's line from the merge commit.

## Prefer built-ins

- `market`, `limit`, `best-bid-ask`, `twap` and `vwap` ship in the core
  (`vector_trading.services.execution.algos.BUILTIN_ALGOS`). If one of them, or a preset of its
  options, does the job, use it: do not write a new algorithm.
- Reuse the core's types (`Child`, `Slice`, `Send`, `Wait`, `Finish`, `PriceRule`) and its
  rounding to `constraints.step_size`; do not reimplement them.

## Checks

`make check TYPE=execution ENTRY=<folder>` (or `make check` in the entry folder) runs:

- the core checker, `python -m vector_trading.extensions.check`: entry, manifest, syntax,
  contract, hard-coded hosts and orders, secrets;
- pytest: `tests/test_contract.py` runs the core's contract tests on the class; add a test per rule of your plan.

Its rules are listed with their fixtures in the core (`vector_trading/extensions/rules.py`). Each
finding names its rule, file and line. Fix the cause; there is no ignore comment.

## Commands

| Command | Does |
|---|---|
| `make new TYPE=execution TEMPLATE=execution-rust OWNER=<login> SLUG=<slug>` | the entry from its template (repository root) |
| `make check` | every check of this entry (entry folder) |
| `make check-static` | the checks that run none of its code |
| `make build` | the wheel, installed and loaded as `vth plugins install` does |
| `make check` (repository root) | the catalog and every entry your branch changed |

## Do not

- Do not read a clock, the network, a file or an environment variable in the algorithm.
- Do not send an order yourself, and do not import a connector.
- Do not take a built-in name (W-BUILTIN-ALGO warns).
- Do not edit `index.json`: the catalog workflow writes it after the merge.
- Do not touch another owner's folder, `_template/`, `scripts/` or `.github/` in an entry's pull
  request.
- Do not add a secret, a token or a credential anywhere. CI needs none.
- Do not commit a build folder (`target/`, `build/`) or a wheel: the workflow builds the wheels.

## Definition of done

- `make check TYPE=execution ENTRY=<folder>` exits 0 with no placeholder left.
- `make build TYPE=execution ENTRY=<folder>` exits 0.
- Every behaviour you added has a test, and the CHANGELOG.md has its line.
- `git status` shows only files in your entry's folder.

## PR

- One entry per pull request, from a branch of your fork, opened by the owner's login.
- Title: `feat(execution/<owner>.<slug>): <what it adds>`. The body says what it does, which hosts it
  reaches and what it sends there, and pastes the `make check` summary.
- CI (`.github/workflows/check.yml`) runs the same `make check` with no secret. A maintainer
  reviews and merges; the catalog line appears after the merge.
