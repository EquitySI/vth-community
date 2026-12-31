---
kind: harness
title: "pi"
summary: "Chat in vth with pi, a small coding agent for many model services, on the services you signed in to."
tags: [vth-community, harness, pi]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.0.0": "The first version."
---

pi is a small open source coding agent. Its program `pi` runs on your PC and works with many model services, so you
choose who answers. This plugin puts it into the chat of vth (Vector Trading Hub): you type in vth, and pi answers
there. It is for people who have an account or a key at a model service.

The makers of pi neither made nor approved this plugin.

## What you need

1. The program. vth does not install it for you. On Linux and macOS:

   ```sh
   curl -fsSL https://pi.dev/install.sh | sh
   ```

   With Node.js, also on Windows: `npm install -g --ignore-scripts @earendil-works/pi-coding-agent`. More is on [its
   site](https://pi.dev).

2. A sign-in, made by you in your own terminal. vth signs in nowhere:

   ```sh
   pi auth login anthropic
   ```

   For another model service, put its name in the place of `anthropic`.

When nobody is signed in, the answer in vth says so, with the words `Sign pi in on this PC`.

## Install

```sh
vth plugins install kimnt93/pi
```

## Chat with it

```sh
vth chat send --harness pi "What is a moving average?"
```

In the app, choose **pi** under **Harness** when you start a chat. You see its answer as it is written. The next
message goes on with the same conversation.

The models are those of the services that you signed in to. When you choose none, pi takes the one of its own
settings. The reasoning levels are `off`, `minimal`, `low`, `medium`, `high`, `xhigh` and `max`; a model that does not
think has none.

When vth does not find the program, tell it the place: `vth chat harnesses set pi --path /folder/pi`.

## What it sends, and to whom

- pi sends your messages, what it reads on your PC while it works, and what it remembers of the conversation to **the
  model service of the model that you chose**, one of those that you signed in to in pi.
- It uses your sign-in, so each message counts on your account and may cost money there.
- The plugin itself sends nothing and contacts nobody.

## What it may do on your PC

- vth starts `pi` with your rights: once for each message, and now and then to ask for its version and its list of
  models.
- pi may read and change files and run commands, as in your terminal. Its own settings decide what it may do without
  asking. Nobody can answer its questions during a chat in vth.
- It reads no settings file of pi.
- The plugin never sees your password or your key.

## Limits

- You cannot attach a file. Name its path in your message instead.
- The thinking and the steps between your message and the answer are not shown.
- pi keeps a conversation for one folder. When a chat moves to another folder, start a new chat.
