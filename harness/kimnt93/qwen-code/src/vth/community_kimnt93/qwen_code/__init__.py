"""`qwen`: Qwen Code, the program `qwen`, in the chat of vth (Spec 29 section 10).

The class says how the program is called for one message (`start`) and what its output means
(`Records`, with the text of the answer in `reply.py` and the thinking and the tools in `steps.py`).
It is pure: it starts no process, opens no file and no connection, and reads no environment and no
clock. vth finds the program, starts it, stops it and keeps the keys.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

from vector_trading.services.chat.harness_contract import (
    Answer,
    ChatHarness,
    Conversation,
    Event,
    Failure,
    Model,
    Notice,
    Settings,
    Start,
    Turn,
    word_of,
)

from ._stream_json import piece_of, records_of, stream_event, whole_text
from .reply import Reply, is_error
from .steps import Steps

__all__ = ["QwenCode"]

#: The id of a model: one word, never an address and never an option.
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}")


def _model_ids(value: Any) -> list[str]:
    """The model ids in a field of the settings, each once."""
    words = [word.strip() for word in (value if isinstance(value, list) else [value])
             if isinstance(word, str) and "://" not in word]  # fmt: skip
    return list(dict.fromkeys(word for word in words if MODEL_ID.fullmatch(word)))


def _retry_notice(data: Any) -> str:
    """What a `retry` record says to the person, with the attempt when it names one."""
    said = "Qwen Code got no answer and is trying again"
    counts = [
        data.get(name) if isinstance(data, dict) else None for name in ("attempt", "maxRetries")
    ]
    if all(type(count) is int and count > 0 for count in counts):
        return f"{said} (attempt {counts[0]} of {counts[1]})"
    return said


class Records:
    """The output of one turn. vth makes a new one for every turn."""

    def __init__(self) -> None:
        self._reply = Reply()
        self._steps = Steps()
        #: The text of the first whole message, for a version that sends no pieces.
        self._whole = ""
        self._usage: Mapping[str, Any] | None = None
        #: What the program says went wrong; an empty text is an error without a reason.
        self._error: str | None = None
        self._opened = self._retried = self._read_any = self._ended = False

    def line(self, text: str) -> Iterator[Event]:
        for record in records_of(text):
            self._read_any = True
            yield from self._record(record)

    def _record(self, record: Mapping[str, Any]) -> Iterator[Event]:
        if record.get("parent_tool_use_id"):
            return  # a step of another agent: nothing of it is shown
        kind, named = record.get("type"), record.get("session_id")
        if isinstance(named, str) and named and (kind == "result" or not self._opened):
            self._opened = True
            yield Conversation(named)
        if kind == "stream_event":
            event = stream_event(record)
            if event.get("type") in ("message_start", "content_block_start"):
                yield from self._reply.block()
            elif piece := piece_of(event):
                yield from self._reply.piece(piece)
        elif kind == "system" and record.get("subtype") == "retry":
            self._reply.retry()
            if not self._retried:
                self._retried = True
                yield Notice(_retry_notice(record.get("data")), "retry")
        elif kind == "assistant":
            self._whole = self._whole or whole_text(record)
            message = record.get("message")
            usage = message.get("usage") if isinstance(message, dict) else None
            if isinstance(usage, dict) and not self._usage:
                self._usage = usage
            yield from self._steps.of(record)
        elif kind in ("system", "user"):
            yield from self._steps.of(record)
        elif kind == "result":
            yield from self._result(record)

    def _result(self, record: Mapping[str, Any]) -> Iterator[Event]:
        """The last record: the tokens, and whether what waits was an answer or an error."""
        self._ended = True
        if isinstance(record.get("usage"), dict):
            self._usage = record["usage"]
        said = record.get("result")
        if record.get("is_error"):
            error = record.get("error")
            if isinstance(error, dict):
                error = error.get("message") or error
            self._error = str(error or said or self._error or "")
            # What waits is that error, sent as text: a good `result` after it must not show it.
            self._reply.retry()
            return
        self._error = None  # the last `result` decides how the turn ended
        yield from self._reply.done()
        if not self._reply.text:
            yield from self._reply.say(self._whole or str(said or ""))

    def end(self, code: int, errors: str) -> Answer | Failure:
        error, reply = self._error, self._reply
        if not self._ended:
            # No `result` came. An error that was sent as text is one, any other text is not.
            error = reply.held or (self._whole if is_error(self._whole) else None)
            if error is None and code == 0:
                text = reply.text + reply.rest or self._whole
                if self._read_any and not text:
                    return Failure("failed", "Qwen Code ended without a reply")
                return Answer(text, self._usage)
        if code != 0 or error is not None:
            return Failure("exit", error or errors or reply.text or self._whole)
        return Answer(reply.text, self._usage)


class QwenCode(ChatHarness):
    """Qwen Code, `qwen -p`."""

    name = "qwen"
    display_name = "Qwen Code"
    programs = ("qwen", "qwen-code")
    places = ("~/.qwen/bin/qwen", "~/.qwen/bin/qwen.exe")
    # The program has no command that lists its models: `qwen models` sends the word to the model.
    # So the list is what the person set up in its settings, else this one.
    settings = Settings(
        ".qwen",
        "settings.json",
        ("model.name", "modelProviders.*.*.id"),
        models=("model.name", "modelProviders.*.*.id"),
    )
    default_model = "coder-model"
    models = (
        Model("coder-model", "coder-model", "Qwen 3.7 Max hybrid coder model"),
        Model("qwen3.7-max", "qwen3.7-max", "Qwen 3.7 Max flagship coder model"),
        Model("qwen3.8-max", "qwen3.8-max", "Qwen 3.8 Max subscription model"),
        Model("qwen3.8-plus", "qwen3.8-plus", "Qwen 3.8 Plus balanced model"),
        Model("qwen3.5-plus", "qwen3.5-plus", "Qwen 3.5 Plus standard model"),
    )
    # The program has no option for an effort, so `efforts` stays empty.
    instruction_file = "QWEN.md"
    colour = "#6f5bb5"

    def start(self, turn: Turn) -> Start | Failure:
        if turn.effort:
            return Failure("error", "Qwen Code has no reasoning level; remove it from this chat")
        words = ["-p", word_of(turn.message)]
        if model := turn.model or turn.default_model:
            words += ["--model", model]
        if turn.conversation_id:
            words += ["--resume", turn.conversation_id]
        words += ["--output-format", "stream-json", "--include-partial-messages"]
        return Start([*words, *turn.extra_words])

    def reader(self, turn: Turn) -> Records:
        return Records()

    def models_of(self, settings: Mapping[str, Any]) -> tuple[str | None, list[Model]]:
        """The model that the person chose, and those of their services."""
        chosen = _model_ids(settings.get("model.name"))
        listed = _model_ids(settings.get("modelProviders.*.*.id"))
        # The order of the file; a chosen model that no service names comes first.
        ids = listed if set(chosen) <= set(listed) else [*chosen, *listed]
        return next(iter([*chosen, *listed]), None), [Model(model) for model in ids]
