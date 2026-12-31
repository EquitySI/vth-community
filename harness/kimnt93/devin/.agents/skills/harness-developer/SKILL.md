---
name: harness-developer
description: Build or change a vth community chat harness entry in this folder, from the template to a pull request that `make check` passes. Use when asked to write, fix or release this entry.
---

# harness-developer

## Purpose

A chat harness is the program of a coding agent that a person talks to in the chat of vth. A harness
plugin is a Python package with one class that says how that program is called and what its output
means. vth finds the program, starts it, stops it and keeps the keys. The entry lives in
`harness/<owner>/<name>/` of EquitySI/vth-community. `vth plugins install` installs it after the
repository's checks pass.

## When to use

- You are asked to build, change, fix or release this harness entry.
- You are starting a new harness: run `make new TYPE=harness OWNER=<login> SLUG=<name>` at the
  repository root first. It copies `_template/harness` and writes your identity.

## The contract

Files: `pyproject.toml` (`[tool.vth] kind = "harness"`, one entry point in
`vector_trading.harnesses`), `src/vth/community_<owner_>/<name_>/__init__.py`,
`tests/harness_answers.json` (the saved turns and lists of models), `tests/test_contract.py` and `tests/turn.py`.

- One subclass of `ChatHarness` with `name` (the name of the entry point: lower-case letters, digits,
  hyphens), `display_name` and `programs`.
- `start(turn)` returns a `Start` with the words after the program's name, or a `Failure`.
- `reader(turn)` returns a new reader. Its `line(text)` yields the events of one line; its
  `end(code, errors)` returns one `Answer` or one `Failure`.
- It is pure: the same turn gives the same words, and the same lines give the same events.
- The one module of the core that it imports is `vector_trading.services.chat.harness_contract`.
- Python only: no compiled code (the core's PY-ONLY rule).
- The harness name keeps your login in front: two installed plugins with one harness name both stop
  working. The plugin's own name does not. The names of the core's list, such as `claude` and
  `codex`, belong to the plugins of that list.

The code is in `src/`, and no folder is named after a version: the version is a value in the
manifest.

Every entry also has `README.md`, the plugin's page in vth: YAML front matter (`kind`, `title`, a
`summary` of 140 characters at most, `tags`, `license`, `support_url`, a `changelog` note for every
version, and optional `cover` and `screenshots`, 1280x720) and markdown for the person who installs
the plugin, with pictures from `assets/` where they belong (no HTML, links only `https://`).
`docs/CONTRIBUTING.md` has the layout, the picture limits and the release steps, and
`docs/HARNESS.md` the details of this kind.

## Start

1. Read this file, the repository's `AGENTS.md`, `docs/` and the template's code comments.
2. `make new TYPE=harness OWNER=<login> SLUG=<name>`. The owner is your GitHub login in lower
   case. The name does not repeat it: vth shows `<owner>/<name>`. A pull request may only touch
   folders of its author's login.
3. `make check TYPE=harness ENTRY=harness/<login>/<name>` fails on the placeholder rule
   (ENT-PLACEHOLDER). That is expected until step 8 of Build it.

## Build it

1. **Read the program's own help and output.** You need the words that send one message without a
   question to the person, the words that go on with a conversation, and what it prints and exits
   with when it fails.
2. **Record a few turns** in `tests/harness_answers.json`: an answer, a turn that goes on with a
   conversation, each kind of step, each way it fails. When the program lists its models, save its
   lists too, in `lists`. Write the lines from the program's help, or
   ask the person to run `python tests/turn.py --save-as "an answer" "hello"` in the entry's folder.
   That is a real turn: it costs the person's account a turn and sends what the program sends, so
   never run it without their yes. Take every key, account, name and path out of what you save.
3. **Write `start`**: the words in the order the program wants them, the message through `word_of`.
4. **Write the reader**: one event for each record you know, nothing for any other line, and never an
   exception. Yield `Conversation` only when the program can go on with a turn that was cut off; when
   it cannot, the id goes into `Answer(conversation=...)`, and a stop or a failure changes nothing.
5. **Play the record** with `check_harness`: `tests/test_contract.py` does it. A turn that differs is
   named with what your class gave and what is saved. Change the class, or the saved turn when the
   saved one was wrong.
