# Contributing an execution profile

An execution profile is one file that says how an order is worked: the algorithm, the timing, the
price, the sizes and the age of the data. It holds no code, no host and no credential. It is not a
market profile (`profile/<owner>/<name>/`), which describes the fees, lots and hours of a market.

## The layout

```
execution-profile/<owner>/<name>/
  README.md        the plugin's page in vth: front matter, text and pictures
  LICENSE          the licence of the file and the texts
  assets/          the pictures
  src/             execution-profile.yaml, the file with the version, and nothing else
  docs/            guides for people
  .agents/skills/  the skill for an agent
  Makefile         make check, make check-static, make build in this folder
```

No folder is named after a version: the version is a value in the file.

The owner is your GitHub login in lower case. A pull request may only touch folders of its author's
login, and holds one entry.

## The name

Name the plugin for how it works an order, without your login: `calm-open`, not
`your-login-calm-open`. vth shows `<owner>/<name>`, so the owner is there already. The `id` in the
file is the name of the folder. Another owner may use the same name. You may not use one name for two
kinds.

## Start

1. Fork EquitySI/vth-community and run `make install` at the root once.
2. Run `make new TYPE=execution-profile OWNER=LOGIN SLUG=NAME` at the root. It copies the template to
   `execution-profile/LOGIN/NAME/` and writes your identity in it.
3. Write the rules in `src/execution-profile.yaml` (`docs/EXECUTION_PROFILE.md`).
4. Write `README.md` for the person who installs the plugin, and put your own pictures in `assets/`.
   Replace every placeholder of the template; `make check` names each file that still holds one
   (ENT-PLACEHOLDER).
5. Run `make check` and `make build` in the entry's folder until both exit 0.
6. Open one pull request with only your entry's folder.

## README.md

It is the plugin's page in vth. It starts with YAML front matter:

| Key | Holds |
|---|---|
| `kind` | `execution-profile` |
| `title` | the name people see |
| `summary` | one line, 140 characters at most |
| `tags` | 1 to 8 tags of `[a-z0-9-]`; `vth-community` is one of them |
| `license` | an SPDX id the catalog accepts, such as `MIT` |
| `support_url` | where people ask for help (an `https://` URL) |
| `changelog` | a note for every version, the version quoted (`"1.0.0": ...`) |
| `cover`, `screenshots` | optional pictures for the list: `{file: assets/<name>.webp, alt: "..."}`, 1280x720 |
| `repository` | optional: the plugin's own repository, `https://github.com/<login>/<name>` |
| `former_names` | optional: names this plugin or its repository had before, so that the old name still finds it |

The text below it is markdown for the person who installs the plugin.

- A picture stands where you write it, alone on its line: `![what it shows](assets/<file>)`.
- A picture lies directly in `assets/`. It is a PNG, JPEG or WebP, not animated, of at most 400 KB
  and 4,096 pixels a side. A README has at most 12, and an entry at most 3 MB of pictures.
- No HTML, no picture from another address, links only to `https://`.
- vth shows the README and the pictures of the release. People see a fix of the README with the next
  release.
- No promise of a result and no number that you did not measure.

## Release a version

1. Raise `version` in `src/execution-profile.yaml`.
2. Change the file.
3. Add the version's note to `changelog` in `README.md`.
4. Merge. That commit is the release. The catalog workflow writes it to `index.json` and sets the
   tag `execution-profile/<owner>/<name>/v<version>`.

A released version never changes, not one byte, also not a comment: `make check` refuses it. An
update stores the new version beside the old one and changes no order by itself. Every release stays
installable with `vth plugins install <owner>/<name> --version <version>`.

## Your own repository

A plugin may live in a repository of its own. The example repositories, such as
`kimnt93/trading-stats`, show how one checks itself.

- The repository has the plugin's name, without your login.
- Its root holds what the entry's folder holds here.
- A release is the tag `v<version>`, with a GitHub release for people. The tag equals the version in
  the file, and it never moves.
- To yank a release, add the tag `yanked/v<version>`. Never delete a release tag.
- Its CI checks out the whole history (`fetch-depth: 0`), so that the check can compare with the
  released tag.
- The topic `vth-community` lets the catalog's collector find it.

## Checks

| Command | Runs |
|---|---|
| `make check TYPE=execution-profile ENTRY=<folder>` | the core checker, with the reader of vth over the file |
| `make check-static` (in the entry folder) | the same: the entry holds no code to run |
| `make build TYPE=execution-profile ENTRY=<folder>` | the file read as `vth plugins install` reads it |

A finding names its rule (`ENT-*`, `MAN-*`, `HC-*`, `SEC-*`), file and line. `MAN-PARSE` names the
field of a file that vth would refuse. Fix the cause; there is no ignore comment.

## The pull request

Title it `feat(execution-profile/<owner>/<name>): <what it adds>`. The body says how the profile
works an order, that it reaches no host and sends nothing, and pastes the `make check` summary. CI
runs the same checks with no secret. A maintainer reviews and merges; the catalog line appears after
the merge.
