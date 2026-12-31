# Writing a chat harness

A **chat harness** is the program of a coding agent, such as one you start in a terminal and talk to.
With a harness plugin a person talks to that program in vth instead: in the web page, in the apps
and with `vth chat send`.

Your plugin is one Python class, a `ChatHarness`. It answers two questions:

1. **How is the program called?** `start(turn)` gives the words after the program's name.
2. **What does its output mean?** `reader(turn)` gives a reader. Its `line(text)` says what one line of
   output means, and its `end(code, errors)` says how the turn ended.

vth does the rest: it finds the program, starts it, reads it, stops it with everything it started, and
keeps the keys. So the class never does these things:

| Never | Because |
|---|---|
| start a process | vth starts and stops the program |
| read or write a file | vth reads the settings fields that you name, and gives them to you |
| open a connection | the program talks to its own service |
| read the environment or a clock | the same turn must give the same words |
| handle a key | for a person's own provider you get the **name** of the variable that holds the key, never the key |

`make check` reads your source and refuses an import that does one of them. It is a review, not a
wall: a plugin is code that runs with the rights of the person who installs it.

## 1. Look at the program first

Find these three in the program's own help and output:

- the words that send one message, ask the person nothing and print the answer as lines, such as
  `my-agent run --json "hello"`;
- the words that go on with a conversation, and the record that names the id of the conversation;
- what it prints, and which exit code it gives, when it fails, also when nobody is signed in.

vth never signs in to a program. A person does that once, with the program itself.

## 2. Record a few turns

`tests/harness_answers.json` holds saved turns: what went in, what the program printed, and what
your class makes of it. The check plays them against your class, so nobody needs your program or an
account to test the plugin.

`tests/turn.py` runs one **real** turn of the program on your PC, with vth's own runner. The turn costs
what a turn of that program costs, and the program sends what it always sends. From the entry's folder,
with the Python that `make install` filled:

```sh
python tests/turn.py "Say hello in one word."
python tests/turn.py --save-as "an answer" "Say hello in one word."
```

The first command prints the events that vth would show. The second prints the same turn as an item
for `turns` in the file. `--program FILE` names a program that is not on `PATH`, `--conversation ID` goes
on with a conversation.

**Clean an item before you save it.** This repository is public: no key, account, name or path of a person
belongs in the file. You may also write the lines by hand.

Save at least: an answer, a turn that goes on with a conversation, each kind of step your program
prints, and each way it fails.

| Field of a turn | Holds |
|---|---|
| `turn` | what goes in: `message`, and if you want `model`, `effort`, `conversation_id`, `extra_words`, `files` |
| `output`, `errors`, `exit_code` | what the program printed, one record or text for each line, and its exit code |
| `home` | the text of the settings file, by its path: `{".my-agent/settings.json": "{\"model\": \"my-2\"}"}` |
| `words`, `environment`, `folder` | how the program was called |
| `opened`, `events`, `failure` | the ids that `Conversation` told while the turn ran, the events, and the one error or `null` |

When your program lists its models, save its lists too, in `lists` beside `turns`: a list, a list of a person
with a model of their own in the settings, no list, and what it prints when nobody is signed in.

| Field of a list | Holds |
|---|---|
| `models`, `errors`, `exit_code` | what the program printed when it was asked for its models |
| `home` | files of the home by their path: the settings file, and the file of `models_file` |
| `harness_home` | the folder below the home that `--harness-home` names |
| `efforts_of` | the models whose efforts are asked; `null` for a turn that names no model |
| `words`, `environment` | how the program was asked |
| `source`, `items`, `efforts` | what vth shows: `live` or `static`, the models with their default, and the efforts |
| `says` | a piece of the reason that is shown when there is no list |

## 3. Write `start`

A `Turn` has the message, and the model, effort, conversation id, files and extra words when the
person chose some. Give the words in the order the program wants them. Put the message through
`word_of`: it keeps a message that starts with `-` from being read as an option.

`models_of(settings)` gets the fields that you name in `settings`, from the program's own settings file. Give the
model that the file names, so that vth shows the right default. Delete it when you read no settings.

Say in `Settings(..., models=("model",))` which of the fields hold the **name of a model**. vth leaves a long value
out, because it could be a key, but the name of a model may be long, such as
`accounts/x/models/qwen3-coder-480b-a35b-instruct`. A name that starts like a key is never taken.

When the program needs a variable, name it in `environment` of the class and of
`[tool.vth.harness]`, and set it in `Start(words, {"NAME": "value"})`.

