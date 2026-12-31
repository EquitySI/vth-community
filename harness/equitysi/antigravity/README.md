---
kind: harness
title: "Gemini (Antigravity)"
summary: "Chat in vth with Gemini through Antigravity CLI, the coding agent of Google, on your own Google account."
tags: [vth-community, harness, gemini, antigravity, google]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.0.0": "The first version."
---

Antigravity CLI is the coding agent of Google: a program on your PC, `agy`, that answers with the Gemini models, reads
files and runs commands. This plugin puts it into the chat of vth (Vector Trading Hub): you type in vth, and the agent
answers there. It is for people who have a Google account.

Google neither made nor approved this plugin.

## What you need

1. The program. vth does not install it for you. On Linux and macOS:

   ```sh
   curl -fsSL https://antigravity.google/cli/install.sh | bash
   ```

   On Windows, use the installer in the [install guide](https://antigravity.google/docs/cli/install).

2. A sign-in, made by you in your own terminal. vth signs in nowhere:

   ```sh
   agy login
   ```

   Your browser opens; sign in with your Google account.

## Install

```sh
vth plugins install equitysi/antigravity
```

## Chat with it

```sh
vth chat send --harness agy "What is a moving average?"
```

In the app, choose **Antigravity** under **Harness** when you start a chat. You see its answer as it is written. The
next message goes on with the same conversation.

The models are those that `agy models` lists. A chat starts with `gemini-4-hydrogen-low`, or with the first one of the
list when that model is not in it. The reasoning levels are `low`, `medium`, `high`, `xhigh` and `max`.

When vth does not find the program, tell it the place: `vth chat harnesses set agy --path /folder/agy`.

## Why there is no plugin for Gemini CLI

Google moved its free, Google AI Pro and Google AI Ultra sign-ins from the older Gemini CLI to Antigravity CLI on 18
June 2026 ([its
notice](https://developers.googleblog.com/en/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)).
Gemini CLI stays for companies with an enterprise licence. So this plugin is for Antigravity CLI, and the name
`gemini-cli` stays free for a plugin of somebody who has such a licence.

## What it sends, and to whom

- Gemini (Antigravity) sends your messages, what it reads on your PC while it works, and what it remembers of the
  conversation to **Google**, also when you choose a model of another maker in the list, such as Claude: Google offers
  it there.
- It uses your sign-in, so each message counts on your account and may cost money there.
- The plugin itself sends nothing and contacts nobody.

## What it may do on your PC

- vth starts `agy` with your rights: once for each message, and now and then to ask for its version and its list of
  models.
- Gemini (Antigravity) may read and change files and run commands, as in your terminal. Its own settings decide what
  it may do without asking. Nobody can answer its questions during a chat in vth.
- It reads no settings file of Antigravity.
- The plugin never sees your password or your key.

## Limits

- You cannot attach a file. Name its path in your message instead.
- The steps between your message and the answer, such as commands, are not shown.
