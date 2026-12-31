---
kind: harness
title: "Claude Code"
summary: "Chat in vth with Claude Code, the coding agent of Anthropic, on your own Claude account."
tags: [vth-community, harness, claude, anthropic]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.0.0": "The first version."
---

Claude Code is the coding agent of Anthropic: a program on your PC that answers questions, reads files and runs
commands. This plugin puts it into the chat of vth (Vector Trading Hub): you type in vth, and Claude Code answers
there. It is for people who have a Claude account or a key for a service that offers Claude.

Anthropic neither made nor approved this plugin.

## What you need

1. The program. vth does not install it for you. On Linux and macOS:

   ```sh
   curl -fsSL https://claude.ai/install.sh | bash
   ```

   On Windows, use the installer in the [setup guide](https://code.claude.com/docs/en/setup).

2. A sign-in, made by you in your own terminal. vth signs in nowhere:

   ```sh
   claude auth login
   ```

   Your browser opens; sign in with your Claude account.

When nobody is signed in, the answer in vth says so, with the words `Not logged in`.

## Install

```sh
vth plugins install equitysi/claude-code
```

## Chat with it

```sh
vth chat send --harness claude "What is a moving average?"
```

In the app, choose **Claude Code** under **Harness** when you start a chat. You see its answer as it is written, its
thinking, each command and tool with its result, and the messages that it sends to other agents. The next message goes
on with the same conversation.

The models are `fable`, `opus`, `sonnet` and `haiku`; a chat starts with `haiku`. The reasoning levels are `low`,
`medium`, `high`, `xhigh` and `max`.

When vth does not find the program, tell it the place: `vth chat harnesses set claude --path /folder/claude`.

## What it sends, and to whom

- Claude Code sends your messages, the files that you attach, what it reads on your PC while it works, and what it
  remembers of the conversation to **Anthropic**. When you set another service in Claude Code, such as Amazon Bedrock,
  Google Vertex AI or a gateway of your company, they go there instead.
- It uses your sign-in, so each message counts on your account and may cost money there.
- The plugin itself sends nothing and contacts nobody.

## What it may do on your PC

- vth starts `claude` with your rights: once for each message, and now and then to ask for its version.
- Claude Code may read and change files and run commands, as in your terminal. Its own settings decide what it may do
  without asking. Nobody can answer its questions during a chat in vth.
- It reads no settings file of Claude Code.
- The plugin never sees your password or your key.

## Limits

- Claude Code gets the folder of each file that you attach. It may read the other files in that folder too.
- The list of models is fixed. For another one, type its name after `--model` in the command.
