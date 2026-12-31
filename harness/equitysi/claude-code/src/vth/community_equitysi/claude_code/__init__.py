"""`claude`: Claude Code, the program `claude`, in the chat of vth (Spec 29 section 10).

The class says how the program is called for one message (`start`) and what its output means
(`Records`). It is pure: it starts no process, opens no file and no connection, and reads no
environment and no clock. vth finds the program, starts it, stops it and keeps the keys.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from pathlib import PurePath
from typing import Any

from vector_trading.services.chat.harness_contract import (
    Agent,
    Answer,
    ChatHarness,
    Event,
    Failure,
    Model,
    Start,
    Text,
    Thinking,
    Tool,
    Turn,
    agent_of,
    word_of,
)

from ._stream_json import piece_of, records_of, stream_event, whole_text

__all__ = ["ClaudeCode"]

#: The tools of Claude Code that start another agent.
SUBAGENT_TOOLS = frozenset({"Task", "Agent"})
#: The fields of a call that say best what it was asked to do, the first one wins.
TELLING = ("command", "file_path", "path", "pattern", "url", "query", "description")
#: The tokens that a model behind each short name reads at most.
WINDOW = 200_000


def _summary(value: Any) -> str:
    """One line that says what a call was asked to do."""
    for name in TELLING if isinstance(value, dict) else ():
        if isinstance(value.get(name), str):
            return str(value[name])
    try:
        if not isinstance(value, dict):
            return str(value or "")
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except RecursionError:
        return ""


def _call(key: str, name: str, value: Any) -> Agent | Tool:
    """A call that starts: a message to another agent, or a tool."""
    if name in SUBAGENT_TOOLS and isinstance(value, dict):
        text = value.get("description") or value.get("prompt") or ""
        return Agent(key, str(value.get("subagent_type") or "agent"), str(text))
    command = value.get("command") if isinstance(value, dict) else None
    bot = agent_of(command) if isinstance(command, str) else None
    if bot is not None:
        return Agent(key, bot, _summary(value))
    return Tool(key, name, _summary(value))


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    blocks = content if isinstance(content, list) else ()
    parts = [block.get("text") for block in blocks if isinstance(block, dict)]
    return "\n".join(part for part in parts if isinstance(part, str) and part)


class Records:
    """The output of one turn. vth makes a new one for every turn."""

    def __init__(self, turn: Turn) -> None:
        #: The id for the next turn. It is told with the answer: the program cannot go on with a
        #: turn that was cut off, so after a stop or a failure the chat stays where it was.
        self._conversation = turn.conversation_id
        #: The ids of the calls that are messages to another agent: their results are replies.
        self._agents: set[str] = set()
        self._text = ""
        self._usage: dict[str, Any] | None = None
        #: What the program says went wrong; an empty text is an error without a reason.
        self._error: str | None = None

    def line(self, text: str) -> Iterator[Event]:
        for record in records_of(text):
            yield from self._record(record)

    def _record(self, record: Mapping[str, Any]) -> Iterator[Event]:
        kind, conversation = record.get("type"), record.get("session_id")
        # The result of a conversation that could not be opened names another one, which has nothing.
        ended_well = kind == "result" and not record.get("is_error")
        if conversation and (ended_well or not self._conversation):
            self._conversation = str(conversation)
        if piece := piece_of(stream_event(record)):
            self._text += piece
            yield Text(piece)
        elif kind in ("assistant", "user"):
            # What a subagent does is not shown step by step: the subagent is one line.
            if not record.get("parent_tool_use_id"):
                yield from self._steps(record.get("message"))
            if kind == "assistant" and not self._text:
                self._text = whole_text(record)
        elif kind == "result":
            self._result(record)

    def _steps(self, message: Any) -> Iterator[Event]:
        """The thinking, the calls and their results in one message."""
        content = message.get("content") if isinstance(message, dict) else None
        for block in content if isinstance(content, list) else ():
            if not isinstance(block, dict):
                continue
            kind = block.get("type")
            if kind == "thinking" and block.get("thinking"):
                yield Thinking(str(block["thinking"]))
            elif kind == "tool_use" and block.get("id"):
                name = str(block.get("name") or "tool")
                call = _call(str(block["id"]), name, block.get("input"))
                if isinstance(call, Agent):
                    self._agents.add(call.key)
                yield call
            elif kind == "tool_result" and block.get("tool_use_id"):
                key = str(block["tool_use_id"])
                shown = Agent if key in self._agents else Tool
                state = "failed" if block.get("is_error") else "done"
                yield shown(key, state=state, output=_result_text(block.get("content")))

    def _result(self, record: Mapping[str, Any]) -> None:
        """The last record: the tokens, the cost, and the answer or the error."""
        if isinstance(record.get("usage"), dict):
            self._usage = dict(record["usage"])
            if "total_cost_usd" in record:
                self._usage["total_cost_usd"] = record["total_cost_usd"]
        said = record.get("result", "")
        if record.get("is_error"):
            self._error = str(said)
        elif not self._text and said:
            self._text = str(said)

    def end(self, code: int, errors: str) -> Answer | Failure:
        if code != 0 or self._error is not None:
            return Failure("exit", errors or self._error or self._text)
        return Answer(self._text, self._usage, conversation=self._conversation)


class ClaudeCode(ChatHarness):
    """Claude Code, `claude -p`."""

    name = "claude"
    display_name = "Claude Code"
    programs = ("claude",)
    # The program has no command that lists its models. Each short name stands for the newest model
    # of its family, so this list does not go out of date.
    models = (
        Model("fable", "Claude Fable (smartest)", context_window=WINDOW),
        Model("opus", "Claude Opus (powerful)", context_window=WINDOW),
        Model("sonnet", "Claude Sonnet (balanced)", context_window=WINDOW),
        Model("haiku", "Claude Haiku (fast and cheap)", context_window=WINDOW),
    )
    default_model = "haiku"
    efforts = ("low", "medium", "high", "xhigh", "max")
    instruction_file = "CLAUDE.md"
    home_variable = "CLAUDE_CONFIG_DIR"
    accepts_files = True
    colour = "#b8653f"

    def start(self, turn: Turn) -> Start | Failure:
        words = ["-p", word_of(turn.message)]
        if model := turn.model or turn.default_model:
            words += ["--model", model]
        if turn.effort:
            words += ["--effort", turn.effort]
        if turn.conversation_id:
            words += ["--resume", turn.conversation_id]
        # The folders of the attached files, so that the program may open what the message names.
        for folder in sorted({str(PurePath(file).parent) for file in turn.files}):
            words += ["--add-dir", folder]
        words += ["--verbose", "--output-format", "stream-json", "--include-partial-messages"]
        return Start([*words, *turn.extra_words])

    def reader(self, turn: Turn) -> Records:
        return Records(turn)
