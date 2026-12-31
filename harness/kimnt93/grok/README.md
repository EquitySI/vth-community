---
kind: harness
title: "Grok Build"
summary: "Chat in vth with Grok Build, the coding agent of xAI, on your own Grok account."
tags: [vth-community, harness, grok, xai]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.0.0": "The first version."
---

Grok Build is the coding agent of xAI. Its program `grok` runs on your PC, answers questions, reads files and runs
commands. This plugin puts it into the chat of vth (Vector Trading Hub): you type in vth, and Grok answers there. It
is for people who have a Grok account or an xAI key.

XAI neither made nor approved this plugin.

## What you need

1. The program. vth does not install it for you. On Linux and macOS:

   ```sh
   curl -fsSL https://x.ai/cli/install.sh | bash
   ```

   On Windows, use the installer in the [guide of xAI](https://docs.x.ai/build/overview).

2. A sign-in, made by you in your own terminal. vth signs in nowhere:

   ```sh
   grok login
   ```

   Your browser opens. On a computer without one, use `grok login --device-code`.

## Install

```sh
vth plugins install kimnt93/grok
```

## Chat with it

```sh
vth chat send --harness grok "What is a moving average?"
```

In the app, choose **Grok Build** under **Harness** when you start a chat. You see its answer as it is written. The
next message goes on with the same conversation.

The models are those that `grok models` lists. When you choose none, Grok Build takes the one of its own settings. The
reasoning levels are `none`, `minimal`, `low`, `medium`, `high`, `xhigh` and `max`.

When vth does not find the program, tell it the place: `vth chat harnesses set grok --path /folder/grok`.

## What it sends, and to whom

- Grok Build sends your messages, what it reads on your PC while it works, and what it remembers of the conversation
  to **xAI**. When you added a model of another service in the settings of Grok Build and choose it, they go to that
  service instead.
- It uses your sign-in, so each message counts on your account and may cost money there.
- The plugin itself sends nothing and contacts nobody.

## What it may do on your PC

- vth starts `grok` with your rights: once for each message, and now and then to ask for its version and its list of
  models.
- Grok Build may read and change files and run commands, as in your terminal. Its own settings decide what it may do
  without asking. Nobody can answer its questions during a chat in vth.
- It reads no settings file of Grok Build.
- The plugin never sees your password or your key.

## Limits

- You cannot attach a file. Name its path in your message instead.
- The thinking and the steps between your message and the answer are not shown.
