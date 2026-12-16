# AGENTS.md

How an agent works in EquitySI/vth-community, the community catalog of vth. Read `README.md`
for the layout and the catalog. A legacy package's folder (`broker/connectors`, `execution/exec`,
`data/<name>`) has its own `AGENTS.md`: read it before you change that folder.

## Start

- To build or change one entry, read its skill first:
  `<entry>/.agents/skills/<type>-developer/SKILL.md` (the template's copy is in
  `_template/<type>/.agents/skills/`). It has the contract, the built-ins to prefer, the checks
  and the definition of done for that type.
- To start a new entry, run `make new TYPE=<type> OWNER=<login> SLUG=<slug>` at the root. Do not
  copy the template by hand.
- A plugin has one of two runtimes, named by `runtime` in its `vth-plugin.json`:
  - `iframe` (the default, `make new TYPE=plugin`, skill `plugin-developer`): a page in a
    sandboxed frame, host API 1 to 3, DOM, CSS and its own files. `system.read`, `usage.read` and
    `broker.read` are the official owner's only.
  - `worker` (`make new TYPE=plugin RUNTIME=worker`, skill `plugin-worker-developer`): one
    classic script in a Web Worker with no page, host API 4, drawn by the host from the view it
    sends (`vth.view.render`). A worker plugin of any owner may hold `system.read` and
    `usage.read`; `broker.read` stays the official owner's. The reference is
    `plugins/kimnt93/system-glance` (its `README.md` is for AI contributors).
- Install the tools once: `make install` installs the core from the public EquitySI/vth at
  `CORE_REVISION`, pytest, and jsdom. No credential is needed or allowed.

## Rules

- One entry per pull request, only in the folder of the pull request author's login. `equitysi`
  folders and everything outside the entry folders (`_template/`, `scripts/`, `mk/`, `.github/`,
  `CORE_REVISION`, this file) are the maintainers' (`.github/MAINTAINERS`).
- Never edit `index.json` except to flip `yanked`; the catalog workflow writes it on `main`.
- Never change a released version folder of a plugin, profile or dataset: add a new one.
- Never add a secret, a token, a credential or a new outbound host that the entry's manifest
  does not declare. CI runs with no secret and `permissions: contents: read`.
- Prefer the core's built-ins (sources, algorithms, venues, profiles, the host API) over new
  code; each skill lists them.
- Do not change the money path of a legacy package (`broker/connectors`, `execution/exec`)
  without its own replay tests and a maintainer's review.

## Checks

| Command | Runs |
|---|---|
| `make check TYPE=<type> ENTRY=<folder>` | one entry: the core checker, its tests, a plugin in its mock host (an iframe plugin in jsdom, a worker plugin in the core's worker mock host) |
| `make check` | the catalog checks and every entry changed since `BASE` (default `origin/main`) |
| `make build TYPE=<type> ENTRY=<folder>` | the entry built and loaded as `vth plugins install` does |
| `make check-all` | everything, the legacy packages' gates included (`make install-legacy` first) |

A finding names its rule (`ENT-*`, `MAN-*`, `SYN-*`, `CON-*`, `HC-*`, `SEC-*`), file and line.
The rules live in the core (`vector_trading/extensions/rules.py`); fix the cause, there is no
ignore comment. `CON-PLUGIN` is the core's rule for a plugin's status calls; the community mock
host reports what it sees when it runs an iframe plugin's page under the same id, and the core's
worker mock host when it runs a worker plugin (it must draw within 2 s and answer its first
control). A worker plugin also has `HC-WORKER-BUNDLE`, `HC-WORKER-DOM`, `HC-WORKER-BROKER`
(`broker.read` in a worker of an owner other than `equitysi`) and `HC-VIEW`.

## Done

- The commands above exit 0 on the committed head.
- `git status` shows only the files the task names.
- The pull request says what the entry does, which hosts it reaches and what it sends there.