### When your program lists its models

`models_words` are the words that print the list, and `parse_models(output)` reads it. `models` of the class are
shown when there is no list.

| Say | When |
|---|---|
| `Model(id, efforts=("low", "high"))` | the program says which efforts this model takes |
| `Model(id, efforts=())` | the program says that it takes none |
| `Model(id)` | the program does not say it: the model gets the `efforts` of your class |
| `Model(id, is_default=True)` | the program calls it its default: it counts when neither the settings nor `default_model` name one |
| `lists_efforts = False` | the list never says which efforts a model takes; vth then starts nothing to ask |
| `models_limit = 20` | the list takes longer than 10 seconds; at most 60 |
| `no_models(output, errors)` | the program says why it lists none, such as that nobody is signed in: give the `Failure`, else `None` |
| `models_file = Settings(...)` | the program keeps the same list in a file, in the folder of `settings` |

vth reads the `models_file` only when the command gives no list. `parse_models` then gets the fields that you
declared, each in its place, as JSON text, and never the file. In a field, `*` stands for every entry of a list:
`models.*.id`, `models.*.efforts.*`.

## 4. Write the reader

`line` gets one line and yields what it means:

| Yield | For |
|---|---|
| `Text(text)` | the next piece of the answer |
| `Thinking(text, key)` | a thinking step; the same key again replaces it |
| `Tool(key, name, input, state, output)` | a tool step: once when it starts, once with its output, under one key |
| `Agent(key, name, text, state, output)` | a message to another agent; `agent_of(command)` finds one in a shell command |
| `Notice(message)` | one line for the person, such as that the program tries again |
| `Conversation(id)` | the id of this conversation, at once; the next turn gets it also after a stop or a failure |
| `Usage(tokens)` | the tokens so far |
| `Connection(reached)` | whether the program reaches its service |
| `End(failure)` | end the turn now; vth stops the program |

Yield nothing for a line you do not know, and **never raise**: a program prints new records after an
update, prints warnings between them, and may be cut off in the middle of one.

**Where the id of the conversation goes.** Yield `Conversation` only when your program can go on with a turn that
was cut off. When it cannot, yield none and give the id at the end, in `Answer(conversation=id)`: a turn that was
stopped or failed has no `Answer`, so the chat stays on the conversation it had. Told too early, an id that the
program does not know is asked for again in every later message, and each of them fails.

`end` gives exactly one `Answer()` or one `Failure`:

- `Failure("exit", detail)` shows "exited with code N" and the detail, which is text of the program;
- `Failure(sentence=...)` names one of your own `sentences`. It is the only text of a failure that vth
  stores. Put the one that means "nobody is signed in" in `sign_in_sentences` too.

## 5. State it in `pyproject.toml`

A person reads this before they say yes to the install:

- `programs` in `[tool.vth.harness]`: each program that may be started;
- `settings`: the one settings file of the program that vth reads for you, and the fields of it. Name
  no field that holds a secret; the check refuses one. Delete the line when you read none;
- `models_file`, written like `settings`: the file where the program keeps its list of models, and the fields of it;
- `environment`: each variable that you set for the program;
- `sends` in `[tool.vth]`: what the **program** sends, and to whom, in one line of 300 characters at most;
- `hosts` stays empty, because the class contacts nobody.

The class may ask for nothing that this file does not state.

## 6. Check it

`make check` in the entry's folder runs offline and starts no program of yours. It reads the source
(`SYN-LINT`), plays the saved turns and lists (`CON-HARNESS`), and then proves three rules with turns and damaged
output of its own:

| Rule | Says |
|---|---|
| `PKG-HAR-R1` | the same turn gives the same words, and the same lines the same events, in two fresh processes |
| `PKG-HAR-R2` | whatever the program prints, cut anywhere, the reader never raises, and the turn ends with one answer or one error |
| `PKG-HAR-R3` | the class asks for nothing that the manifest does not state |

## 7. Try it in vth

Type these yourself, in a terminal at the repository root: `vth plugins install` and `remove` take no order from
a program or an agent. `--dry-run` shows what a person reads before the yes, and installs nothing:

```sh
vth plugins install your-login/my-harness --path harness/your-login/my-harness --dry-run
vth plugins install your-login/my-harness --path harness/your-login/my-harness
vth chat harnesses list
vth chat send --harness your-login-my-harness "hello"
```

The last command is a real turn. `vth plugins remove your-login/my-harness` takes the plugin away again.
