"""What oh-my-pi did in a turn: its thinking, and its tools with their results."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import Any

from vector_trading.services.chat.harness_contract import Agent, Event, Thinking, Tool, agent_of

#: The tools that start another agent.
SUBAGENT_TOOLS = frozenset({"Task", "Agent"})
#: The fields of a call that say best what it was asked to do, the first one wins.
TELLING = ("command", "file_path", "path", "pattern", "url", "query", "description")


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


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    blocks = content if isinstance(content, list) else ()
    parts = [block.get("text") for block in blocks if isinstance(block, dict)]
    return "\n".join(part for part in parts if isinstance(part, str) and part)


class Steps:
    """The steps of one turn. What a tool prints while it runs is left out: its end has all of it."""

    def __init__(self) -> None:
        #: The ids of the calls that are messages to another agent: their results are replies.
        self._agents: set[str] = set()

    def of(self, record: Mapping[str, Any]) -> Iterator[Event]:
        kind, key = record.get("type"), str(record.get("toolCallId") or "")
        if kind == "message_update":
            event = record.get("assistantMessageEvent")
            if isinstance(event, dict) and event.get("type") == "thinking_end":
                text = event.get("content")
                if isinstance(text, str) and text.strip():
                    yield Thinking(text)
        elif kind == "tool_execution_start" and key:
            yield self._call(key, str(record.get("toolName") or "tool"), record.get("args"))
        elif kind == "tool_execution_end" and key:
            result = record.get("result")
            content = result.get("content") if isinstance(result, dict) else result
            shown = Agent if key in self._agents else Tool
            state = "failed" if record.get("isError") else "done"
            yield shown(key, state=state, output=_result_text(content))

    def _call(self, key: str, name: str, value: Any) -> Agent | Tool:
        """A call that starts: a message to another agent, or a tool."""
        asked = value if isinstance(value, dict) else {}
        if name in SUBAGENT_TOOLS and isinstance(value, dict):
            bot: str | None = str(asked.get("subagent_type") or "agent")
            text = str(asked.get("description") or asked.get("prompt") or "")
        else:
            command, text = asked.get("command"), _summary(value)
            bot = agent_of(command) if isinstance(command, str) else None
        if bot is None:
            return Tool(key, name, text, "running")
        self._agents.add(key)
        return Agent(key, bot, text, "running")
