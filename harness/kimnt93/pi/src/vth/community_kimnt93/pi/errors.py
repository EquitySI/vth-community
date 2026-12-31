"""The error texts of pi: what a person is shown of them."""

from __future__ import annotations

import re

#: The sentences of pi that mean that nobody is signed in, in the order they are tried. The first
#: group is the service; a sentence without one has an empty group.
SENTENCES = tuple(
    (re.compile(pattern), sentence)
    for pattern, sentence in (
        (r"OAuth refresh failed for ([^\s:,;\"']+)", "OAuth refresh failed for {p}"),
        (r'Authentication failed for "([^"\n]*)"', 'Authentication failed for "{p}"'),
        (r"No API key found for (\S+?)\.(?=\s|$)", "No API key found for {p}"),
        (r"No API key found for the selected model\.()", "No API key found for the selected model"),
        (r"No models available\.()", "No models available"),
        (r"No model selected\.()", "No model selected"),
    )
)
SERVICE = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
CODE = re.compile(
    r"invalid_refresh_token|invalid_grant|refresh_token_expired|refresh_token_reused"
    r"|refresh_token_invalidated|token_expired|unauthorized",
    re.IGNORECASE,
)
STATUS = re.compile(r"\b(?:400|401|403)\b")
#: The colours, cursor moves and window titles of a terminal, and what is left of control signs.
TERMINAL = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-?]*[ -/]*[@-~]|\x1b[@-Z\\-_]")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def signed_out(text: str) -> str | None:
    """The sentence of pi in `text` that says that nobody is signed in, with the command that signs
    in. Nothing else of `text` is in it but a known code, so no part of a token is shown."""
    for pattern, sentence in SENTENCES:
        found = pattern.search(text)
        if found is None:
            continue
        named = found.group(1).rstrip(".")
        service = named if SERVICE.fullmatch(named) else "<provider>"
        code = CODE.search(text) or STATUS.search(text)
        why = f" ({code.group(0).lower()})" if code else ""
        command = f"Sign pi in on this PC: pi auth login {service}"
        return f"{sentence.format(p=service)}{why}. {command}"
    return None


def _first_line(text: str) -> str:
    """The first line that says something and is no warning."""
    lines = (CONTROL.sub("", line).strip() for line in TERMINAL.sub("", text).split("\n"))
    return next((line for line in lines if line and not line.startswith("Warning:")), "")


def told(text: str) -> str:
    """What a person is shown of an error text; vth takes out what looks like a secret."""
    return signed_out(text) or _first_line(text)
