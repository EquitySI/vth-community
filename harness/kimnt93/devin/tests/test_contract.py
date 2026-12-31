"""Devin in vth: the saved turns, which are those of the driver that vth had before this plugin,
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
from vth.community_kimnt93.devin import SIGNED_OUT, Devin

#: The file that `make check` plays; it is the one of the core, byte for byte.
SAVED = Path(__file__).with_name("harness_answers.json")
DOCUMENT = json.loads(SAVED.read_text(encoding="utf-8"))


def read(
    *records: Any, code: int = 0, errors: str = "", **asked: Any
) -> tuple[list[Event], Answer | Failure]:
    """What a new reader makes of the output `records`; a text is a line as it is."""
    reader = Devin().reader(Turn(**{"message": "hello", **asked}))
    lines = [record if isinstance(record, str) else json.dumps(record) for record in records]
    events: list[Event] = []
    for line in lines:
        for event in reader.line(line):
            events.append(event)
            if isinstance(event, End):
                return events, event.failure
    return events, reader.end(code, errors)


def words(**asked: Any) -> list[str]:
    start = Devin().start(Turn(**{"message": "hello", **asked}))
    assert isinstance(start, Start)
    return list(start.words)


# ---------------------------------------------------------------------------- the saved turns


def test_the_class_gives_the_saved_answers() -> None:
    check_harness(Devin, SAVED)


def test_another_answer_is_noticed() -> None:
    document = {**DOCUMENT, "turns": [json.loads(json.dumps(DOCUMENT["turns"][0]))]}
    document["turns"][0]["events"][-1]["response"] = "Something else."
    with pytest.raises(ExtensionCheckError, match="events is"):
        check_harness(Devin, document)


@pytest.mark.parametrize("turn", DOCUMENT["turns"], ids=lambda turn: turn["name"])
def test_a_program_that_prints_a_saved_turn_is_answered_the_same(
    play: Callable[..., Any], turn: dict[str, Any]
) -> None:
    played = play(Devin, turn)
    assert played.words == turn["words"]
    assert played.events == [{k: v for k, v in e.items() if v is not None} for e in turn["events"]]
    assert played.failure == (turn["failure"] and turn["failure"]["message"])


def piece(text: str) -> dict[str, Any]:
    return {"type": "text", "text": text}


# ---------------------------------------------------------------------------- what is sent


def test_the_message_is_the_last_word_after_the_end_of_the_options() -> None:
    fixed = ["-p", "--respect-workspace-trust", "false"]
    assert words(message="--help") == [*fixed, "--", "--help"]
    assert words(default_model="d") == [*fixed, "--model", "d", "--", "hello"]


def test_the_choices_of_the_person_are_in_the_command() -> None:
    sent = words(model="m", conversation_id="c-1", extra_words=("--verbose",))
    assert sent[3:] == ["--model", "m", "-r", "c-1", "--verbose", "--", "hello"]


# ---------------------------------------------------------------------------- what is shown


def test_a_plain_line_is_a_line_of_the_answer() -> None:
    events, ended = read("One", "", "  two  ", "three\rfour")
    assert events == [Text("One\n"), Text("two\n"), Text("three\n"), Text("four\n")]
    assert ended == Answer("One\ntwo\nthree\nfour")


@pytest.mark.parametrize(
    "record",
    [{"type": "a_new_record"}, {"type": []}, {"part": 5}, {"part": {"type": "text"}},
     {"part": {"type": "text", "text": ""}}, {"usage": 5}, {"text": 5}],
)  # fmt: skip
def test_an_unknown_record_shows_nothing_and_does_not_end_the_turn(record: dict[str, Any]) -> None:
    assert read(piece("Yes"), record, piece("."))[0] == [Text("Yes"), Text(".")]


@pytest.mark.parametrize("line", ['{"type": "te', "[1, 2]", "7", "[" * 100_000])
def test_a_cut_record_is_a_line_like_any_other(line: str) -> None:
    """The program prints plain lines, so what is no whole record may be a part of the answer."""
    assert read(line, piece("."))[0] == [Text(line + "\n"), Text(".")]


def test_the_id_of_the_conversation_is_found_in_a_line_and_in_a_record() -> None:
    assert read("Session ID: s-1")[1].conversation == "s-1"
    assert read({"session_id": "s-2"}, {"id": "s-3"}) == ([], Answer("", conversation="s-2"))
    assert read({"id": "prt_1", "text": "x"})[0] == [Text("x")]
    assert read({"session_id": "s-2"}, conversation_id="s-0")[1].conversation == "s-0"


def test_the_tokens_of_a_part_are_added_up() -> None:
    ended = read({"part": {"tokens": {"input": 2, "output": 3}}})[1]
    assert ended == Answer("", {"input_tokens": 2, "output_tokens": 3, "total_tokens": 5})
    assert read({"part": {"tokens": {"input": "2"}}})[1] == Answer(
        "", {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    )


# ---------------------------------------------------------------------------- what goes wrong


@pytest.mark.parametrize("line", ["How would you like to log in?", "Run `devin auth login` first"])
def test_a_question_about_the_sign_in_ends_the_turn_at_once(line: str) -> None:
    """Nobody can answer it in a chat, so the program would wait for ever."""
    assert read(line, piece("never read")) == (
        [End(Failure(sentence=SIGNED_OUT))],
        Failure(sentence=SIGNED_OUT),
    )


@pytest.mark.parametrize(
    "errors", ["Error: Not logged in", "try devin auth login", "Login canceled"]
)
def test_a_sign_in_error_is_told_as_one(errors: str) -> None:
    assert read(code=1, errors=errors)[1] == Failure(sentence=SIGNED_OUT)
    assert SIGNED_OUT in Devin.sign_in_sentences


def test_any_other_error_is_told_in_the_words_of_the_program() -> None:
    assert read(code=2, errors=" no \n")[1] == Failure(
        detail="no", sentence="Devin CLI exited with code {code}"
    )
    assert read({"type": "error", "error": {"message": "quota"}})[1] == Failure("said", "quota")
    assert read({"event": "error"})[1] == Failure("said", "Devin execution error")


# ---------------------------------------------------------------------------- the models


def test_the_list_of_the_program_is_read() -> None:
    listed = [{"model_uid": "a", "label": "A", "description": "x"}, 5, {}, {"id": "b"}]
    whole = [Model("a", "A", "x"), Model("b", "b", "")]
    for output in (listed, {"models": listed}, {"items": listed}):
        assert Devin().parse_models(json.dumps(output)) == whole
    assert Devin().parse_models("[" * 100_000) == Devin().parse_models("5") == []


def test_the_table_of_an_older_version_is_read() -> None:
    output = "Available models\n-----\nopus  Claude Opus\n\n# note\n<html>\n"
    assert Devin().parse_models(output) == [Model("opus")]


@pytest.mark.parametrize(
    ("output", "errors"), [("Error: Not logged in\n", ""), ("", "Run `devin auth login` first\n")]
)
def test_nobody_signed_in_is_the_reason_for_no_list(output: str, errors: str) -> None:
    assert Devin().no_models(output, errors) == Failure(sentence=SIGNED_OUT)
    assert Devin().no_models("", "the service is away") is None


def test_no_model_has_an_effort_and_nothing_is_started_to_ask(
    tmp_path: Path,
) -> None:
    """The program has no option for one."""
    program, started = tmp_path / "program", tmp_path / "started"
    program.write_text(f"#!/bin/sh\ntouch {started}\n")
    program.chmod(0o700)
    asked = PluginDriver(Devin).reasoning_levels(str(program), "opus", cache_dir=tmp_path)
    assert asked.items == [] and not started.exists()
