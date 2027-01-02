# AGENTS.md

How an agent works in EquitySI/vth-community, the community catalog of vth. Read `README.md`
for the layout and the catalog. A legacy package (`connector/equitysi/connectors`,
`execution/equitysi/iceberg`, `dataset/equitysi/<name>`) may have its own `AGENTS.md`: read it before
you change that entry.

## Start

- Every entry is `<kind>/<owner>/<name>/`, the kind one of `profile` (a market profile),
  `execution-profile` (an execution profile), `connector`, `dataset`, `execution` (an execution
  algorithm), `page` and `harness` (a chat harness): a `README.md` (the plugin's page in vth: front
  matter, text and pictures), its code in `src/`, and `tests/`, `docs/` and `assets/`. No folder is
  named after a version.
- An execution profile is not a market profile: it says how one order is worked. Its one file,
  `src/execution-profile.yaml`, holds no code, no host and no credential, names no market profile, and
  has every field written (`none` is a value). The core refuses one that is incomplete or contradicts
  itself. It has no `tests/`.
- To build or change one entry, read its skill first:
  `<entry>/.agents/skills/<kind>-developer/SKILL.md` (the template's copy is in
  `_template/<kind>/.agents/skills/`), then the entry's `docs/`. They have the contract, the
  built-ins to prefer, the checks and the definition of done for that kind.
- To start a new entry, run `make new TYPE=<kind> OWNER=<login> SLUG=<name>` at the root. Do not
  copy the template by hand. The `demo-<kind>` entries of `equitysi` are worked examples; there is none
  of an execution profile yet.
- A page has one of two runtimes, named by `runtime` in its `vth-plugin.json`:
  - `iframe` (the default, the page template): a page in a sandboxed frame, host API 1 to 3,
    DOM, CSS and its own files. `system.read`, `usage.read` and `broker.read` are the official
    owner's only.
  - `worker` (`_template/page/docs/WORKER.md`): one classic script in a Web Worker with no page,
    host API 4, drawn by the host from the view it sends (`vth.view.render`). A worker page of
    any owner may hold `system.read` and `usage.read`; `broker.read` stays the official owner's.
    The reference is `page/kimnt93/system-glance` (its `docs/DEVELOPING.md` is for AI
    contributors).
- A dataset and an execution algorithm are Python only; the core refuses compiled code.
- A chat harness only declares and translates: how the program of a coding agent is started, and what
  its output means. It starts no process, reads no file and no environment, opens no connection and
  handles no key; vth does that. No check starts the program. `tests/turn.py` of an entry runs one
  real turn with the sign-in of the person and at their cost: never run it without their yes. The one
  you may run is that of `harness/equitysi/demo-harness`, whose program is a script in its `tests/`.
- The demo connectors (`connector/equitysi/{binance-demo,okx-sandbox,bybit-sandbox,dnse-sandbox}`) hold
  copies of `shared/`: `_<venue>` below `src/` and `_kit` below `tests/`. Never edit a copy: change
  `shared/<name>/` and run `make vendor`. `make check` compares them byte for byte.
- Install the tools once: `make install` installs the core from the public EquitySI/vth at
  `CORE_REVISION`, pytest, jsdom, and the four `dataset/equitysi/*-market-data` packages, which the
  core needs to read a recipe. No credential is needed or allowed.
  It builds in `~/.cache/vth-community/install-tmp`, not `/tmp`; `VTH_INSTALL_TMPDIR` moves it.

## Rules

- One entry per pull request, only in the folder of the pull request author's login. `equitysi`
  folders and everything outside the entry folders (`shared/`, `_template/`, `scripts/`, `mk/`, `.github/`,
  `CORE_REVISION`, this file) are the maintainers' (`.github/MAINTAINERS`).
- Never edit `index.json` except to flip `yanked`; the catalog workflow writes it on `main`.
- Never change `src/` of a released version: raise the version in the manifest. Never make a folder
  named after a version.
