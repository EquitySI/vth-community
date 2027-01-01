---
kind: harness
title: "Qwen Code"
summary: "Chat in vth with Qwen Code, the coding agent of the Qwen team, on the model service you set in it."
tags: [vth-community, harness, qwen, qwen-code]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.1.0": "The chat shows the thinking of Qwen Code and each tool that it uses, with its result."
  "1.0.0": "The first version."
---

Qwen Code is the coding agent of the Qwen team of Alibaba. Its program `qwen` runs on your PC, answers questions,
reads files and runs commands. This plugin puts it into the chat of vth (Vector Trading Hub): you type in vth, and
Qwen Code answers there. It is for people who have a Qwen account or a key at a model service.

The Qwen team of Alibaba neither made nor approved this plugin.

## What you need

1. The program. vth does not install it for you. On Linux and macOS:

   ```sh
   npm install -g @qwen-code/qwen-code@latest
   ```

   This needs Node.js. Other ways are in its [guide](https://github.com/QwenLM/qwen-code).

2. A sign-in, made by you in your own terminal. vth signs in nowhere:

   ```sh
   qwen
   ```

   In the window that it opens, type `/auth` and choose your account or your model service. Close it with `/quit` when
   you are signed in.

## Install

```sh
vth plugins install kimnt93/qwen-code
```

## Chat with it

```sh
vth chat send --harness qwen "What is a moving average?"
```

In the app, choose **Qwen Code** under **Harness** when you start a chat. You see its answer as it is written, its
thinking when the model has one, and each tool that it uses with its result. A message to another agent is one step
with the reply, and what that agent does by itself is not shown. A command or an agent that runs in the background
shows as running until it ends. A tool that needs your approval fails, because nobody can answer in a chat. One line
says when it tries again because the service does not answer. The next message goes on with the same conversation.

The models are those of your Qwen Code settings, and a chat starts with the one that you chose there. Without any, vth
shows a short fixed list that starts with `coder-model`. There are no reasoning levels to choose.

When vth does not find the program, tell it the place: `vth chat harnesses set qwen --path /folder/qwen`.

## What it sends, and to whom

- Qwen Code sends your messages, what it reads on your PC while it works, and what it remembers of the conversation to
  **the model service in the settings of Qwen Code**: that of Alibaba, or another one that you set there.
- It uses your sign-in, so each message counts on your account and may cost money there.
- The plugin itself sends nothing and contacts nobody.

## What it may do on your PC

- vth starts `qwen` (or `qwen-code`) with your rights: once for each message, and now and then to ask for its version.
- Qwen Code may read and change files and run commands, as in your terminal. Its own settings decide what it may do
  without asking. Nobody can answer its questions during a chat in vth.
- It reads two fields of `~/.qwen/settings.json`: `model.name`, the model that you chose, and the `id` of each model
  under `modelProviders`. It reads no key and no address.
- The plugin never sees your password or your key.

## Limits

- You cannot attach a file. Name its path in your message instead.
