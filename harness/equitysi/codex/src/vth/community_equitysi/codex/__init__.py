"""`codex`: Codex, the program `codex` of OpenAI, in the chat of vth (Spec 29 section 10).

The class says how the program is called for one message (`start`) and what its output means
(`Records`, with the messages of a turn in `reply.py` and its steps in `steps.py`). It is pure: it
starts no process, opens no file and no connection, and reads no environment and no clock. vth finds
the program, starts it, stops it and keeps the keys.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping
from pathlib import PurePath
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
    Settings,
    Start,
    Turn,
    word_of,
)

from .reply import Reply
from .steps import steps_of

__all__ = ["Codex"]

ITEM_RECORDS = frozenset(
    {"item.started", "item_started", "item.updated", "item.completed", "item_completed"}
)
DELTA_RECORDS = frozenset(
    {"item/agentMessage/delta", "agent_message_delta", "item.delta", "text_delta", "delta"}
)
#: The records whose id is the thread of this turn, also when another one was asked for.
THREAD_RECORDS = frozenset({"thread.started", "session_meta"})
MESSAGES = frozenset({"agent_message", "AgentMessage", "assistant_text", "assistant"})
#: The files that codex takes as `--image`. It reads any other file by the path in the message.
PICTURES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp"})
#: What vth takes as the id of a conversation.
CONVERSATION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
#: How the error of a codex that tries again by itself begins, and of one that cannot connect.
RETRY = "Reconnecting..."
NO_NETWORK = "Reconnecting... waiting for network"
#: Shown once a turn, without the text of codex: that can hold an address or a page of HTML.
RETRY_NOTICE = "Codex got no answer from the model service and is trying again"


def _table(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, dict) else {}


def _count(value: Any) -> int | float | None:
    """`value` when it is a number of tokens."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if abs(value) < float("inf") else None