- A name does not repeat its owner (`trading-stats`, not `<owner>-trading-stats`). Two owners may
  use one name.
- Never add a secret, a token, a credential or a new outbound host that the entry's manifest
  does not declare. CI runs with no secret and `permissions: contents: read`.
- Prefer the core's built-ins (sources, algorithms, venues, profiles, the host API) over new
  code; each skill lists them.
- Keep the ids people already use: a connector id, a source id, an algorithm name or a package
  name of a released version never changes.
- Never add a mark to `scripts/logic_known.json` to pass the logic check: fix the entry. A mark is
  the maintainers', needs the link of an open issue, and is never for a new or changed entry nor for
  a check that did not run.
- Do not change the money path of a legacy package (`connector/equitysi/connectors`,
  `execution/equitysi/iceberg`) without its own replay tests and a maintainer's review. The same holds for
  `shared/` and the demo connectors: their requests equal `shared/<venue>/fixtures/requests.json`, which
  is never written again to make a test pass.

## Checks

| Command | Runs |
|---|---|
| `make check TYPE=<kind> ENTRY=<folder>` | one entry: the core checker, the core's logic check for a kind that has rules, its tests, a page in its mock host (an iframe page in jsdom, a worker page in the core's worker mock host) |
| `make check` | the catalog checks and every entry changed since `BASE` (default `origin/main`) |
| `make build TYPE=<kind> ENTRY=<folder>` | the entry built and loaded as `vth plugins install` does |
| `make vendor` | every copy of `shared/` written again from its source |
| `python scripts/save_requests.py --check` | the requests of this repository's demo connectors against the saved ones |
| `make check-connectors` | the gate of `connector/equitysi/connectors` (`make install-connectors` first). `VTH_CORE_WITH_VENUES=<folder>` names a checkout of EquitySI/vth at the last commit with venue code; without it the command prints the commit and how to get it |
| `make check-all` | everything, the legacy packages' gates included (`make install-legacy` first; it needs `VTH_CORE_WITH_VENUES`, as `make check-connectors` does) |

A finding names its rule (`ENT-*`, `MAN-*`, `SYN-*`, `CON-*`, `HC-*`, `SEC-*`), file and line.
The rules live in the core (`vector_trading/extensions/rules.py`); fix the cause, there is no
ignore comment. `CON-PLUGIN` is the core's rule for a page's status calls; the community mock
host reports what it sees when it runs an iframe page under the same id, and the core's worker
mock host when it runs a worker page (it must draw within 2 s and answer its first control). A
worker page also has `HC-WORKER-BUNDLE`, `HC-WORKER-DOM`, `HC-WORKER-BROKER` (`broker.read` in a
worker of an owner other than `equitysi`) and `HC-VIEW`.

`PKG-*` rules come from the core's logic check, `vector_trading/extensions/logic/`, Spec 43:

- `PKG-CON-R1` and `R2`, a connector: the core's contract runs on it, and an order is sent at most
  once. Its suite defines only the members in `CONTRACT_HOOKS`
  (`vector_trading/connectors/contract.py`), such as `make_connector`, and overrides no behaviour.
- `PKG-EXE-R1` to `R3`, an execution algorithm: its answers to drawn orders.
- `PKG-HAR-R1` to `R3`, a chat harness: the same words for the same turn, a reader that never raises and
  ends with one answer or one reason, and nothing asked for that the manifest does not state.
- `PKG-PRO-R1`, a profile: its numbers are in the ranges that the money rules are proved over. A
  number that no rule covers yet is shown as `not claimed` and fails nothing.

A finding gives what broke the rule, the last line the seed that repeats the run. "Not proved" is a
failure too. `STATIC=1` runs no code and proves nothing; a template is not judged. An author writes
no Lean and no TLA+.

## Done

- The commands above exit 0 on the committed head.
- `git status` shows only the files the task names.
- The pull request says what the entry does, which hosts it reaches and what it sends there.
