# AGENTS.md

How an agent works in EquitySI/vth-community, the community catalog of vth. Read `README.md`
for the layout and the catalog. A legacy package's version folder
(`connector/equitysi/connectors/0.1.0`, `execution/equitysi/iceberg/0.2.0`,
`dataset/equitysi/<name>/0.1.0`) has its own `AGENTS.md`: read it before you change that folder.

## Start

- Every entry is `<kind>/<owner>/<name>/`, the kind one of `profile`, `connector`, `dataset`,
  `execution` and `page`: a `README.md` listing (front matter and a markdown description), an
  optional `assets/`, and its code in `src/` (a package: `pyproject.toml` and `tests/` beside it). A
  version is a release tag, never a folder. The entries the catalog already lists still have the
  former folder `<version>/` until #40 and #41; the catalog takes a new entry with `src/` after #40.
- To build or change one entry, read its skill first:
  `<entry>/.agents/skills/<kind>-developer/SKILL.md` (the template's copy is in
  `_template/<kind>/.agents/skills/`), then the entry's `docs/`. They have the contract, the
  built-ins to prefer, the checks and the definition of done for that kind.
- To start a new entry, run `make new TYPE=<kind> OWNER=<login> SLUG=<name>` at the root. Do not
  copy the template by hand. The `demo-<kind>` entries of `equitysi` are worked examples.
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
- Install the tools once: `make install` installs the core from the public EquitySI/vth at
  `CORE_REVISION`, pytest, and jsdom. No credential is needed or allowed.

## Rules

- One entry per pull request, only in the folder of the pull request author's login. `equitysi`
  folders and everything outside the entry folders (`_template/`, `scripts/`, `mk/`, `.github/`,
  `CORE_REVISION`, this file) are the maintainers' (`.github/MAINTAINERS`).
- Never edit `index.json` except to flip `yanked`; the catalog workflow writes it on `main`.
- Never change a released version: raise the version in the manifest, change `src/` and add the
  `changelog` note. Never make or copy a folder named after a version, and never change one that a
  listed entry still has.
- Never add a secret, a token, a credential or a new outbound host that the entry's manifest
  does not declare. CI runs with no secret and `permissions: contents: read`.
- Prefer the core's built-ins (sources, algorithms, venues, profiles, the host API) over new
  code; each skill lists them.
- Keep the ids people already use: a connector id, a source id, an algorithm name or a package
  name of a released version never changes.
- Do not change the money path of a legacy package (`connector/equitysi/connectors`,
  `execution/equitysi/iceberg`) without its own replay tests and a maintainer's review.

## Checks

| Command | Runs |
|---|---|
| `make check TYPE=<kind> ENTRY=<folder>` | one entry: the core checker, its tests, a page in its mock host (an iframe page in jsdom, a worker page in the core's worker mock host) |
| `make check` | the catalog checks and every entry changed since `BASE` (default `origin/main`) |
| `make build TYPE=<kind> ENTRY=<folder>` | the entry built and loaded as `vth plugins install` does |
| `make check-v1` | the version 1 catalog of `BASE` against this tree (the compatibility check) |
| `make check-all` | everything, the legacy packages' gates included (`make install-legacy` first) |

A finding names its rule (`ENT-*`, `MAN-*`, `SYN-*`, `CON-*`, `HC-*`, `SEC-*`), file and line.
The rules live in the core (`vector_trading/extensions/rules.py`); fix the cause, there is no
ignore comment. `CON-PLUGIN` is the core's rule for a page's status calls; the community mock
host reports what it sees when it runs an iframe page under the same id, and the core's worker
mock host when it runs a worker page (it must draw within 2 s and answer its first control). A
worker page also has `HC-WORKER-BUNDLE`, `HC-WORKER-DOM`, `HC-WORKER-BROKER` (`broker.read` in a
worker of an owner other than `equitysi`) and `HC-VIEW`.

## Done

- The commands above exit 0 on the committed head.
- `git status` shows only the files the task names.
- The pull request says what the entry does, which hosts it reaches and what it sends there.
