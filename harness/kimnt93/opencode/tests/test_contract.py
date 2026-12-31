"""OpenCode in vth: the saved turns, which are those of the driver that vth had before this plugin,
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
    Provider,
    Start,
    Text,
    Turn,
)
from vector_trading.services.chat.harness_driver import PluginDriver
from vth.community_kimnt93.opencode import CONFIG, OpenCode

#: The file that `make check` plays; it is the one of the core, byte for byte.
SAVED = Path(__file__).with_name("harness_answers.json")
DOCUMENT = json.loads(SAVED.read_text(encoding="utf-8"))


def read(
    *records: Any, code: int = 0, errors: str = "", **asked: Any
) -> tuple[list[Event], Answer | Failure]:
    """What a new reader makes of the output `records`; a text is a line as it is."""
    reader = OpenCode().reader(Turn(**{"message": "hello", **asked}))
    lines = [record if isinstance(record, str) else json.dumps(record) for record in records]
    events: list[Event] = []
    for line in lines:
        for event in reader.line(line):
            events.append(event)
            if isinstance(event, End):
                return events, event.failure
    return events, reader.end(code, errors)


def words(**asked: Any) -> list[str]:
    start = OpenCode().start(Turn(**{"message": "hello", **asked}))
    assert isinstance(start, Start)
    return list(start.words)


# ---------------------------------------------------------------------------- the saved turns


@pytest.mark.parametrize("turn", DOCUMENT["turns"], ids=lambda turn: turn["name"])
def test_the_class_gives_the_saved_answer(turn: dict[str, Any]) -> None:
    check_harness(OpenCode, {**DOCUMENT, "turns": [turn]})


def test_another_answer_is_noticed() -> None:
    document = {**DOCUMENT, "turns": [json.loads(json.dumps(DOCUMENT["turns"][0]))]}
    document["turns"][0]["events"][-1]["response"] = "Something else."
    with pytest.raises(ExtensionCheckError, match="events is"):
        check_harness(OpenCode, document)


@pytest.mark.parametrize("turn", DOCUMENT["turns"], ids=lambda turn: turn["name"])
def test_a_program_that_prints_a_saved_turn_is_answered_the_same(
    play: Callable[..., Any], turn: dict[str, Any]
) -> None:
    played = play(OpenCode, turn)
    assert played.words == turn["words"]
    assert played.events == [{k: v for k, v in e.items() if v is not None} for e in turn["events"]]
    assert played.failure == (turn["failure"] and turn["failure"]["message"])


def piece(text: str, **fields: Any) -> dict[str, Any]:
    return {"type": "text", "part": {"type": "text", "text": text, **fields}}


KEY_VARIABLE = "VT_PROVIDER_API_KEY"
OWN = Provider("my-llm", "https://llm.example.com/v1", KEY_VARIABLE)

# ---------------------------------------------------------------------------- what is sent


def test_the_message_is_the_last_word_after_the_end_of_the_options() -> None:
    assert words(message="--help") == ["run", "--format", "json", "--", "--help"]
    assert words(extra_words=("--", "x"))[3:] == ["--", "x", "hello"]


def test_the_choices_of_the_person_are_in_the_command() -> None:
    sent = words(model="s/m#low", effort="high", conversation_id="c-1", extra_words=("--pure",))
    assert sent[3:] == ["--model", "s/m#high", "--session", "c-1", "--pure", "--", "hello"]
    assert words(default_model="s/d")[3:5] == ["--model", "s/d"]


# ---------------------------------------------------------------------------- the custom provider


def test_a_custom_provider_is_handed_over_for_one_run_by_the_name_of_the_variable() -> None:
    start = OpenCode().start(Turn("hello", model="my-llm/a/b#low", provider=OWN))
    assert isinstance(start, Start)
    assert start.words[3:6] == ["--standalone", "--model", "my-llm/a/b#low"]
    assert list(start.environment) == [CONFIG]
    options = {"baseURL": OWN.base_url, "apiKey": "{env:" + KEY_VARIABLE + "}"}
    assert json.loads(start.environment[CONFIG]) == {
        "provider": {
            "my-llm": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "my-llm",
                "options": options,
                "models": {"a/b": {"name": "a/b"}},
            }
        }
    }


def test_a_provider_without_a_key_names_no_variable() -> None:
    own = Provider("my-llm", "https://llm.example.com/v1", None)
    start = OpenCode().start(Turn("hello", model="my-llm/m", provider=own))
    assert isinstance(start, Start)
    assert "apiKey" not in start.environment[CONFIG] and "env:" not in start.environment[CONFIG]


@pytest.mark.parametrize("model", [None, "other/m", "my-llm", "my-llm/", "my-llm/#low"])
def test_a_model_of_another_service_does_not_use_the_provider(model: str | None) -> None:
    start = OpenCode().start(Turn("hello", model=model, provider=OWN))
    assert isinstance(start, Start) and start.environment == {}
    assert "--standalone" not in start.words


def test_the_key_is_in_the_one_variable_that_vth_sets_and_nowhere_else(
    play: Callable[..., Any],
) -> None:
    """The program prints the key; neither its words nor the events hold it."""
    from vector_trading.extensions.testing import HARNESS_KEY

    own = {"name": "my-llm", "base_url": "https://llm.example.com/v1", "key": True}
    turn = {
        "turn": {"message": "hello", "model": "my-llm/m", "provider": own},
        "output": [piece("the key is {key}")],
        "errors": ["{key}"],
    }
    played = play(OpenCode, turn)
    assert played.holders == [KEY_VARIABLE]
    assert played.words is not None and "--standalone" in played.words
    assert HARNESS_KEY not in json.dumps([played.words, played.events, played.failure])
    assert "the key is " in json.dumps(played.events)


def test_a_provider_that_does_not_answer_ends_the_turn_at_once() -> None:
    again = {"type": "retry", "error": {"type": "connection_error", "message": "http://secret"}}
    asked: dict[str, Any] = {"model": "my-llm/m", "provider": OWN}
    ended = read(again, piece("never read"), **asked)[1]
    said = "the provider 'my-llm' did not answer at its base URL"
    assert ended == Failure("failed", f"{said} (connection_error)")
    strange = {"type": "retry", "error": {"type": "See http://secret"}}
    assert read(strange, **asked)[1] == Failure("failed", f"{said} (unknown)")
    assert isinstance(read(again, piece("ok"))[1], Answer)


# ---------------------------------------------------------------------------- what is shown


@pytest.mark.parametrize(
    "line",
    ["", "no JSON", '{"type": "te', "[1, 2]", "7", '{"type": "a_new_record", "text": "?"}',
     '{"type": []}', '{"event": 5}', '{"type": "text", "part": {}}', "[" * 100_000,
     '{"n": ' + "9" * 5000 + "}"],
)  # fmt: skip
def test_a_cut_or_unknown_record_shows_nothing_and_does_not_end_the_turn(line: str) -> None:
    assert read(piece("Yes"), line, piece(".")) == ([Text("Yes"), Text(".")], Answer("Yes."))


def test_a_carriage_return_ends_a_line_too() -> None:
    events, _ = read("\ufeff" + json.dumps(piece("one")) + "\r" + json.dumps(piece("two")) + "\r")
    assert events == [Text("one"), Text("two")]


def test_a_part_that_grows_is_shown_once() -> None:
    events, _ = read(piece("One", id="p"), piece("One two", id="p"), piece("One two", id="p"))
    assert events == [Text("One"), Text(" two")]


def test_the_answer_names_the_first_conversation() -> None:
    first = {"type": "step_start", "part": {"sessionID": "c-1"}}
    assert read(first, {"sessionID": "c-2"}) == ([], Answer("", conversation="c-1"))
    assert read(first, conversation_id="c-0") == ([], Answer("", conversation="c-0"))


def test_the_tokens_and_the_cost_are_those_of_the_last_step() -> None:
    tokens = {"input": 1, "output": 2, "reasoning": 3, "cache": {"read": 4, "write": 5}}
    done = {"type": "step_finish", "part": {"tokens": tokens, "cost": 0.5}}
    assert read(piece("ok"), done)[1] == Answer(
        "ok",
        {"input_tokens": 1, "output_tokens": 2, "reasoning_tokens": 3, "cache_read_tokens": 4,
         "cache_write_tokens": 5, "cost": 0.5},
    )  # fmt: skip


# ---------------------------------------------------------------------------- what goes wrong


def test_a_sign_in_error_is_told_in_the_words_of_the_program() -> None:
    said = "Unauthorized: run opencode auth login"
    assert read({"type": "error", "error": {"message": said}})[1] == Failure("exit", said)
    assert read(code=1, errors=said)[1] == Failure("exit", said)


def test_an_error_without_a_reason_is_an_error_too() -> None:
    assert read(piece("Ye"), {"type": "error"})[1] == Failure("exit", "Ye")


# ---------------------------------------------------------------------------- the program


@pytest.mark.parametrize("file", ["opencode", "opencode.exe"])
def test_the_program_is_found_where_its_installer_puts_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, file: str
) -> None:
    program = tmp_path / ".opencode/bin" / file
    program.parent.mkdir(parents=True)
    program.write_text("#!/bin/sh\necho 1.2.3\n")
    program.chmod(0o700)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "")
    assert PluginDriver(OpenCode).detect() == (str(program.resolve()), "1.2.3")


# ---------------------------------------------------------------------------- the models


def test_the_list_of_the_program_is_read() -> None:
    output = "Loading...\n\x1b[32ms/a\x1b[0m\ns/b  B\ns/a\n<html>\n"
    assert OpenCode().parse_models(output) == [Model("s/a"), Model("s/b")]
    assert OpenCode().parse_models('{"models": [\n') == []


def test_a_free_model_of_its_own_service_comes_before_a_paid_one() -> None:
    assert OpenCode().prefers_model("opencode/any") and not OpenCode().prefers_model("other/any")
    assert OpenCode.live_default and OpenCode.default_model == "opencode/big-pickle"


def test_every_model_has_the_efforts_of_the_class_and_nothing_is_started_for_them(
    tmp_path: Path,
) -> None:
    """The list does not say which ones a model takes."""
    program, started = tmp_path / "program", tmp_path / "started"
    program.write_text(f"#!/bin/sh\ntouch {started}\n")
    program.chmod(0o700)
    asked = PluginDriver(OpenCode).reasoning_levels(str(program), "s/a", cache_dir=tmp_path)
    assert asked.items == list(OpenCode.efforts) and not started.exists()
