---
kind: harness
title: "oh-my-pi"
summary: "Chat in vth with oh-my-pi, a coding agent for many model services, on the services you signed in to."
tags: [vth-community, harness, omp, oh-my-pi]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "1.0.0": "The first version."
---

oh-my-pi is an open source coding agent. Its program `omp` runs on your PC and works with many model services, so you
choose who answers. This plugin puts it into the chat of vth (Vector Trading Hub): you type in vth, and oh-my-pi
answers there. It is for people who have an account or a key at a model service.

The makers of oh-my-pi neither made nor approved this plugin.

## What you need

1. The program. vth does not install it for you. On Linux and macOS:

   ```sh
   curl -fsSL https://omp.sh/install | sh
   ```

   On Windows, use the installer in its [guide](https://github.com/can1357/oh-my-pi).

2. A sign-in, made by you in your own terminal. vth signs in nowhere:

   ```sh
   omp
   ```

   In the window that it opens, type `/login` and choose your model service. Close it with `/quit` when you are signed
   in.

## Install

```sh
vth plugins install kimnt93/oh-my-pi
```

## Chat with it

```sh
vth chat send --harness omp "What is a moving average?"
```

In the app, choose **oh-my-pi** under **Harness** when you start a chat. You see its answer as it is written, its
thinking, each command, tool and web search with its result, and one line when it tries again because the service does
not answer. The next message goes on with the same conversation.

The models are those that `omp models --json` lists: the models of the services that you signed in to, with the
reasoning levels of each. A chat starts with `gemini-2.5-flash`; choose another model when you have no service with
that one.

When vth does not find the program, tell it the place: `vth chat harnesses set omp --path /folder/omp`.

## What it sends, and to whom

- oh-my-pi sends your messages, what it reads on your PC while it works, and what it remembers of the conversation to
  **the model service of the model that you chose**, one of those that you signed in to in oh-my-pi. A web search goes
  to the search service that oh-my-pi uses.
- It uses your sign-in, so each message counts on your account and may cost money there.
- The plugin itself sends nothing and contacts nobody.

## What it may do on your PC

- vth starts `omp` with your rights: once for each message, and now and then to ask for its version and its list of
  models.
- oh-my-pi may read and change files and run commands, as in your terminal. Its own settings decide what it may do
  without asking. Nobody can answer its questions during a chat in vth.
- It reads no settings file of oh-my-pi.
- The plugin never sees your password or your key.

## Limits

- You cannot attach a file. Name its path in your message instead.
