---
kind: harness
title: "Devin"
summary: "Chat in vth with Devin, the coding agent of Cognition, on your own Devin account."
tags: [vth-community, harness, devin, cognition]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.0.0": "The first version."
---

Devin is the coding agent of Cognition. Its program `devin` runs on your PC, answers questions, reads files and runs
commands. This plugin puts it into the chat of vth (Vector Trading Hub): you type in vth, and Devin answers there. It
is for people who have a Devin account.

Cognition neither made nor approved this plugin.

## What you need

1. The program. vth does not install it for you. On Linux and macOS:

   ```sh
   curl -fsSL https://cli.devin.ai/install.sh | bash
   ```

   On Windows, use the installer in the [guide of Devin](https://docs.devin.ai/cli).

2. A sign-in, made by you in your own terminal. vth signs in nowhere:

   ```sh
   devin auth login
   ```

   Your browser opens; sign in with your Devin account.

When nobody is signed in, the answer in vth says so, with the words `Devin is not logged in. Run 'devin auth login' to
authenticate.`.

## Install

```sh
vth plugins install kimnt93/devin
```

## Chat with it

```sh
vth chat send --harness devin "What is a moving average?"
```

In the app, choose **Devin** under **Harness** when you start a chat. You see its answer, line by line. The next
message goes on with the same conversation.

The models are those that `devin models list` lists. A chat starts with `claude-sonnet-4`. There are no reasoning
levels to choose.

When vth does not find the program, tell it the place: `vth chat harnesses set devin --path /folder/devin`.

## What it sends, and to whom

- Devin sends your messages, what it reads on your PC while it works, and what it remembers of the conversation to
  **Cognition**, which runs the model that you chose or passes them to the maker of that model.
- It uses your sign-in, so each message counts on your account and may cost money there.
- The plugin itself sends nothing and contacts nobody.

## What it may do on your PC

- vth starts `devin` with your rights: once for each message, and now and then to ask for its version and its list of
  models.
- Devin may read and change files and run commands, as in your terminal. Its own settings decide what it may do
  without asking. Nobody can answer its questions during a chat in vth.
- It reads no settings file of Devin.
- The plugin never sees your password or your key.

## Limits

- You cannot attach a file. Name its path in your message instead.
- The steps between your message and the answer are not shown.
- A chat without a folder of its own works in `~/.local/share/devin`. vth makes that folder when it is missing.
- vth starts Devin with `--respect-workspace-trust false`, because nobody can answer its question about a new folder
  in a chat. So Devin does not ask whether you trust the folder of the chat.
