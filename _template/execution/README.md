---
kind: execution
title: "My execution"
summary: "vth-template-placeholder: one line that says what my execution does (140 characters at most)."
tags: [vth-community, execution]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "0.1.0": "The first version."
---

vth-template-placeholder: replace this description with your entry's own: what it does, which
hosts it reaches and what it sends there, what it needs and what it does not do.

## What this is

An execution plugin is a Python package with one execution algorithm: it splits a parent order into
child orders over time. The runtime of vth sends the children; the algorithm only decides.

This folder is the template of a execution in the community catalog of vth. Its listing is this
file: the front matter above (kind, title, summary, tags, license, support URL, a change log note
for every version, and an optional cover and screenshots in `assets/`) and this markdown
description. The code is in `src/`, with `pyproject.toml` and `tests/` beside it. A version is a
release tag, never a folder. Entries the catalog already lists keep the former version folder until
EquitySI/vth-community#40 and #41; the catalog takes a new entry with `src/` after #40.

## How to contribute

1. Fork EquitySI/vth-community and run `make install` at the root once.
2. Run `make new TYPE=execution OWNER=LOGIN SLUG=NAME` at the root. LOGIN is your GitHub login in
   lower case and NAME the entry's name. It copies this template to `execution/LOGIN/NAME/` and writes your identity everywhere the example one stood.
3. Build the entry in `src/`, smallest step first, with a test for each behaviour.
4. Replace every `vth-template-placeholder` mark: the summary and this description.
5. Run `make check TYPE=execution ENTRY=execution/LOGIN/NAME` and `make build` with the same
   arguments until both exit 0.
6. Open one pull request with only your entry's folder. Say what it does, which hosts it reaches
   and what it sends there.

`docs/` holds the guides of this kind, and `.agents/skills/execution-developer/SKILL.md` the contract
and the checks for an agent.
