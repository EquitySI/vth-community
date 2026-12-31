---
kind: harness
title: "Demo harness"
summary: "A demo chat harness: chat in vth with a small script that repeats your message. No account, no network."
tags: [vth-community, harness, demo]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "0.1.0": "The first version."
---

Demo harness is an example of a chat harness entry: a Python package with one class that tells vth how
to call a program, `demo-agent`, and what its output means. The program is a small script that repeats
your message. Use it to see how a chat harness works before you write one for a real program.

## What you need

The script [`demo-agent`](https://github.com/EquitySI/vth-community/blob/main/harness/equitysi/demo-harness/tests/demo-agent),
which vth does not install. It needs Python 3 on Linux or macOS. Save it as `demo-agent` in a folder
that is on your `PATH`, such as `~/.local/bin`, and allow it to run:

```sh
chmod +x ~/.local/bin/demo-agent
demo-agent --version
```

There is no account to sign in to.

## Install

```sh
vth plugins install equitysi/demo-harness
```

## Chat with it

```sh
vth chat send --harness equitysi-demo-harness "hello"
```

It answers `hello`. In the app, choose **Demo agent** under **Harness** when you start a chat. Three messages show what else
a program may print: `/steps` shows a thinking step and a tool step, `/fail` ends with an error, and
`/signed-out` gives the answer of a program that nobody is signed in to.

## What it sends, and to whom

Nothing. The script opens no connection, and the plugin contacts nobody.

## What it may do on your PC

vth starts `demo-agent` with your rights, once for each message. vth reads one field, `model`, of
`~/.demo-agent/settings.json` when you made that file: `{"model": "demo-2"}`.

## Build your own

Start from the template: `make new TYPE=harness` in
[EquitySI/vth-community](https://github.com/EquitySI/vth-community). Its `docs/HARNESS.md` leads you
through it.
