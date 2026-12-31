---
kind: harness
title: "Codex"
summary: "Chat in vth with Codex, the coding agent of OpenAI, on your own ChatGPT account."
tags: [vth-community, harness, codex, openai]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.0.0": "The first version."
---

Codex is the coding agent of OpenAI: a program on your PC that answers questions, reads files, runs commands and
searches the web. This plugin puts it into the chat of vth (Vector Trading Hub): you type in vth, and Codex answers
there. It is for people who have a ChatGPT account or an OpenAI key.

OpenAI neither made nor approved this plugin.

## What you need

1. The program. vth does not install it for you. On Linux and macOS:

   ```sh
   curl -fsSL https://chatgpt.com/codex/install.sh | sh
   ```

   With Node.js, also on Windows: `npm install -g @openai/codex`. More is in its
   [guide](https://github.com/openai/codex).

2. A sign-in, made by you in your own terminal. vth signs in nowhere:

   ```sh
   codex login
   ```

   Your browser opens; sign in with your ChatGPT account.

## Install

```sh
vth plugins install equitysi/codex
```

## Chat with it

```sh
vth chat send --harness codex "What is a moving average?"
```

In the app, choose **Codex** under **Harness** when you start a chat. You see its answer, its thinking, each command,
tool and web search with its result, and one line when it tries again because the service does not answer. The next
message goes on with the same conversation.

The models are those that `codex debug models` lists, with the reasoning levels of each. When that gives no list, vth
shows the one that Codex keeps in a file of its own. A chat starts with the model of your Codex settings, or else with
`gpt-6.1-sol`.

When vth does not find the program, tell it the place: `vth chat harnesses set codex --path /folder/codex`.

## What it sends, and to whom

- Codex sends your messages, the files that you attach, what it reads on your PC while it works, and what it remembers
  of the conversation to **OpenAI**. When you set another model provider in the settings of Codex, they go there
  instead.
- It uses your sign-in, so each message counts on your account and may cost money there.
- The plugin itself sends nothing and contacts nobody.

## What it may do on your PC

- vth starts `codex` with your rights: once for each message, and now and then to ask for its version and its list of
  models.
- Codex may read and change files and run commands, as in your terminal. Its own settings decide what it may do
  without asking. Nobody can answer its questions during a chat in vth.
- It reads one field of `~/.codex/config.toml`, `model`, to show the model that you chose there. When Codex gives no
  list of its models, it reads their names, descriptions, sizes and reasoning levels in `~/.codex/models_cache.json`.
  It reads no key.
- The plugin never sees your password or your key.

## Limits

- Codex takes pictures (PNG, JPG, GIF, WebP) as pictures. It reads any other file by the path in the message.
- A picture whose path has a comma cannot be attached. Rename it first.
- Tokens are counted for the whole conversation. When vth does not know the count before a turn, it shows none for
  that turn.
