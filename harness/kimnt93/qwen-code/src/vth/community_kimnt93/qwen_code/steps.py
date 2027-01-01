"""What Qwen Code did in a turn: its thinking, and its tools with their results."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import Any

from vector_trading.services.chat.harness_contract import Agent, Event, Thinking, Tool, agent_of

#: The tool of Qwen Code that starts another agent.
SUBAGENT_TOOL = "agent"
#: The fields of a call that say best what it was asked to do, the first one wins.
TELLING = ("command", "file_path", "path", "pattern", "url", "query", "description")


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _summary(value: Any) -> str:
    """What a call was asked to do: its most telling field, else all of it."""
    try:
        if not isinstance(value, dict):
            return str(value or "")
        for name in TELLING:
            if isinstance(said := value.get(name), str):
                return said
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except RecursionError:  # a value from outside, nested too deep to be written
        return ""


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    blocks = content if isinstance(content, list) else ()
    parts = [block.get("text") for block in blocks if isinstance(block, dict)]
    return "\n".join(part for part in parts if isinstance(part, str) and part)


def _call(key: str, name: str, value: Any) -> Agent | Tool:
    """A call that starts: a message to another agent, or a tool."""
    asked = value if isinstance(value, dict) else {}
    if name == SUBAGENT_TOOL and isinstance(value, dict):
        agent = _text(asked.get("subagent_type")) or "agent"
        said = _text(asked.get("description")) or _text(asked.get("prompt"))
        return Agent(key, agent, said, "running")
    command = asked.get("command")
    bot = agent_of(command) if isinstance(command, str) else None
    if bot:
        return Agent(key, bot, _summary(value), "running")
    return Tool(key, name, _summary(value), "running")


class Steps:
    """The steps of one turn, by the ids of their calls.

    A step ends as the records of its call say, in whatever order those after the call come and
    however often. A call with a `task_started` or a `task_notification` goes on behind the turn:
    its result says only that it was started."""

    def __init__(self) -> None:
        #: The calls that were shown, and as what.
        self._shown: dict[str, type[Agent | Tool]] = {}
        #: The calls that go on behind the turn.
        self._behind: set[str] = set()

    def of(self, record: Mapping[str, Any]) -> Iterator[Event]:
        kind = record.get("type")
        if kind == "system":
            yield from self._task(record.get("subtype"), record.get("data"))
        elif kind in ("assistant", "user"):
            message = record.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            for block in content if isinstance(content, list) else ():
                if isinstance(block, dict):
                    yield from self._block(kind, block)

    def _block(self, kind: str, block: Mapping[str, Any]) -> Iterator[Event]:
        """One block of a message: a thinking, a call, or the result of one."""
        what = block.get("type")
        if kind == "assistant" and what == "thinking":
            if _text(block.get("thinking")).strip():
                yield Thinking(block["thinking"])
        elif kind == "assistant" and what == "tool_use":
            key = _text(block.get("id"))
            if key and key not in self._shown:
                step = _call(key, _text(block.get("name")) or "tool", block.get("input"))
                self._shown[key] = type(step)
                yield step
        elif kind == "user" and what == "tool_result":
            key = _text(block.get("tool_use_id"))
            if (shown := self._shown.get(key)) and key not in self._behind:
                state = "failed" if block.get("is_error") else "done"
                yield shown(key, state=state, output=_result_text(block.get("content")))

    def _task(self, subtype: Any, data: Any) -> Iterator[Event]:
        """A call behind the turn: that it was started, or how it ended."""
        if subtype not in ("task_started", "task_notification") or not isinstance(data, dict):
            return
        key, status = _text(data.get("tool_use_id")), data.get("status")
        if not key:
            return
        if subtype == "task_started":
            if key in self._behind:  # said before, or it has ended
                return
            state = "running"
        elif status == "running":  # a monitor that goes on tells of an event: nothing ended
            return
        else:
            state = "done" if status == "completed" else "failed"
        self._behind.add(key)
        if shown := self._shown.get(key):
            # Without the text that a result gave before: it said only that the call was started.
            yield shown(key, state=state, output="")