def turn_usage(total: Mapping[str, Any], before: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The tokens of one turn. codex counts the whole thread, so they are the total now less the one
    `before` the turn; `None` when that is not known or a count went down: another thread then."""
    counts = {}
    for name, value in total.items():
        now, then = _count(value), _count((before or {}).get(name))
        if now is not None and then is not None:
            counts[name] = now - then
    return counts if counts and min(counts.values()) >= 0 else None


class Records:
    """The output of one turn. vth makes a new one for every turn."""

    def __init__(self, turn: Turn) -> None:
        self._asked, self._before = turn.conversation_id, turn.thread_usage
        self._conversation = turn.conversation_id
        self._reply = Reply()
        self._total: Mapping[str, Any] | None = None
        self._status = "SUCCESS"
        self._error = self._turn_error = self._retry = ""
        self._waiting = self._read_any = self._ended = False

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
        kind = str(record.get("type") or record.get("event") or "")
        yield from self._thread(kind, record)
        if kind in DELTA_RECORDS:
            more = _table(record.get("params"))
            piece = record.get("delta") or record.get("text") or more.get("delta")
            if isinstance(piece, str) and piece:
                yield from self._reached()
                yield self._reply.piece(
                    piece, str(record.get("item_id") or more.get("itemId") or "")
                )
        elif kind in ITEM_RECORDS:
            yield from self._reached()
            item = record.get("item") or _table(record.get("payload")).get("item")
            if isinstance(item, dict):
                yield from self._item(kind, item)
        elif kind in ("turn.completed", "turn_completed"):
            yield from self._reached()
            self._error = self._turn_error = ""
            counts = record.get("usage") or record.get("tokenUsage")
            self._done(counts or _table(record.get("turn")).get("usage"), "SUCCESS")
        elif kind in ("turn.failed", "turn_failed"):
            error = record.get("error")
            said = error.get("message") if isinstance(error, dict) else error
            self._turn_error = str(said or "the turn failed")
        elif kind == "error":
            yield from self._failed(str(record.get("message") or "codex gave no reason"))
        elif kind == "result":
            if isinstance(record.get("result"), dict):
                yield from self._result(record["result"])
        elif "response" in record and "status" in record:
            yield from self._result(record)

    def _thread(self, kind: str, record: Mapping[str, Any]) -> Iterator[Event]:
        """The id of the thread, wherever a version of codex puts it."""
        payload = _table(record.get("payload"))
        thread = (
            record.get("thread_id")
            or record.get("conversation_id")
            or record.get("session_id")
            or _table(record.get("thread")).get("id")
            or payload.get("thread_id")
            or payload.get("session_id")
        )
        if kind in THREAD_RECORDS or not self._conversation:
            yield from self._opened(thread)

    def _opened(self, thread: Any) -> Iterator[Event]:
        if isinstance(thread, str) and CONVERSATION.fullmatch(thread):
            self._conversation = thread
            yield Conversation(thread)

    def _reached(self) -> Iterator[Event]:
        """The model service answered: codex is not waiting for the network any more."""
        if self._waiting:
            self._waiting = False
            yield Connection(True)

    def _failed(self, message: str) -> Iterator[Event]:
        """An error: the last one, or one that codex goes on after."""
        if not message.startswith(RETRY):
            self._error = message
            return
        if not self._retry:
            yield Notice(RETRY_NOTICE, "retry")
        self._retry = message
        if message.startswith(NO_NETWORK):
            self._waiting = True
            yield Connection(False, message)

    def _item(self, kind: str, item: Mapping[str, Any]) -> Iterator[Event]:
        yield from steps_of(kind, item)
        if kind in ("item.completed", "item_completed") and str(item.get("type")) in MESSAGES:
            text = item.get("text") or item.get("content")
            if isinstance(text, str):
                yield from self._reply.whole(text, str(item.get("id") or ""))

    def _done(self, total: Any, status: str) -> None:
        self._ended, self._status = True, status
        if isinstance(total, dict):
            self._total = total

    def _result(self, result: Mapping[str, Any]) -> Iterator[Event]:
        """The one record of a version that prints its result only."""
        if not self._conversation:
            yield from self._opened(result.get("conversation_id"))
        self._done(result.get("usage"), str(result.get("status", self._status)))
        if not self._reply.text:
            yield from self._reply.whole(str(result.get("response") or ""))

    def end(self, code: int, errors: str) -> Answer | Failure:
        said = self._error or self._turn_error
        if code != 0:
            return Failure("exit", said or self._retry or errors.strip() or "unknown error")
        # codex can end with code 0 after a turn that failed, also when it had sent some text.
        if said:
            return Failure("failed", said)
        if self._read_any and not self._ended and not self._reply.text:
            return Failure("failed", "codex ended without a reply")
        usage = self._total
        if usage is not None and self._asked is not None:
            same = self._conversation == self._asked
            usage = turn_usage(usage, self._before if same else None)
        return Answer(self._reply.text, usage, self._status, self._total)


class Codex(ChatHarness):
    """Codex, `codex exec`."""

    name = "codex"
    display_name = "Codex"
    programs = ("codex",)
    # The release folder that the example of a container of vth mounts.
    places = ("/opt/codex/bin/codex",)
    models_words = ("debug", "models")
    settings = Settings(".codex", "config.toml", ("model",), models=("model",))
    # Where codex keeps the same catalog; vth reads it only when the command gives no list.
    models_file = Settings(
        ".codex",
        "models_cache.json",
        (
            "models.*.slug",
            "models.*.display_name",
            "models.*.description",
            "models.*.visibility",
            "models.*.context_window",
            "models.*.supported_reasoning_levels.*.effort",
        ),
        models=("models.*.slug",),
    )
    home_variable = "CODEX_HOME"
    default_model = "gpt-6.1-sol"
    # Shown only when the program gives no list; the windows are those of its own catalog.
    models = (
        Model(
            "gpt-6.1-sol",
            "GPT-6.1 Sol",
            "Latest workhorse model for coding and everyday work.",
            context_window=500_000,
        ),
        Model(
            "gpt-6-astra",
            "GPT-6 Astra",
            "Flagship model with deep reasoning",
            context_window=272_000,
        ),
        Model("gpt-6-sol", "GPT-6 Sol", "Workhorse model", context_window=272_000),
        Model("gpt-6-luna", "GPT-6 Luna", "Fast and affordable model", context_window=272_000),
        Model(
            "gpt-5.6-sol", "GPT-5.6 Sol", "Previous generation workhorse", context_window=272_000
        ),
        Model(
            "gpt-5.6-terra", "GPT-5.6 Terra", "Previous generation balanced", context_window=272_000
        ),
        Model("gpt-5.6-luna", "GPT-5.6 Luna", "Previous generation fast", context_window=272_000),
        Model("gpt-5.4", "GPT-5.4", "Legacy model"),
        Model("gpt-5.4-mini", "GPT-5.4 Mini", "Legacy fast model"),
        Model("gpt-5.3-codex-spark", "GPT-5.3 Codex Spark", "Legacy spark model"),
    )
    efforts = ("low", "medium", "high", "xhigh", "max", "ultra")
    accepts_files = True
    login_hint = "codex login"
    colour = "#3f8f7f"

    def start(self, turn: Turn) -> Start | Failure:
        words = ["exec", "resume"] if turn.conversation_id else ["exec"]
        for file in turn.files:
            path = PurePath(file)
            if path.suffix.lower() not in PICTURES:
                continue
            # codex cuts the value at a comma.
            if "," in file:
                said = f"codex cannot take a picture whose path has a comma: {path.name}"
                return Failure("said", said)
            # With `=` the message after it is not read as one more picture.
            words.append(f"--image={file}")
        words += ["--json", "--skip-git-repo-check"]
        if model := turn.model or turn.default_model:
            words += ["-m", model]
        if turn.effort:
            words += ["-c", f'model_reasoning_effort="{turn.effort}"']
        words += turn.extra_words
        if turn.conversation_id:
            words.append(turn.conversation_id)
        return Start([*words, word_of(turn.message)])

    def reader(self, turn: Turn) -> Records:
        return Records(turn)

    def parse_models(self, output: str) -> list[Model]:
        """`codex debug models` prints its catalog as one JSON object."""
        try:
            catalog = _table(json.loads(output)).get("models")
        except (ValueError, RecursionError):
            return []
        found = []
        for item in catalog if isinstance(catalog, list) else ():
            entry = _table(item)
            model = entry.get("slug") or entry.get("id")
            if not isinstance(model, str) or entry.get("visibility") == "hide":
                continue
            window = _count(entry.get("context_window"))
            found.append(
                Model(
                    model,
                    str(entry.get("display_name") or entry.get("title") or model),
                    str(entry.get("description") or ""),
                    self._efforts_of(entry.get("supported_reasoning_levels")),
                    window if isinstance(window, int) and window > 0 else None,
                )
            )
        return found

    @staticmethod
    def _efforts_of(levels: Any) -> tuple[str, ...] | None:
        """The efforts of a listed model; `None` when codex names none."""
        named = [
            str(level.get("effort") or "") if isinstance(level, dict) else level
            for level in (levels if isinstance(levels, list) else ())
        ]
        return tuple(level for level in named if level and isinstance(level, str)) or None

    def models_of(self, settings: Mapping[str, Any]) -> tuple[str | None, list[Model]]:
        """The model that the person set in `config.toml` is the default, else the one of this class:
        a turn that names none gets it, so it is shown also when the program does not list it."""
        model = settings.get("model")
        return (model.strip() if isinstance(model, str) else "") or self.default_model, []
