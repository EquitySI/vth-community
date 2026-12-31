"""`agy`: Antigravity, the program `agy` of Google, in the chat of vth (Spec 29 section 10).

The class says how the program is called for one message (`start`) and what its output means
(`Records`). It is pure: it starts no process, opens no file and no connection, and reads no
environment and no clock. vth finds the program, starts it, stops it and keeps the keys.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping
from typing import Any

from vector_trading.services.chat.harness_contract import (
    Answer,
    ChatHarness,
    Event,
    Failure,
    Model,
    Start,
    Text,
    Turn,
    word_of,
)

__all__ = ["Antigravity"]

#: The colours and cursor moves of a terminal.
TERMINAL = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]*")


class Records:
    """The output of one turn. vth makes a new one for every turn."""

    def __init__(self, turn: Turn) -> None:
        #: The id for the next turn. It is told with the answer: the program cannot go on with a
        #: turn that was cut off, so after a stop or a failure the chat stays where it was.
        self._conversation = turn.conversation_id
        self._text = ""
        self._usage: Mapping[str, Any] | None = None
        self._status = "SUCCESS"

    def line(self, text: str) -> Iterator[Event]:
        for part in text.split("\r"):
            try:
                record = json.loads(part.strip().lstrip("\ufeff"))
            except (ValueError, RecursionError):
                continue
            if isinstance(record, dict):
                yield from self._record(record)

    def _record(self, record: Mapping[str, Any]) -> Iterator[Event]:
        self._opened(record.get("conversation_id"), last=False)
        kind = record.get("event")
        if kind == "step_update":
            step = record.get("step_update")
            if isinstance(step, dict):
                self._opened(step.get("conversation_id"), last=False)
                yield from self._said(step.get("text_delta"))
                self._count(step)
        elif kind == "result":
            if isinstance(record.get("result"), dict):
                yield from self._result(record["result"])
        elif "response" in record and "status" in record:
            # A version of the program that prints only its result, with no event around it.
            yield from self._result(record)

    def _opened(self, conversation: Any, last: bool) -> None:
        """The id of the conversation: the first one that is named, or that of the result."""
        if conversation and (last or not self._conversation):
            self._conversation = str(conversation)

    def _said(self, piece: Any) -> Iterator[Event]:
        if piece:
            self._text += str(piece)
            yield Text(str(piece))

    def _count(self, record: Mapping[str, Any]) -> None:
        if isinstance(record.get("usage"), dict):
            self._usage = record["usage"]

    def _result(self, result: Mapping[str, Any]) -> Iterator[Event]:
        self._opened(result.get("conversation_id"), last=True)
        self._count(result)
        self._status = str(result.get("status", self._status))
        if not self._text:
            yield from self._said(result.get("response"))

    def end(self, code: int, errors: str) -> Answer | Failure:
        if code != 0:
            return Failure("exit", errors)
        return Answer(self._text, self._usage, self._status, conversation=self._conversation)


class Antigravity(ChatHarness):
    """Antigravity, `agy -p`."""

    name = "agy"
    display_name = "Antigravity"
    programs = ("agy",)
    models_words = ("models",)
    # The default is this model while `agy models` lists it, else the first one of the list.
    live_default = True
    default_model = "gemini-4-hydrogen-low"
    # Shown only when the program gives no list.
    models = (
        Model("gemini-4-hydrogen-low", "Gemini 4 Hydrogen (Low)"),
        Model("gemini-4-hydrogen-medium", "Gemini 4 Hydrogen (Medium)"),
        Model("gemini-4-hydrogen-high", "Gemini 4 Hydrogen (High)"),
        Model("gemini-4-neon-low", "Gemini 4 Neon (Low)"),
        Model("claude-sonnet-5-5-low", "Claude Sonnet 5.5 (Low)"),
        Model("claude-opus-5-5-low", "Claude Opus 5.5 (Low)"),
    )
    efforts = ("low", "medium", "high", "xhigh", "max")
    # The list does not say which efforts a model takes.
    lists_efforts = False
    colour = "#4f7fd0"

    def start(self, turn: Turn) -> Start | Failure:
        words = ["-p", word_of(turn.message)]
        if model := turn.model or turn.default_model:
            words += ["--model", model]
        if turn.effort:
            words += ["--effort", turn.effort]
        if turn.conversation_id:
            words += ["--conversation", turn.conversation_id]
        return Start([*words, "--output-format", "stream-json", *turn.extra_words])

    def reader(self, turn: Turn) -> Records:
        return Records(turn)

    def parse_models(self, output: str) -> list[Model]:
        """`agy models` prints an id and a name a line, below a line such as `Fetching models...`."""
        found: dict[str, Model] = {}
        for line in output.splitlines():
            shown = TERMINAL.sub("", line).strip()
            model, name = (*shown.split(None, 1), "", "")[:2]
            if MODEL_ID.fullmatch(model) and not shown.endswith("..."):
                found.setdefault(model, Model(model, name))
        return list(found.values())
