"""`devin`: the program `devin` of Cognition in the chat of vth (Spec 29 section 10).

The class says how the program is called for one message (`start`) and what its output means
(`Lines`). It is pure: it starts no process, opens no file and no connection, and reads no
environment and no clock. vth finds the program, starts it, stops it and keeps the keys.

`devin -p` prints its answer as plain lines; a line may also be a JSON record.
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

__all__ = ["Devin"]

SIGNED_OUT = "Devin is not logged in. Run 'devin auth login' to authenticate."
EXITED = "Devin CLI exited with code {code}"
#: What the program prints when it waits for a sign-in that nobody can do in a chat.
ASKS = ("How would you like to log in", "Run `devin auth login`", "Run devin auth login")
#: What its error output says when nobody is signed in.
REFUSES = ("Not logged in", "auth login", "Login canceled")
SESSION = re.compile(r"Session(?: ID)?:\s*([a-zA-Z0-9_\-]+)", re.IGNORECASE)
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]*")
#: The first words of the lines of a list of models that name no model.
HEADS = ("-", "#", "Available", "Aliases")


def _number(value: Any) -> int | float:
    return value if isinstance(value, (int, float)) else 0


class Lines:
    """The output of one turn. vth makes a new one for every turn."""

    def __init__(self, turn: Turn) -> None:
        #: The id for the next turn. It is told with the answer: the program cannot go on with a
        #: turn that was cut off, so after a stop or a failure the chat stays where it was.
        self._conversation = turn.conversation_id
        self._text = ""
        self._usage: Mapping[str, Any] | None = None
        #: What the program says went wrong.
        self._error = ""

    def line(self, text: str) -> Iterator[Event]:
        for part in text.split("\r"):
            if shown := part.strip():
                yield from self._line(shown)

    def _line(self, line: str) -> Iterator[Event]:
        if any(words in line for words in ASKS):
            yield End(Failure(sentence=SIGNED_OUT))
            return
        try:
            record = json.loads(line)
        except (ValueError, RecursionError):
            record = None
        if isinstance(record, dict):
            yield from self._record(record)
            return
        if found := SESSION.search(line):
            self._opened(found.group(1))
        yield self._say(line + "\n")

    def _opened(self, conversation: str) -> None:
        if not self._conversation:
            self._conversation = conversation

    def _say(self, piece: str) -> Text:
        self._text += piece
        return Text(piece)

    def _record(self, record: Mapping[str, Any]) -> Iterator[Event]:
        named = str(record.get("session_id") or record.get("sessionID") or record.get("id") or "")
        # An id that starts with `prt_` is that of a part of the answer.
        if named and not named.startswith("prt_"):
            self._opened(named)
        if (record.get("type") or record.get("event")) == "error":
            error = record.get("error")
            if isinstance(error, dict):
                error = error.get("message") or error
            self._error = str(error or "Devin execution error")
        part = record["part"] if isinstance(record.get("part"), dict) else {}
        if isinstance(record.get("text"), str):
            piece = record["text"]
        elif isinstance(record.get("delta"), str):
            piece = record["delta"]
        else:
            piece = str(part.get("text", "")) if part.get("type") == "text" else ""
        if piece:
            yield self._say(piece)
        if isinstance(record.get("usage"), dict):
            self._usage = record["usage"]
        elif isinstance(tokens := part.get("tokens"), dict):
            given, made = _number(tokens.get("input")), _number(tokens.get("output"))
            self._usage = {
                "input_tokens": given,
                "output_tokens": made,
                "total_tokens": given + made,
            }

    def end(self, code: int, errors: str) -> Answer | Failure:
        if self._error:
            return Failure("said", self._error)
        if code != 0:
            if any(words in errors for words in REFUSES):
                return Failure(sentence=SIGNED_OUT)
            return Failure(detail=errors.strip() or "unknown error", sentence=EXITED)
        return Answer(self._text.strip(), self._usage, conversation=self._conversation)


class Devin(ChatHarness):
    """Devin, `devin -p`."""

    name = "devin"
    display_name = "Devin"
    programs = ("devin",)
    models_words = ("models", "list", "--format", "json")
    default_model = "claude-sonnet-4"
    # Shown only when the program gives no list.
    models = (
        Model(
            "claude-sonnet-4",
            "Claude Sonnet 4",
            "Balanced intelligence and speed for coding tasks",
        ),
        Model(
            "claude-opus-4.6", "Claude Opus 4.6", "Deep reasoning and complex architecture tasks"
        ),
        Model("opus", "Claude Opus (alias)", "Alias for latest Claude Opus"),
        Model("codex", "Codex", "Specialized coding model"),
    )
    # The program has no option for an effort, so `efforts` stays empty.
    lists_efforts = False
    # It works in the folder it is started in, so a turn without a folder gets devin's own one.
    folder = ".local/share/devin"
    login_hint = "devin auth login"
    sentences = (SIGNED_OUT, EXITED)
    sign_in_sentences = (SIGNED_OUT,)
    colour = "#5a6fb0"

    def start(self, turn: Turn) -> Start | Failure:
        words = ["-p", "--respect-workspace-trust", "false"]
        if model := turn.model or turn.default_model:
            words += ["--model", model]
        if turn.conversation_id:
            words += ["-r", turn.conversation_id]
        # After `--` a message that starts with `-` is no option.
        return Start([*words, *turn.extra_words, "--", turn.message])

    def reader(self, turn: Turn) -> Lines:
        return Lines(turn)

    def no_models(self, output: str, errors: str) -> Failure | None:
        """Nobody is signed in: the program says so instead of a list."""
        said = output + errors
        return Failure(sentence=SIGNED_OUT) if any(words in said for words in REFUSES) else None

    def parse_models(self, output: str) -> list[Model]:
        """`devin models list` prints JSON; an older one a table whose first word is the id."""
        try:
            data = json.loads(output)
        except RecursionError:
            return []
        except ValueError:
            lines = [line.strip() for line in output.splitlines()]
            words = [line.split()[0] for line in lines if line and not line.startswith(HEADS)]
            return [Model(word) for word in words if MODEL_ID.fullmatch(word)]
        if isinstance(data, dict):
            data = data.get("models") or data.get("items") or data.get("client_model_configs")
        found = []
        for item in data if isinstance(data, list) else ():
            if not isinstance(item, dict):
                continue
            model = str(item.get("model_uid") or item.get("id") or item.get("name") or "").strip()
            name = str(item.get("label") or item.get("name") or model).strip()
            if model:
                found.append(Model(model, name, str(item.get("description") or "").strip()))
        return found
