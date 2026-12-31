"""What codex did in a turn: its thinking, commands, changes of files, tools and searches."""

from __future__ import annotations

import json
import shlex
from collections.abc import Iterator, Mapping
from pathlib import PurePath
from typing import Any, Literal

from vector_trading.services.chat.harness_contract import (
    Agent,
    Event,
    Notice,
    Thinking,
    Tool,
    agent_of,
)

#: The fields of a call that say best what it was asked to do, the first one wins.
TELLING = ("command", "file_path", "path", "pattern", "url", "query", "description")


def _summary(value: Any) -> str:
    """One line that says what a tool was asked to do."""
    for name in TELLING if isinstance(value, dict) else ():
        if isinstance(value.get(name), str):
            return str(value[name])
    try:
        if not isinstance(value, dict):
            return str(value or "")
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except RecursionError:
        return ""


def _script(command: str) -> str:
    """The script of `bash -lc '<script>'`; any other command as it is."""
    try:
        words = shlex.split(command)
    except ValueError:
        return command
    if len(words) == 3 and words[1] in ("-c", "-lc"):
        if words[0].rsplit("/", 1)[-1] in ("bash", "sh", "zsh"):
            return words[2]
    return command


def _state(kind: str, item: Mapping[str, Any]) -> Literal["running", "done", "failed"]:
    if kind in ("item.started", "item_started"):
        return "running"
    status, code = item.get("status"), item.get("exit_code")
    if status in ("failed", "declined") or (isinstance(code, int) and code != 0):
        return "failed"
    return "done" if status in (None, "completed") else "running"


def _output(item: Mapping[str, Any]) -> str:
    """What a tool of a server answered, or its error."""
    error, result = item.get("error"), item.get("result")
    if isinstance(error, dict) and error.get("message"):
        return str(error["message"])
    content = result.get("content") if isinstance(result, dict) else None
    if isinstance(content, str):
        return content
    blocks = content if isinstance(content, list) else ()
    parts = [block.get("text") for block in blocks if isinstance(block, dict)]
    return "\n".join(part for part in parts if isinstance(part, str) and part)


def steps_of(kind: str, item: Mapping[str, Any]) -> Iterator[Event]:
    """The step in one item of a record `kind` (started, updated or completed)."""
    key, what = str(item.get("id") or ""), item.get("type")
    state = _state(kind, item)
    if what == "reasoning":
        if item.get("text") and kind not in ("item.started", "item_started"):
            yield Thinking(str(item["text"]), key or None)
    elif what == "error":
        if item.get("message"):
            yield Notice(str(item["message"]), key or None)
    elif what == "command_execution":
        command = _script(str(item.get("command") or ""))
        printed = item.get("aggregated_output")
        output = None if printed is None else str(printed)
        bot = agent_of(command)
        if bot is not None:
            yield Agent(key, bot, command, state, output)
        else:
            yield Tool(key, "shell", command, state, output)
    elif what == "file_change":
        changes = item.get("changes")
        shown = ", ".join(
            f"{change.get('kind', 'update')} {PurePath(str(change.get('path', ''))).name}"
            for change in (changes if isinstance(changes, list) else ())
            if isinstance(change, dict)
        )
        yield Tool(key, "edit", shown, state)
    elif what == "mcp_tool_call":
        name = f"{item.get('server', 'mcp')}.{item.get('tool', 'tool')}"
        yield Tool(key, name, _summary(item.get("arguments")), state, _output(item))
    elif what == "web_search":
        query = item.get("query")
        yield Tool(key, "web_search", None if query is None else str(query), state)
