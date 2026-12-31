"""`equitysi-demo-harness`: the program `demo-agent` in the chat of vth (Spec 29 section 10).

A chat harness is the program of a coding agent. This class says how it is called (`start`) and what
its output means (`Records`). It is pure: it starts no process, opens no file and no connection, and
reads no environment and no clock; `make check` refuses a source that does. vth finds the program,
starts it, stops it and keeps the keys.

`demo-agent` is a small script, `tests/demo-agent` of this entry. It repeats the message and prints one
JSON record a line. It needs no account and opens no connection.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from vector_trading.services.chat.harness_contract import (
    Answer,
    ChatHarness,
    Conversation,
    Event,
    Failure,
    Model,
    Settings,
    Start,
    Text,
    Thinking,
    Tool,
    Turn,
    Usage,
    word_of,
)

__all__ = ["DemoAgent"]

#: The only text of yours that vth stores when a turn fails.
SIGNED_OUT = "demo-agent is not signed in. Run 'demo-agent login'."


def _text(record: Mapping[str, Any], name: str) -> str | None:
    value = record.get(name)
    return value if isinstance(value, str) else None


class Records:
    """The output of one turn. vth makes a new one for every turn."""

    def __init__(self) -> None:
        self._error = ""

    def line(self, text: str) -> Iterator[Event]:
        """What one line means. A line you do not know means nothing: never raise, because a program
        prints new records after an update and may be cut off in the middle of one."""
        try:
            record = json.loads(text)
        except (ValueError, RecursionError):
            return
        if not isinstance(record, dict):
            return
        kind, said, key = record.get("type"), _text(record, "text"), _text(record, "id")
        if kind == "session" and key is not None:
            yield Conversation(key)
        elif kind == "thinking" and said is not None:
            yield Thinking(said)
        elif kind == "tool" and key is not None:
            yield self._tool(key, record)
        elif kind == "text" and said is not None:
            yield Text(said)
        elif kind == "usage" and isinstance(record.get("tokens"), dict):
            yield Usage(record["tokens"])
        elif kind == "error":
            self._error = said or "the program named no reason"

    def end(self, code: int, errors: str) -> Answer | Failure:
        """The program ended: exactly one answer or one failure."""
        if self._error == "signed out":
            return Failure(sentence=SIGNED_OUT)
        if self._error or code != 0:
            return Failure("exit", self._error or errors)
        return Answer()

    def _tool(self, key: str, record: Mapping[str, Any]) -> Tool:
        done = _text(record, "output")
        return Tool(
            key,
            name=_text(record, "name"),
            input=_text(record, "input"),
            state="running" if done is None else "done",
            output=done,
        )


class DemoAgent(ChatHarness):
    """How `demo-agent` is called."""

    name = "equitysi-demo-harness"  # the name of the entry point in pyproject.toml
    display_name = "Demo agent"
    programs = ("demo-agent",)  # the program's file name; vth looks for it on PATH
    models = (Model("demo-1"), Model("demo-2"))
    default_model = "demo-1"
    settings = Settings(".demo-agent", "settings.json", ("model",))
    login_hint = "demo-agent login"  # shown to the person, never run
    sentences = (SIGNED_OUT,)
    sign_in_sentences = (SIGNED_OUT,)

    def models_of(self, settings: Mapping[str, Any]) -> tuple[str | None, Sequence[Model]]:
        """The model that the program's own settings file names, and no models of its own."""
        return settings.get("model"), ()

    def start(self, turn: Turn) -> Start:
        """The words after the program's name."""
        words = ["run", "--json"]
        if turn.model:
            words += ["--model", turn.model]
        if turn.conversation_id:
            words += ["--resume", turn.conversation_id]
        # word_of keeps a message that starts with "-" from being read as an option.
        return Start([*words, *turn.extra_words, word_of(turn.message)])

    def reader(self, turn: Turn) -> Records:
        """A new reader for the output of this turn."""
        return Records()
