"""Antigravity in vth: the saved turns, which are those of the driver that vth had before this plugin,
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
from vth.community_equitysi.antigravity import Antigravity

#: The file that `make check` plays; it is the one of the core, byte for byte.
SAVED = Path(__file__).with_name("harness_answers.json")
DOCUMENT = json.loads(SAVED.read_text(encoding="utf-8"))


def read(
    *records: Any, code: int = 0, errors: str = "", **asked: Any
) -> tuple[list[Event], Answer | Failure]:
    """What a new reader makes of the output `records`; a text is a line as it is."""
    reader = Antigravity().reader(Turn(**{"message": "hello", **asked}))
    lines = [record if isinstance(record, str) else json.dumps(record) for record in records]
    events: list[Event] = []
    for line in lines:
        for event in reader.line(line):
            events.append(event)
            if isinstance(event, End):
                return events, event.failure
    return events, reader.end(code, errors)


def words(**asked: Any) -> list[str]:
    start = Antigravity().start(Turn(**{"message": "hello", **asked}))
    assert isinstance(start, Start)
    return list(start.words)


# ---------------------------------------------------------------------------- the saved turns


def test_the_class_gives_the_saved_answers() -> None:
    check_harness(Antigravity, SAVED)


def test_another_answer_is_noticed() -> None:
    document = {**DOCUMENT, "turns": [json.loads(json.dumps(DOCUMENT["turns"][0]))]}
    document["turns"][0]["events"][-1]["response"] = "Something else."
    with pytest.raises(ExtensionCheckError, match="events is"):
        check_harness(Antigravity, document)


@pytest.mark.parametrize("turn", DOCUMENT["turns"], ids=lambda turn: turn["name"])
def test_a_program_that_prints_a_saved_turn_is_answered_the_same(
    play: Callable[..., Any], turn: dict[str, Any]
) -> None:
    played = play(Antigravity, turn)
    assert played.words == turn["words"]
    assert played.events == [{k: v for k, v in e.items() if v is not None} for e in turn["events"]]
    assert played.failure == (turn["failure"] and turn["failure"]["message"])


def piece(text: str, **fields: Any) -> dict[str, Any]:
    return {"event": "step_update", "step_update": {"text_delta": text, **fields}}


# ---------------------------------------------------------------------------- what is sent


def test_a_message_that_looks_like_an_option_stays_a_message() -> None:
    assert words(message="--help") == ["-p", "\n--help", "--output-format", "stream-json"]


def test_the_choices_of_the_person_are_in_the_command() -> None:
    sent = words(model="m", effort="low", conversation_id="c-1", extra_words=("--sandbox",))
    assert sent[2:8] == ["--model", "m", "--effort", "low", "--conversation", "c-1"]
    assert sent[-1] == "--sandbox"
    assert words(default_model="d")[2:4] == ["--model", "d"]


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


def test_a_byte_order_mark_does_not_lose_the_first_record() -> None:
    assert read("\ufeff" + json.dumps(piece("one")))[1] == Answer("one", None, "SUCCESS")


def test_the_id_of_the_conversation_is_that_of_the_result() -> None:
    last = {"event": "result", "result": {"conversation_id": "c-2", "status": "SUCCESS"}}
    first = piece("ok", conversation_id="c-1")
    assert read(first, first, last) == ([Text("ok")] * 2, Answer("okok", None, conversation="c-2"))
    assert read(first, conversation_id="c-0") == ([Text("ok")], Answer("ok", conversation="c-0"))


def test_the_text_of_the_result_is_shown_only_when_no_piece_came() -> None:
    last = {"event": "result", "result": {"response": "Whole", "status": "ERROR"}}
    assert read(last) == ([Text("Whole")], Answer("Whole", None, "ERROR"))
    assert read(piece("Part"), last)[1] == Answer("Part", None, "ERROR")
    assert read({"response": "Old", "status": "SUCCESS"})[1] == Answer("Old", None, "SUCCESS")


def test_the_last_tokens_count() -> None:
    last = {"event": "result", "result": {"usage": {"output_tokens": 2}}}
    ended = read(piece("a", usage={"output_tokens": 1}), last)[1]
    assert isinstance(ended, Answer) and ended.usage == {"output_tokens": 2}


# ---------------------------------------------------------------------------- what goes wrong


def test_a_sign_in_error_is_told_in_the_words_of_the_program() -> None:
    said = "You are not signed in. Run agy login."
    assert read(piece("x"), code=1, errors=said)[1] == Failure("exit", said)


def test_a_conversation_that_the_program_does_not_know_gives_no_conversation(
    play: Callable[..., Any],
) -> None:
    """Its error record names an id. Told to vth, that id would be asked for in every later message."""
    result = {"conversation_id": "c-1", "status": "ERROR"}
    refused = {"event": "result", "result": result}
    said = "conversation c-1 not found"
    assert read(refused, code=1, errors=said, conversation_id="c-1") == ([], Failure("exit", said))
    asked = {"message": "hello", "conversation_id": "c-1"}
    turn = {"turn": asked, "output": [refused], "errors": [said], "exit_code": 1}
    played = play(Antigravity, turn)
    assert played.events == [] and said in str(played.failure)


# ---------------------------------------------------------------------------- the models


def test_the_list_of_the_program_is_read() -> None:
    output = (
        "Fetching models...\n\x1b[1mgemini-a\x1b[0m\tGemini A\n* note\n\ngemini-b\ngemini-a  x\n"
    )
    assert Antigravity().parse_models(output) == [
        Model("gemini-a", "Gemini A"),
        Model("gemini-b", ""),
    ]
    assert Antigravity().parse_models('{"models": [\n') == Antigravity().parse_models("") == []


def test_the_default_must_be_one_that_the_program_lists() -> None:
    assert Antigravity.live_default and Antigravity.default_model == Antigravity.models[0].id


def test_every_model_has_the_efforts_of_the_class_and_nothing_is_started_for_them(
    tmp_path: Path,
) -> None:
    """The list does not say which ones a model takes."""
    program, started = tmp_path / "program", tmp_path / "started"
    program.write_text(f"#!/bin/sh\ntouch {started}\n")
    program.chmod(0o700)
    asked = PluginDriver(Antigravity).reasoning_levels(str(program), "gemini-a", cache_dir=tmp_path)
    assert asked.items == list(Antigravity.efforts) and not started.exists()
