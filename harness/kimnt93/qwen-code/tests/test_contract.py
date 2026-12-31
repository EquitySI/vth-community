"""Qwen Code in vth: the saved turns, which are those of the driver that vth had before this plugin,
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
    Conversation,
    End,
    Event,
    Failure,
    Model,
    Notice,
    Start,
    Text,
    Turn,
)
from vector_trading.services.chat.harness_driver import PluginDriver
from vth.community_kimnt93.qwen_code import QwenCode

#: The file that `make check` plays; it is the one of the core, byte for byte.
SAVED = Path(__file__).with_name("harness_answers.json")
DOCUMENT = json.loads(SAVED.read_text(encoding="utf-8"))


def read(
    *records: Any, code: int = 0, errors: str = "", **asked: Any
) -> tuple[list[Event], Answer | Failure]:
    """What a new reader makes of the output `records`; a text is a line as it is."""
    reader = QwenCode().reader(Turn(**{"message": "hello", **asked}))
    lines = [record if isinstance(record, str) else json.dumps(record) for record in records]
    events: list[Event] = []
    for line in lines:
        for event in reader.line(line):
            events.append(event)
            if isinstance(event, End):
                return events, event.failure
    return events, reader.end(code, errors)


def words(**asked: Any) -> list[str]:
    start = QwenCode().start(Turn(**{"message": "hello", **asked}))
    assert isinstance(start, Start)
    return list(start.words)


# ---------------------------------------------------------------------------- the saved turns


def test_the_class_gives_the_saved_answers() -> None:
    check_harness(QwenCode, SAVED)


def test_another_answer_is_noticed() -> None:
    document = {**DOCUMENT, "turns": [json.loads(json.dumps(DOCUMENT["turns"][0]))]}
    document["turns"][0]["events"][-1]["response"] = "Something else."
    with pytest.raises(ExtensionCheckError, match="events is"):
        check_harness(QwenCode, document)


@pytest.mark.parametrize("turn", DOCUMENT["turns"], ids=lambda turn: turn["name"])
def test_a_program_that_prints_a_saved_turn_is_answered_the_same(
    play: Callable[..., Any], turn: dict[str, Any]
) -> None:
    played = play(QwenCode, turn)
    assert played.words == turn["words"]
    assert played.events == [{k: v for k, v in e.items() if v is not None} for e in turn["events"]]
    assert played.failure == (turn["failure"] and turn["failure"]["message"])


ERROR = "[API Error: 401 sign in again]"


def stream(kind: str, **fields: Any) -> dict[str, Any]:
    return {"type": "stream_event", "event": {"type": kind, **fields}}


def piece(text: str) -> dict[str, Any]:
    return stream("content_block_delta", delta={"type": "text_delta", "text": text})


def whole(text: str, **fields: Any) -> dict[str, Any]:
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}], **fields}}


# ---------------------------------------------------------------------------- what is sent


def test_a_message_that_looks_like_an_option_stays_a_message() -> None:
    fixed = ["--output-format", "stream-json", "--include-partial-messages"]
    assert words(message="--help") == ["-p", "\n--help", *fixed]


def test_the_choices_of_the_person_are_in_the_command() -> None:
    sent = words(model="m", conversation_id="c-1", extra_words=("--debug",))
    assert sent[2:6] == ["--model", "m", "--resume", "c-1"] and sent[-1] == "--debug"
    assert words(default_model="d")[2:4] == ["--model", "d"]


def test_an_effort_is_refused() -> None:
    refused = QwenCode().start(Turn("hello", effort="high"))
    assert isinstance(refused, Failure) and "no reasoning level" in refused.detail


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


def test_a_whole_message_is_the_answer_only_when_no_piece_came() -> None:
    done = {"type": "result", "result": "Last"}
    assert read(whole("Whole"), done) == ([Text("Whole")], Answer("Whole"))
    assert read(piece("Part"), whole("Whole"), done)[1] == Answer("Part")
    assert read(done)[1] == Answer("Last")


def test_the_thinking_and_the_tools_are_not_shown() -> None:
    thinking = stream("content_block_delta", delta={"type": "thinking_delta", "thinking": "hm"})
    call = {"content": [{"type": "tool_use", "id": "t", "name": "x", "input": {}}]}
    assert read(thinking, {"type": "assistant", "message": call}, piece("ok"))[0] == [Text("ok")]


def test_the_id_of_the_conversation_is_told() -> None:
    first, last = {"type": "system", "session_id": "c-1"}, {"type": "result", "session_id": "c-2"}
    assert read(first, first, last)[0] == [Conversation("c-1"), Conversation("c-2")]
    assert read({"type": "system", "session_id": 5})[0] == []


def test_a_retry_is_told_once_with_its_attempt() -> None:
    again = {"type": "system", "subtype": "retry", "data": {"attempt": 1, "maxRetries": 3}}
    notices = [event for event in read(again, again)[0] if isinstance(event, Notice)]
    assert [n.message for n in notices] == [
        "Qwen Code got no answer and is trying again (attempt 1 of 3)"
    ]


def test_the_tokens_are_those_of_the_result() -> None:
    done = {"type": "result", "usage": {"output_tokens": 2}}
    assert read(whole("ok", usage={"output_tokens": 1}), done)[1] == Answer(
        "ok", {"output_tokens": 2}
    )


# ---------------------------------------------------------------------------- what goes wrong


def test_an_error_that_is_sent_as_text_is_never_shown_as_an_answer() -> None:
    parts = [piece(ERROR[:4]), piece(ERROR[4:])]
    refused = {"type": "result", "is_error": True, "error": {"message": "401 sign in again"}}
    assert read(*parts, refused, code=1) == ([], Failure("exit", "401 sign in again"))
    assert read(*parts) == ([], Failure("exit", ERROR))
    assert read(whole(ERROR)) == ([], Failure("exit", ERROR))


def test_an_answer_that_starts_like_an_error_is_shown_at_the_end() -> None:
    events, ended = read(piece(ERROR), piece(" is a text"), {"type": "result"})
    assert ended == Answer(ERROR + " is a text")
    assert events == [Text(ERROR + " is a text")]


def test_the_error_of_an_attempt_that_failed_is_dropped() -> None:
    again = {"type": "system", "subtype": "retry"}
    events, ended = read(piece(ERROR), again, piece("ok"), {"type": "result"})
    assert [event for event in events if isinstance(event, Text)] == [Text("ok")]
    assert ended == Answer("ok")


def test_a_sign_in_error_is_told_in_the_words_of_the_program() -> None:
    assert read(code=1, errors="Run /auth first")[1] == Failure("exit", "Run /auth first")


def test_an_end_without_a_reply_is_an_error() -> None:
    assert read({"type": "system"})[1] == Failure("failed", "Qwen Code ended without a reply")


# ---------------------------------------------------------------------------- the program


@pytest.mark.parametrize("file", ["qwen", "qwen.exe"])
def test_the_program_is_found_where_its_installer_puts_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, file: str
) -> None:
    program = tmp_path / ".qwen/bin" / file
    program.parent.mkdir(parents=True)
    program.write_text("#!/bin/sh\necho 1.2.3\n")
    program.chmod(0o700)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "")
    assert PluginDriver(QwenCode).detect() == (str(program.resolve()), "1.2.3")


# ---------------------------------------------------------------------------- the models


def test_the_models_are_those_of_the_settings_and_the_chosen_one_is_the_default() -> None:
    name, ids = "model.name", "modelProviders.*.*.id"
    listed = QwenCode().models_of({name: "b", ids: ["a", "b", "a"]})
    assert listed == ("b", [Model("a"), Model("b")])
    assert QwenCode().models_of({name: "z", ids: ["a"]}) == ("z", [Model("z"), Model("a")])
    assert QwenCode().models_of({ids: ["a"]}) == ("a", [Model("a")])
    assert QwenCode().models_of({}) == (None, [])


@pytest.mark.parametrize("named", ["https://host/v1", "-x", "", 5, "a b", "x" * 201])
def test_what_cannot_be_the_name_of_a_model_is_left_out(named: Any) -> None:
    assert QwenCode().models_of({"model.name": named}) == (None, [])


def test_no_field_of_the_settings_can_hold_a_key() -> None:
    assert QwenCode.settings is not None
    assert QwenCode.settings.fields == ("model.name", "modelProviders.*.*.id")


def test_the_two_fields_of_the_settings_hold_the_names_of_models() -> None:
    """So a long name is taken; without this, one of 40 characters is left out as a key."""
    settings = QwenCode.settings
    assert settings is not None
    assert settings.models == settings.fields == ("model.name", "modelProviders.*.*.id")
