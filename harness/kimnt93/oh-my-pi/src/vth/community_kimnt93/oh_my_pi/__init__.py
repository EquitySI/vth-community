"""`omp`: oh-my-pi, the program `omp`, in the chat of vth (Spec 29 section 10).

The class says how the program is called for one message (`start`) and what its output means
(`Records`, with the steps of a turn in `steps.py`). It is pure: it starts no process, opens no file
and no connection, and reads no environment and no clock. vth finds the program, starts it, stops it
and keeps the keys.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import Any

from vector_trading.services.chat.harness_contract import (
    Answer,
    ChatHarness,
    Connection,
    Conversation,
    Event,
    Failure,
    Model,
    Notice,
    Start,
    Text,
    Turn,
    word_of,
)

from .steps import Steps
from .usage import added

__all__ = ["OhMyPi"]

#: How omp names a service that it cannot connect to.
NO_CONNECTION = ("Couldn't connect to", "No internet connection")
#: Shown once a turn, without the text of omp: that can hold an address.
RETRY_NOTICE = "oh-my-pi got no answer from the model service and is trying again"


def _whole_text(message: Mapping[str, Any]) -> str:
    content = message.get("content")
    return "".join(
        str(block["text"])
        for block in (content if isinstance(content, list) else ())
        if isinstance(block, dict) and block.get("type") == "text" and block.get("text")
    )


class Records:
    """The output of one turn. vth makes a new one for every turn."""

    def __init__(self, turn: Turn) -> None:
        self._conversation = turn.conversation_id
        self._steps = Steps()
        self._text = ""
        self._usage: dict[str, Any] | None = None
        self._status = "SUCCESS"
        #: Why the last message of the model failed; empty after a good one.
        self._failed = ""
        #: An error in a record of no known kind.
        self._error = ""
        self._retried = self._waiting = self._read_any = self._ended = False
        #: The message that `turn_end` repeats was counted already.
        self._counted = False

    def line(self, text: str) -> Iterator[Event]:
        for part in text.split("\r"):
            try:
                record = json.loads(part.strip().lstrip("\ufeff"))
            except (ValueError, RecursionError):
                continue
            if isinstance(record, dict):
                self._read_any = True
                yield from self._record(record)

    def _record(self, record: Mapping[str, Any]) -> Iterator[Event]:
        kind = record.get("type") or record.get("event")
        if kind == "session":
            yield from self._opened(record.get("id"))
        elif not self._conversation:
            yield from self._opened(record.get("conversation_id"))
        yield from self._steps.of(record)
        if kind == "auto_retry_start":
            yield from self._retry(str(record.get("errorMessage") or ""))
        elif kind == "auto_retry_end":
            if record.get("success") is False and not self._failed:
                self._failed = str(record.get("finalError") or "omp gave up")
        elif kind == "message_update":
            yield from self._reached()
            yield from self._say(self._piece(record))
        elif kind in ("turn_end", "message_end"):
            yield from self._message(kind == "turn_end", record.get("message"))
        elif kind == "result":
            self._ended = True
            if isinstance(record.get("result"), dict):
                yield from self._result(record["result"])
        elif record.get("errorMessage"):
            self._error = str(record["errorMessage"])

    def _opened(self, conversation: Any) -> Iterator[Event]:
        if isinstance(conversation, str) and conversation:
            self._conversation = conversation
            yield Conversation(conversation)

    def _reached(self) -> Iterator[Event]:
        """The model service answered: omp is not waiting for a connection any more."""
        if self._waiting:
            self._waiting = False
            yield Connection(True)

    def _retry(self, reason: str) -> Iterator[Event]:
        if any(words in reason for words in NO_CONNECTION):
            self._waiting = True
            yield Connection(False, reason)
        else:
            yield from self._reached()  # the service answered, if only with a refusal
        if not self._retried:
            self._retried = True
            yield Notice(RETRY_NOTICE, "retry")

    @staticmethod
    def _piece(record: Mapping[str, Any]) -> str:
        event = record.get("assistantMessageEvent")
        if isinstance(event, dict) and event.get("type") == "text_delta":
            pieces = [event.get("delta")]
        else:
            pieces = [record.get("delta"), record.get("text_delta")]
        return next((piece for piece in pieces if isinstance(piece, str)), "")

    def _say(self, piece: str) -> Iterator[Event]:
        if piece:
            self._text += piece
            yield Text(piece)

    def _message(self, repeats: bool, message: Any) -> Iterator[Event]:
        """The end of a message. `turn_end` may repeat the one of the `message_end` before it."""
        known, self._counted = repeats and self._counted, not repeats and self._counted
        if known or not isinstance(message, dict) or message.get("role") != "assistant":
            return
        self._counted, self._ended = not repeats, True
        self._usage = added(self._usage, message.get("usage"))
        stop = message.get("stopReason")
        if stop in ("error", "aborted"):
            self._failed = str(message.get("errorMessage") or f"omp stopped the reply ({stop})")
        else:
            self._failed = ""
            yield from self._reached()
        # Kept for a turn that streams nothing; vth shows it at the end.
        self._text = self._text or _whole_text(message)

    def _result(self, result: Mapping[str, Any]) -> Iterator[Event]:
        """The one record of a version that prints its result only."""
        yield from self._opened(result.get("conversation_id"))
        if isinstance(result.get("usage"), dict):
            self._usage = result["usage"]
        self._status = str(result.get("status", self._status))
        if not self._text:
            yield from self._say(str(result.get("response") or ""))

    def end(self, code: int, errors: str) -> Answer | Failure:
        if code != 0:
            detail, said = errors.strip(), (self._failed or self._error).strip()
            if said and said not in detail:
                detail = f"{detail} ({said})" if detail else said
            return Failure("exit", detail)
        # omp can end with code 0 after a message that failed, also when it had sent some text.
        failed = self._failed or ("" if self._text else self._error)
        if not failed and self._read_any and not self._ended and not self._text:
            failed = "omp ended without a reply"
        if failed:
            return Failure("error", failed)
        return Answer(self._text, self._usage, self._status)


class OhMyPi(ChatHarness):
    """oh-my-pi, `omp -p`."""

    name = "omp"
    display_name = "oh-my-pi"
    programs = ("omp",)
    models_words = ("models", "--json")
    # It asks the services that the person signed in to.
    models_limit = 20.0
    default_model = "gemini-2.5-flash"
    # Shown only when the program gives no list.
    models = (
        Model("gemini-2.5-flash", "Gemini 2.5 Flash"),
        Model("gemini-2.5-pro", "Gemini 2.5 Pro"),
        Model("claude-sonnet-4-6", "Claude Sonnet 4.6 (Thinking)"),
        Model("claude-opus-4-6-thinking", "Claude Opus 4.6 (Thinking)"),
        Model("gpt-5.2", "GPT-5.2"),
        Model("gpt-4o", "GPT-4o"),
        Model("gpt-4o-mini", "GPT-4o Mini"),
    )
    efforts = ("off", "minimal", "low", "medium", "high", "xhigh", "max", "auto")
    colour = "#a0628f"

    def start(self, turn: Turn) -> Start | Failure:
        words = ["-p", "--mode", "json"]
        if model := turn.model or turn.default_model:
            words += ["--model", model]
        if turn.effort:
            words.append(f"--thinking={turn.effort}")
        if turn.conversation_id:
            words += ["--resume", turn.conversation_id]
        return Start([*words, *turn.extra_words, word_of(turn.message)])

    def reader(self, turn: Turn) -> Records:
        return Records(turn)

    def parse_models(self, output: str) -> list[Model]:
        """`omp models --json` prints one JSON object with the models of the services that the person
        signed in to."""
        try:
            data = json.loads(output)
        except (ValueError, RecursionError):
            return []
        listed = data.get("models") if isinstance(data, dict) else None
        found = []
        for item in listed if isinstance(listed, list) else ():
            if not isinstance(item, dict):
                continue
            model = str(item.get("selector") or item.get("id") or item.get("name") or "").strip()
            window = item.get("contextWindow")
            if model:
                found.append(
                    Model(
                        model,
                        str(item.get("name") or model).strip(),
                        str(item.get("description") or "").strip(),
                        self._efforts_of(item),
                        window if type(window) is int and window > 0 else None,
                    )
                )
        return found

    def _efforts_of(self, item: Mapping[str, Any]) -> tuple[str, ...] | None:
        """The efforts of a listed model: `()` when it does not think, `None` when omp does not say."""
        if item.get("reasoning") is False:
            return ()
        named = item.get("thinking")
        if not isinstance(named, list):
            return None
        return tuple(level for level in named if isinstance(level, str) and level)
