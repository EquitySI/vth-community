---
kind: harness
title: "OpenCode"
summary: "Chat in vth with OpenCode, a coding agent for many model services, or for a model on your own PC."
tags: [vth-community, harness, opencode]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.0.0": "The first version."
---

OpenCode is an open source coding agent. Its program `opencode` runs on your PC and works with many model services, so
you choose who answers. This plugin puts it into the chat of vth (Vector Trading Hub): you type in vth, and OpenCode
answers there. It can also use a model service of your own, such as one that runs on your PC.

The makers of OpenCode neither made nor approved this plugin.

## What you need

1. The program. vth does not install it for you. On Linux and macOS:

   ```sh
   curl -fsSL https://opencode.ai/v2/install | bash
   ```

   Other ways, also for Windows, are in its [guide](https://opencode.ai/docs).

2. A sign-in, made by you in your own terminal. vth signs in nowhere:

   ```sh
   opencode auth login
   ```

   Choose your model service there. The free models of OpenCode are in the list without that.

## Install

```sh
vth plugins install kimnt93/opencode
```

## Chat with it

```sh
vth chat send --harness opencode "What is a moving average?"
```

In the app, choose **opencode** under **Harness** when you start a chat. You see its answer when OpenCode has finished
a part of it; a short answer comes in one piece. The next message goes on with the same conversation.

The models are those that `opencode models` lists. A chat starts with `opencode/big-pickle` while that is in the list.
The reasoning levels are `low`, `medium` and `high`. Not every model has them: OpenCode then answers with an error.

When vth does not find the program, tell it the place: `vth chat harnesses set opencode --path /folder/opencode`.

## Your own model service

OpenCode can use any service that speaks the API of OpenAI, such as a model server on your PC. Tell vth its name and
its address in your own terminal:

```sh
vth chat harnesses set opencode --provider-name my-models --provider-url https://llm.example.com/v1
vth chat send --harness opencode --model my-models/llama3 "hello"
```

The address must start with `https`; only a server on your PC may use `http`. When the service needs a key, save the
key as a secret in vth and add `--provider-key-secret NAME`, the name of that secret. vth gives the key to OpenCode in
one variable, `VT_PROVIDER_API_KEY`, for that one message. The plugin gets only the name of the variable and never the
key. It hands your provider to OpenCode in the variable `OPENCODE_CONFIG_CONTENT`, and your own OpenCode settings stay
as they are.

## What it sends, and to whom

- OpenCode sends your messages, what it reads on your PC while it works, and what it remembers of the conversation to
  **the model service of the model that you chose**. The models whose name starts with `opencode/` are those of
  OpenCode's own service. A model of your custom provider goes to the address that you set, and to no other.
- It uses your sign-in, so each message counts on your account and may cost money there.
- The plugin itself sends nothing and contacts nobody.

## What it may do on your PC

- vth starts `opencode` with your rights: once for each message, and now and then to ask for its version and its list
  of models.
- OpenCode may read and change files and run commands, as in your terminal. Its own settings decide what it may do
  without asking. Nobody can answer its questions during a chat in vth.
- It reads no settings file of OpenCode.
- The plugin never sees your password or your key.

## Limits

- You cannot attach a file. Name its path in your message instead.
- The steps between your message and the answer are not shown.
