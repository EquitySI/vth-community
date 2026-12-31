"""`opencode`: the program `opencode` in the chat of vth (Spec 29 section 10).

The class says how the program is called for one message (`start`) and what its output means
(`Records`). It is pure: it starts no process, opens no file and no connection, and reads no
environment and no clock. vth finds the program, starts it, stops it and keeps the keys.

A model `<name>/<id>` of the person's custom provider runs with `--standalone`: opencode reads the
provider from the variable `OPENCODE_CONFIG_CONTENT`, which names the variable that holds the key and
never the key itself. Both are only in the environment of that run, which ends with it. A run without
`--standalone` goes to the background service of opencode, which would not see them.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping
from typing import Any

from vector_trading.services.chat.harness_contract import (
    Answer,
    ChatHarness,
    End,
    Event,
    Failure,
    Model,
    Provider,
    Start,
    Text,
    Turn,
)

__all__ = ["OpenCode"]

#: The variable that opencode reads a configuration from.
CONFIG = "OPENCODE_CONFIG_CONTENT"
#: The types of an error that are safe to repeat: a plain word, nothing of the service's own text.
ERROR_TYPE = re.compile(r"[a-z][a-z0-9._-]{0,39}")
#: The colours and cursor moves of a terminal.
TERMINAL = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]*")
#: The names a conversation id has in the records.
SESSION = ("sessionID", "sessionId", "session_id")


def provider_of(turn: Turn) -> Provider | None:
    """The custom provider, when the model of the turn is one of its own."""
    if turn.provider is None:
        return None
    name, _, model = (turn.model or "").partition("/")
    return turn.provider if name == turn.provider.name and model.split("#", 1)[0] else None


def configuration(provider: Provider, model: str) -> str:
    """The configuration of a turn on `model` (`<name>/<id>`): this one provider with this one model.
    The key stands in it as `{env:NAME}`, which opencode reads from its own environment."""
    short = model.split("#", 1)[0].split("/", 1)[1]
    options = {"baseURL": provider.base_url}
    if provider.key_variable is not None:
        options["apiKey"] = "{env:" + provider.key_variable + "}"
    block = {
        "npm": "@ai-sdk/openai-compatible",
        "name": provider.name,
        "options": options,
        "models": {short: {"name": short}},
    }
    return json.dumps({"provider": {provider.name: block}}, sort_keys=True)


def _table(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, dict) else {}


class Records:
    """The output of one turn. vth makes a new one for every turn."""

    def __init__(self, turn: Turn) -> None:
        #: The id for the next turn. It is told with the answer: the program cannot go on with a
        #: turn that was cut off, so after a stop or a failure the chat stays where it was.
        self._conversation = turn.conversation_id
        self._provider = provider_of(turn)
        self._text = ""
        #: A part is printed again as a whole when it grows, so what was shown of it is kept.
        self._parts: dict[str, str] = {}
        self._usage: dict[str, Any] = {}
        #: What the program says went wrong; an empty text is an error without a reason.
        self._error: str | None = None

    def line(self, text: str) -> Iterator[Event]:
        for part in text.split("\r"):
            try:
                record = json.loads(part.strip().lstrip("\ufeff"))
            except (ValueError, RecursionError):
                continue
            if isinstance(record, dict):
                yield from self._record(record)

    def _record(self, record: Mapping[str, Any]) -> Iterator[Event]:
        if not self._conversation:
            named = (record.get(key) or _table(record.get("part")).get(key) for key in SESSION)
            if conversation := next(filter(None, named), None):
                self._conversation = str(conversation)
        if piece := self._piece(record):
            self._text += piece
            yield Text(piece)
        kind, error = record.get("type"), record.get("error")
        if kind == "step_finish":
            self._step(_table(record.get("part")))
        elif kind == "retry" and self._provider is not None:
            # opencode tries a service that does not answer again for minutes; the turn ends here.
            why = _table(error).get("type")
            told = why if isinstance(why, str) and ERROR_TYPE.fullmatch(why) else "unknown"
            name = self._provider.name
            said = f"the provider '{name}' did not answer at its base URL ({told})"
            yield End(Failure("failed", said))
        elif kind == "error":
            if isinstance(error, dict):
                error = error.get("message") or error.get("type") or error
            self._error = str(error) if error else self._error or ""
        self._usage |= _table(record.get("usage"))

    def _piece(self, record: Mapping[str, Any]) -> str:
        """The new text in a record; an empty one when it has none."""
        kind, part = record.get("type"), record.get("part")
        if kind in ("text", "message", "assistant"):
            if isinstance(part, dict):
                return str(part["delta"]) if part.get("delta") else self._grown(part)
            return str(record.get("delta") or record.get("text") or "")
        if kind in ("delta", "text_delta"):
            return str(record.get("text") or record.get("delta") or "")
        event = _table(record.get("event"))
        if kind == "stream_event" and event.get("type") == "content_block_delta":
            delta = _table(event.get("delta"))
            return str(delta.get("text") or "") if delta.get("type") == "text_delta" else ""
        return ""

    def _grown(self, part: Mapping[str, Any]) -> str:
        """What a part has now that it did not have before."""
        text, key = str(part.get("text") or ""), str(part.get("id") or "")
        if not key or part.get("text") is None:
            return text
        before, self._parts[key] = self._parts.get(key, ""), text
        return text[len(before) :] if text.startswith(before) else text

    def _step(self, part: Mapping[str, Any]) -> None:
        """The tokens and the cost of the step that ended."""
        tokens = part.get("tokens")
        if isinstance(tokens, dict):
            self._usage["input_tokens"] = tokens.get("input", 0)
            self._usage["output_tokens"] = tokens.get("output", 0)
            if "reasoning" in tokens:
                self._usage["reasoning_tokens"] = tokens["reasoning"]
            if isinstance(cache := tokens.get("cache"), dict):
                self._usage["cache_read_tokens"] = cache.get("read", 0)
                self._usage["cache_write_tokens"] = cache.get("write", 0)
        if "cost" in part:
            self._usage["cost"] = part["cost"]

    def end(self, code: int, errors: str) -> Answer | Failure:
        if code != 0 or self._error is not None:
            return Failure("exit", errors or self._error or self._text)
        return Answer(self._text, self._usage or None, conversation=self._conversation)


class OpenCode(ChatHarness):
    """opencode, `opencode run`."""

    name = "opencode"
    display_name = "opencode"
    programs = ("opencode",)
    places = ("~/.opencode/bin/opencode", "~/.opencode/bin/opencode.exe")
    models_words = ("models",)
    # The default is the free model below while `opencode models` lists it, else the first one of
    # opencode's own service, else the first one of the list.
    live_default = True
    default_model = "opencode/big-pickle"
    # Shown only when the program gives no list.
    models = (
        Model("opencode/big-pickle"),
        Model("opencode/deepseek-v4.1-flash-free"),
        Model("opencode/flint-v1.1-free"),
        Model("opencode/hy4-flash-free"),
        Model("opencode/iceman-free"),
        Model("opencode/mimo-v2.6-flash-free"),
    )
    efforts = ("low", "medium", "high")
    # The list does not say which efforts a model takes.
    lists_efforts = False
    accepts_provider = True
    environment = (CONFIG,)
    colour = "#7a7f87"

    def start(self, turn: Turn) -> Start | Failure:
        provider = provider_of(turn)
        words = ["run", "--format", "json"]
        if provider is not None:
            words.append("--standalone")
        model = turn.model or turn.default_model
        if turn.effort:
            model = f"{model.split('#', 1)[0]}#{turn.effort}"
        if model:
            words += ["--model", model]
        if turn.conversation_id:
            words += ["--session", turn.conversation_id]
        words += turn.extra_words
        # After `--` a message that starts with `-` is no option.
        if "--" not in turn.extra_words:
            words.append("--")
        words.append(turn.message)
        return Start(words, {CONFIG: configuration(provider, model)} if provider else {})

    def reader(self, turn: Turn) -> Records:
        return Records(turn)

    def parse_models(self, output: str) -> list[Model]:
        """`opencode models` prints one id a line. A line such as `Loading...` is none."""
        lines = [TERMINAL.sub("", line).strip() for line in output.splitlines()]
        words = [line.split()[0] for line in lines if line and not line.endswith("...")]
        return [Model(word) for word in dict.fromkeys(words) if MODEL_ID.fullmatch(word)]

    def prefers_model(self, model: str) -> bool:
        """The free models of opencode's own service come before those of a paid one."""
        return model.startswith("opencode/")