6. **State it in `pyproject.toml`**: the `programs`, the one `settings` file with its fields (no
   secret), the `models_file` when the program keeps its list of models in a file of its own, the
   `environment` variables you set, and in `sends` what the program sends and to whom. In the class,
   `Settings(..., models=...)` names the fields that hold the name of a model: only these may be long.
   `hosts` stays empty.
7. Write a test for each thing you added.
8. Replace every placeholder mark of the template (ENT-PLACEHOLDER names each file): `sends`, the
   `summary` and every section of `README.md`, and the picture `assets/example.webp`.
9. For a new version, raise `[project].version` in `pyproject.toml`, change `src/`, and add its note
   to `changelog` in `README.md`. After the merge the catalog workflow records that commit as the
   release and tags it.

## Prefer built-ins

- vth finds the program (`programs`, `places`), asks its version, stops it, reads the settings
  fields, keeps the list of models and cleans keys out of texts. Do not write any of that.
- `word_of` guards a message that starts with `-`; `agent_of` finds a message to another agent.
- The sentences of `Failure("exit" | "failed" | "error", detail)` are vth's. Declare one of your own
  only when the person must do something, such as sign in.

## Checks

`make check TYPE=harness ENTRY=<folder>` (or `make check` in the entry folder) runs, offline and
without your program:

- the core checker, `python -m vector_trading.extensions.check`: entry, manifest, syntax with the
  lint of a harness (SYN-LINT), the class with its saved turns and lists (CON-HARNESS), hard-coded values,
  secrets;
- the core's logic check, `python -m vector_trading.extensions.logic`: PKG-HAR-R1 (pure), PKG-HAR-R2
  (the reader never raises, and a turn has one end) and PKG-HAR-R3 (it asks for nothing that the
  manifest does not state). The last line has the seed that repeats the run;
- pytest: `tests/test_contract.py`.

Its rules are listed with their fixtures in the core (`vector_trading/extensions/rules.py`). Each
finding names its rule, file and line. Fix the cause; there is no ignore comment.

## Commands

| Command | Does |
|---|---|
| `make new TYPE=harness OWNER=<login> SLUG=<name>` | the entry from its template (repository root) |
| `make check` | every check of this entry (entry folder) |
| `make check-static` | the checks that run none of its code |
| `make build` | the entry built and loaded as `vth plugins install` does |
| `python tests/turn.py "hello"` | one real turn of the program on this PC, for the author (entry folder) |
| `make check` (repository root) | the catalog and every entry your branch changed |

## Do not

In the class:

- Do not start a process.
- Do not read or write a file.
- Do not open a connection.
- Do not read the environment or a clock.
- Do not handle a key. For a person's own provider you get the name of the variable that holds the
  key (`turn.provider.key_variable`); pass that name on, never a value.

And in the entry:

- Do not save a real turn as it came: no key, account, name or path of a person.
- Do not run `tests/turn.py` in a check or in CI.
- Do not install the plugin into the vth of a person: `vth plugins install` runs only when the person
  types it. `make build` loads the entry as that command does.
- Do not change `src/` of a released version without a new version number, and do not make a folder
  named after a version.
- Do not edit `index.json`: the catalog workflow writes it after the merge.
- Do not touch another owner's folder, `_template/`, `scripts/` or `.github/` in an entry's pull
  request.
- Do not add a secret, a token or a credential anywhere. CI needs none.

## Definition of done

- `make check TYPE=harness ENTRY=<folder>` exits 0 with no placeholder left.
- `make build TYPE=harness ENTRY=<folder>` exits 0.
- Every behaviour you added has a test, and `README.md` has the version's `changelog` note and shows
  the screen as it is now.
- `git status` shows only files in your entry's folder.

## PR

- One entry per pull request, from a branch of your fork, opened by the owner's login.
- Title: `feat(harness/<owner>/<name>): <what it adds>`. The body says what it does, which program
  it starts, what that program sends and to whom, and pastes the `make check` summary.
- CI (`.github/workflows/check.yml`) runs the same `make check` with no secret. A maintainer
  reviews and merges; the catalog line appears after the merge.
