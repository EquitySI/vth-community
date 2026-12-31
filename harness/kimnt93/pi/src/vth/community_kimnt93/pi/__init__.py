"""`pi`: the program `pi` in the chat of vth (Spec 29 section 10).

The class says how the program is called for one message (`start`) and what its output means
(`Records`; `errors.py` has its error texts). It is pure: it starts no process, opens no file and no
connection, and reads no environment and no clock. vth finds the program, starts it, stops it and
keeps the keys.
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
)

from .errors import signed_out, told
from .usage import added

__all__ = ["Pi"]

VERSION = re.compile(r"\d+\.\d+\.\d+(?:[-+.][0-9A-Za-z.-]+)?")
#: An id of a conversation, and never a path: pi reads `/`, `\` or `.jsonl` in it as a file.
SESSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
#: The first line of `pi --list-models`.
COLUMNS = ["provider", "model", "context", "max-out", "thinking", "images"]

BAD_SESSION = "this chat's pi session id is not valid; start a new chat"
OTHER_FOLDER = (
    "this chat's pi session belongs to another folder; send from that folder or start a new chat"
)


def _whole_text(message: Mapping[str, Any]) -> str:
    content = message.get("content")
    return "".join(
        str(block["text"])
        for block in (content if isinstance(content, list) else ())
        if isinstance(block, dict) and block.get("type") == "text" and block.get("text")
    )


class Records:
    """The output of one turn. vth makes a new one for every turn.

    An answer may have several messages of the model; a blank line stands between two of them."""

    def __init__(self) -> None:
        #: The id for the next turn. It is told with the answer: the program cannot go on with a
        #: turn that was cut off, so after a stop or a failure the chat stays where it was.
        self._conversation: str | None = None
        self._text = ""
        self._usage: dict[str, Any] | None = None
        #: An earlier message of this turn had text; the message in progress has some.
        self._before = self._streamed = False
        self._last: Mapping[str, Any] | None = None

    def line(self, text: str) -> Iterator[Event]:
        try:
            record = json.loads(text)
        except (ValueError, RecursionError):
            return
        if isinstance(record, dict):
            yield from self._record(record)

    def _record(self, record: Mapping[str, Any]) -> Iterator[Event]:
        kind = record.get("type")
        if kind == "session":
            named = record.get("id")
            if isinstance(named, str) and SESSION.fullmatch(named):
                self._conversation = named
        elif kind == "message_update":
            event = record.get("assistantMessageEvent")
            if isinstance(event, dict) and event.get("type") == "text_delta":
                yield from self._say(event.get("delta"))
        elif kind in ("message_start", "message_end"):
            message = record.get("message")
            if not isinstance(message, dict) or message.get("role") != "assistant":
                return
            if kind == "message_end":
                self._last = message
                self._usage = added(self._usage, message.get("usage"))
                if not self._streamed:
                    yield from self._say(_whole_text(message))
            self._before, self._streamed = self._before or self._streamed, False

    def _say(self, piece: Any) -> Iterator[Event]:
        if not isinstance(piece, str) or not piece:
            return
        if self._before and not self._streamed:
            self._text += "\n\n"
            yield Text("\n\n")
        self._streamed = True
        self._text += piece
        yield Text(piece)

    def end(self, code: int, errors: str) -> Answer | Failure:
        last = self._last or {}
        said, stop = str(last.get("errorMessage") or ""), last.get("stopReason")
        if code != 0:
            return Failure("exit", told(errors.strip() or said))
        if self._last is None:
            # pi asks whether to copy the conversation into this folder. Nobody can answer in a
            # chat, and it ends with code 0.
            if "Session found in different project" in errors:
                return Failure("error", OTHER_FOLDER)
            return Failure("error", "pi ended without a reply")
        if stop in ("error", "aborted"):
            return Failure("error", told(said) or f"pi stopped the reply ({stop})")
        return Answer(self._text, self._usage, conversation=self._conversation)


class Pi(ChatHarness):
    """pi, `pi --mode json`."""

    name = "pi"
    display_name = "pi"
    programs = ("pi",)
    # `--offline` keeps the call from installing or loading anything.
    models_words = ("--offline", "--list-models")
    # No `models` and no `default_model`: pi lists only what the person signed in to, and a turn
    # that names no model leaves the choice to pi's own settings.
    efforts = ("off", "minimal", "low", "medium", "high", "xhigh", "max")
    colour = "#8a7a4f"

    def start(self, turn: Turn) -> Start | Failure:
        if turn.effort and turn.effort not in self.efforts:
            known = ", ".join(self.efforts)
            return Failure("error", f"reasoning level '{turn.effort}' is not one of {known}")
        if turn.conversation_id and not SESSION.fullmatch(turn.conversation_id):
            return Failure("error", BAD_SESSION)
        words = ["--mode", "json"]
        if turn.model:
            words += ["--model", turn.model]
        if turn.effort:
            words += ["--thinking", turn.effort]
        if turn.conversation_id:
            words += ["--session", turn.conversation_id]
        # After `--` a message that starts with `-` is no option, but one that starts with `@` is
        # still the name of a file; a line feed before it makes it text.
        message = "\n" + turn.message if turn.message.startswith("@") else turn.message
        return Start([*words, *turn.extra_words, "--", message])

    def reader(self, turn: Turn) -> Records:
        return Records()

    def parse_version(self, output: str) -> str | None:
        """pi prints a bare version. Another program that is called `pi` prints something else."""
        first = (output.strip().splitlines() or [""])[0].strip()
        return first if VERSION.fullmatch(first) else None

    def no_models(self, output: str, errors: str) -> Failure | None:
        """Nobody is signed in: pi prints a sentence instead of the table."""
        said = signed_out(output)
        return Failure("said", said) if said else None

    def parse_models(self, output: str) -> list[Model]:
        """`pi --list-models` prints a table. Each column is as wide as its widest value, so a row is
        cut where the words of the first line start."""
        lines = [line.rstrip("\r") for line in output.split("\n")]
        head = next((at for at, line in enumerate(lines) if line.split() == COLUMNS), None)
        if head is None:
            return []
        starts = [found.start() for found in re.finditer(r"\S+", lines[head])]
        models = []
        for row in lines[head + 1 :]:
            ends = [*starts[1:], len(row)]
            cells = [row[start:end].strip() for start, end in zip(starts, ends, strict=True)]
            provider, model, context, most, thinking, _ = cells
            if not provider or not model or " " in provider or " " in model:
                continue
            about = f"{provider}, context {context}, max output {most}"
            efforts = self.efforts if thinking == "yes" else ()
            models.append(Model(f"{provider}/{model}", model, about, efforts))
        return models
