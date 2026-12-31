"""`grok`: Grok Build, the program `grok` of xAI, in the chat of vth (Spec 29 section 10).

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
    End,
    Event,
    Failure,
    Model,
    Start,
    Text,
    Turn,
)

__all__ = ["GrokBuild"]

#: The default when the program lists it and names no other.
BUILT_IN = "grok-4.6"
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]*")
#: The first words of the lines of `grok models` that name no model.
HEADS = ("You are", "Default model", "Available models")


class Records:
    """The output of one turn. vth makes a new one for every turn.

    A `thought` record, what the model thinks, is not shown."""

    def __init__(self, turn: Turn) -> None:
        #: The id for the next turn. It is told with the answer: the program cannot go on with a
        #: turn that was cut off, so after a stop or a failure the chat stays where it was.
        self._conversation = turn.conversation_id
        self._text = ""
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
        kind = record.get("type")
        named = record.get("sessionId") or record.get("session_id") or record.get("sessionID")
        if named and (kind == "end" or not self._conversation):
            self._conversation = str(named)
        if kind in ("text", "delta", "text_delta"):
            piece = record.get("data") or record.get("text")
            if kind != "text":
                piece = piece or record.get("delta")
            if piece:
                self._text += str(piece)
                yield Text(str(piece))
        elif kind == "end":
            if "total_cost_usd" in record:
                self._usage["cost"] = record["total_cost_usd"]
            if record.get("error"):
                self._error = str(record["error"])
            if record.get("stopReason") == "cancelled":
                yield End(Failure("stopped"))
        elif kind == "error":
            error = record.get("message") or record.get("error")
            if isinstance(error, dict):
                error = error.get("message") or error.get("type") or error
            self._error = str(error) if error else self._error or ""
        if isinstance(record.get("usage"), dict):
            self._usage |= record["usage"]

    def end(self, code: int, errors: str) -> Answer | Failure:
        if code != 0 or self._error is not None:
            return Failure("exit", self._error or errors or self._text)
        return Answer(self._text, self._usage or None, conversation=self._conversation)


class GrokBuild(ChatHarness):
    """Grok Build, `grok -p`."""

    name = "grok"
    display_name = "Grok Build"
    programs = ("grok",)
    places = ("~/.grok/bin/grok", "~/.grok/bin/grok.exe")
    models_words = ("models",)
    # No `default_model`: a turn that names no model leaves the choice to grok's own settings.
    # Shown only when the program gives no list.
    models = (Model(BUILT_IN, is_default=True), Model("grok-4.5"), Model("grok-build"))
    # The list does not say which efforts a model takes.
    lists_efforts = False
    efforts = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
    login_hint = "grok login --device-code"
    colour = "#6b7280"

    def start(self, turn: Turn) -> Start | Failure:
        words = ["-p", "--output-format", "streaming-json"]
        if turn.model:
            words += ["-m", turn.model]
        if turn.effort:
            words += ["--reasoning-effort", turn.effort]
        if turn.conversation_id:
            words += ["--resume", turn.conversation_id]
        # After `--` a message that starts with `-` is no option.
        return Start([*words, *turn.extra_words, "--", turn.message])

    def reader(self, turn: Turn) -> Records:
        return Records(turn)

    def parse_models(self, output: str) -> list[Model]:
        """`grok models` prints a line `Default model: <id>` and a list whose lines start with `*` or
        `-`. The model that grok takes by itself is marked: a turn that names none gets it."""
        lines = [line.strip() for line in output.splitlines()]
        chosen = [line.partition(":")[2].strip() for line in lines if line.startswith(HEADS[1])]
        listed: list[str] = []
        for line in lines:
            if line.startswith(("* ", "- ")):
                model = line[2:].replace("(default)", "").strip()
                listed.append(model)
                if "(default)" in line:
                    chosen.insert(0, model)
        if not any(listed):
            listed = [line.split()[0] for line in lines if line and not line.startswith(HEADS)]
        ids = dict.fromkeys(model for model in listed if MODEL_ID.fullmatch(model))
        first = next((model for model in (*chosen, BUILT_IN) if model in ids), None)
        return [Model(model, is_default=model == first) for model in ids]
