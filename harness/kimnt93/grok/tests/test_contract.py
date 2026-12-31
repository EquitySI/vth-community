"""Grok Build in vth: the saved turns, which are those of the driver that vth had before this plugin,
and what the class does with a line, a choice or an error that no saved turn has.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from vector_trading.extensions.testing import ExtensionCheckError, check_harness
from vector_trading.services.chat.harness_contract import (
    Answer,
    End,
    Event,
    Failure,
    Model,
    Start,
    Text,
    Turn,
)
from vector_trading.services.chat.harness_driver import PluginDriver
from vth.community_kimnt93.grok import GrokBuild

#: The file that `make check` plays; it is the one of the core, byte for byte.
SAVED = Path(__file__).with_name("harness_answers.json")
DOCUMENT = json.loads(SAVED.read_text(encoding="utf-8"))


def read(
    *records: Any, code: int = 0, errors: str = "", **asked: Any
) -> tuple[list[Event], Answer | Failure]:
    """What a new reader makes of the output `records`; a text is a line as it is."""
    reader = GrokBuild().reader(Turn(**{"message": "hello", **asked}))
    lines = [record if isinstance(record, str) else json.dumps(record) for record in records]
    events: list[Event] = []
    for line in lines:
        for event in reader.line(line):
            events.append(event)
            if isinstance(event, End):
                return events, event.failure
    return events, reader.end(code, errors)


def words(**asked: Any) -> list[str]:
    start = GrokBuild().start(Turn(**{"message": "hello", **asked}))
    assert isinstance(start, Start)
    return list(start.words)


# ---------------------------------------------------------------------------- the saved turns


def test_the_class_gives_the_saved_answers() -> None:
    check_harness(GrokBuild, SAVED)


def test_another_answer_is_noticed() -> None:
    document = {**DOCUMENT, "turns": [json.loads(json.dumps(DOCUMENT["turns"][0]))]}
    document["turns"][0]["events"][-1]["response"] = "Something else."
    with pytest.raises(ExtensionCheckError, match="events is"):
        check_harness(GrokBuild, document)


@pytest.mark.parametrize("turn", DOCUMENT["turns"], ids=lambda turn: turn["name"])
def test_a_program_that_prints_a_saved_turn_is_answered_the_same(
    play: Callable[..., Any], turn: dict[str, Any]
) -> None:
    played = play(GrokBuild, turn)
    assert played.words == turn["words"]
    assert played.events == [{k: v for k, v in e.items() if v is not None} for e in turn["events"]]
    assert played.failure == (turn["failure"] and turn["failure"]["message"])


def piece(text: str) -> dict[str, Any]:
    return {"type": "text", "data": text}


# ---------------------------------------------------------------------------- what is sent


def test_the_message_is_the_last_word_after_the_end_of_the_options() -> None:
    fixed = ["-p", "--output-format", "streaming-json"]
    assert words(message="--help") == [*fixed, "--", "--help"]


def test_a_turn_with_no_choice_leaves_the_model_to_the_program() -> None:
    assert "-m" not in words(default_model="d") and GrokBuild.default_model == ""


def test_the_choices_of_the_person_are_in_the_command() -> None:
    sent = words(model="m", effort="low", conversation_id="c-1", extra_words=("--debug",))
    chosen = ["-m", "m", "--reasoning-effort", "low", "--resume", "c-1"]
    assert sent[3:] == [*chosen, "--debug", "--", "hello"]


# ---------------------------------------------------------------------------- what is shown


@pytest.mark.parametrize(
    "line",
    ["", "no JSON", '{"type": "te', "[1, 2]", "7", '{"type": "a_new_record", "text": "?"}',
     '{"type": []}', '{"event": {}}', "[" * 100_000, '{"n": ' + "9" * 5000 + "}"],
)  # fmt: skip
def test_a_cut_or_unknown_record_shows_nothing_and_does_not_end_the_turn(line: str) -> None:
    events, ended = read(piece("Yes"), line, piece("."))
    assert [event for event in events if isinstance(event, Text)] == [Text("Yes"), Text(".")]
    assert isinstance(ended, Answer) and ended.response == "Yes."


def test_a_carriage_return_ends_a_line_too() -> None:
    events, _ = read("\ufeff" + json.dumps(piece("one")) + "\r" + json.dumps(piece("two")) + "\r")
    assert events == [Text("one"), Text("two")]


def test_what_the_model_thinks_is_not_shown() -> None:
    assert read({"type": "thought", "data": "hm"}, piece("ok"))[0] == [Text("ok")]


def test_the_id_of_the_conversation_is_that_of_the_last_record() -> None:
    first, last = {"type": "start", "sessionId": "c-1"}, {"type": "end", "sessionId": "c-2"}
    assert read(first, last) == ([], Answer("", conversation="c-2"))
    assert read(first, conversation_id="c-0") == ([], Answer("", conversation="c-0"))
    assert read(last, conversation_id="c-0") == ([], Answer("", conversation="c-2"))


def test_the_tokens_and_the_cost_are_kept() -> None:
    last = {"type": "end", "usage": {"input_tokens": 1}, "total_cost_usd": 0.5}
    assert read(piece("ok"), last)[1] == Answer("ok", {"cost": 0.5, "input_tokens": 1})


# ---------------------------------------------------------------------------- what goes wrong


def test_a_sign_in_error_is_told_in_the_words_of_the_program() -> None:
    said = "Not authenticated. Run grok login."
    assert read(code=1, errors=said)[1] == Failure("exit", said)
    assert read({"type": "error", "message": said})[1] == Failure("exit", said)


def test_an_error_without_a_reason_is_an_error_too() -> None:
    assert read(piece("Ye"), {"type": "error"})[1] == Failure("exit", "Ye")
    assert read({"type": "end", "error": "quota"})[1] == Failure("exit", "quota")
    assert read({"type": "error", "error": {"type": "limit"}})[1] == Failure("exit", "limit")


def test_a_turn_that_the_program_calls_cancelled_was_stopped() -> None:
    assert read({"type": "end", "stopReason": "cancelled"})[1] == Failure("stopped")


# ---------------------------------------------------------------------------- the program


@pytest.mark.parametrize("file", ["grok", "grok.exe"])
def test_the_program_is_found_where_its_installer_puts_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, file: str
) -> None:
    program = tmp_path / ".grok/bin" / file
    program.parent.mkdir(parents=True)
    program.write_text("#!/bin/sh\necho 1.2.3\n")
    program.chmod(0o700)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "")
    assert PluginDriver(GrokBuild).detect() == (str(program.resolve()), "1.2.3")


# ---------------------------------------------------------------------------- the models


def test_the_list_of_the_program_is_read_and_its_default_is_marked() -> None:
    output = "You are logged in\n\nDefault model: b\n\nAvailable models:\n  - a\n  * b (default)\n"
    assert GrokBuild().parse_models(output) == [Model("a"), Model("b", is_default=True)]
    listed = [Model("a"), Model("grok-4.6", is_default=True)]
    assert GrokBuild().parse_models("- a\n- grok-4.6\n") == listed


def test_a_bare_list_is_read_and_other_lines_are_no_models() -> None:
    assert GrokBuild().parse_models("a\nb  text\n<html>\n") == [Model("a"), Model("b")]
    assert GrokBuild().parse_models("You are not authenticated.\n") == []


def test_every_model_has_the_efforts_of_the_class_and_nothing_is_started_for_them(
    tmp_path: Path,
) -> None:
    """The list does not say which ones a model takes."""
    program, started = tmp_path / "program", tmp_path / "started"
    program.write_text(f"#!/bin/sh\ntouch {started}\n")
    program.chmod(0o700)
    asked = PluginDriver(GrokBuild).reasoning_levels(str(program), "grok-4.6", cache_dir=tmp_path)
    assert asked.items == list(GrokBuild.efforts) and not started.exists()
