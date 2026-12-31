"""The `stream-json` output that the programs of two chat harnesses share: Claude Code and Qwen Code
print one JSON record a line, and name the pieces of an answer alike.

Only what both mean in the same way is here. It is pure, and no line makes it raise: a line that is
cut off, nested too deep or something else is no record.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import Any

__all__ = ["piece_of", "records_of", "stream_event", "whole_text"]


def records_of(line: str) -> Iterator[dict[str, Any]]:
    """The JSON objects of one line of output. vth cuts the output at line feeds; a carriage return
    ends a line too."""
    for part in line.split("\r"):
        try:
            record = json.loads(part.strip().lstrip("\ufeff"))
        except (ValueError, RecursionError):
            continue
        if isinstance(record, dict):
            yield record


def stream_event(record: Mapping[str, Any]) -> Mapping[str, Any]:
    """The event in a `stream_event` record; an empty one for any other record."""
    event = record.get("event")
    return event if record.get("type") == "stream_event" and isinstance(event, dict) else {}


def piece_of(event: Mapping[str, Any]) -> str:
    """The next piece of the answer in an event of the stream; an empty one when it has none."""
    delta = event.get("delta")
    if event.get("type") != "content_block_delta" or not isinstance(delta, dict):
        return ""
    text = delta.get("text") if delta.get("type") == "text_delta" else None
    return text if isinstance(text, str) else ""


def whole_text(record: Mapping[str, Any]) -> str:
    """The text of a whole message (an `assistant` record), its text blocks joined."""
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return "".join(
        str(block.get("text") or "")
        for block in (content if isinstance(content, list) else ())
        if isinstance(block, dict) and block.get("type") == "text"
    )
