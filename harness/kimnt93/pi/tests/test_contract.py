"""pi in vth: the saved turns, which are those of the driver that vth had before this plugin,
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
from vth.community_kimnt93.pi import BAD_SESSION, OTHER_FOLDER, Pi

#: The file that `make check` plays; it is the one of the core, byte for byte.
SAVED = Path(__file__).with_name("harness_answers.json")
DOCUMENT = json.loads(SAVED.read_text(encoding="utf-8"))


def read(
    *records: Any, code: int = 0, errors: str = "", **asked: Any
) -> tuple[list[Event], Answer | Failure]:
    """What a new reader makes of the output `records`; a text is a line as it is."""
    reader = Pi().reader(Turn(**{"message": "hello", **asked}))
    lines = [record if isinstance(record, str) else json.dumps(record) for record in records]
    events: list[Event] = []
    for line in lines:
        for event in reader.line(line):
            events.append(event)
            if isinstance(event, End):
                return events, event.failure
    return events, reader.end(code, errors)


def words(**asked: Any) -> list[str]:
    start = Pi().start(Turn(**{"message": "hello", **asked}))
    assert isinstance(start, Start)
    return list(start.words)


# ---------------------------------------------------------------------------- the saved turns


def test_the_class_gives_the_saved_answers() -> None:
    check_harness(Pi, SAVED)


def test_another_answer_is_noticed() -> None:
    document = {**DOCUMENT, "turns": [json.loads(json.dumps(DOCUMENT["turns"][0]))]}
    document["turns"][0]["events"][-1]["response"] = "Something else."
    with pytest.raises(ExtensionCheckError, match="events is"):
        check_harness(Pi, document)


@pytest.mark.parametrize("turn", DOCUMENT["turns"], ids=lambda turn: turn["name"])
def test_a_program_that_prints_a_saved_turn_is_answered_the_same(
    play: Callable[..., Any], turn: dict[str, Any]
) -> None:
    played = play(Pi, turn)
    assert played.words == turn["words"]
    assert played.events == [{k: v for k, v in e.items() if v is not None} for e in turn["events"]]
    assert played.failure == (turn["failure"] and turn["failure"]["message"])


def piece(text: str) -> dict[str, Any]:
    event = {"type": "text_delta", "delta": text}
    return {"type": "message_update", "assistantMessageEvent": event}


def message(text: str = "", kind: str = "message_end", **fields: Any) -> dict[str, Any]:
    content = [{"type": "text", "text": text}]
    return {"type": kind, "message": {"role": "assistant", "content": content, **fields}}


# ---------------------------------------------------------------------------- what is sent


def test_the_message_is_the_last_word_and_never_an_option_or_a_file() -> None:
    assert words(message="--help") == ["--mode", "json", "--", "--help"]
    assert words(message="@notes") == ["--mode", "json", "--", "\n@notes"]


def test_a_turn_with_no_choice_leaves_the_model_to_the_program() -> None:
    assert "--model" not in words(default_model="d") and Pi.default_model == ""


def test_the_choices_of_the_person_are_in_the_command() -> None:
    sent = words(model="s/m", effort="off", conversation_id="c-1", extra_words=("--no-tools",))
    chosen = ["--model", "s/m", "--thinking", "off", "--session", "c-1"]
    assert sent[2:] == [*chosen, "--no-tools", "--", "hello"]


@pytest.mark.parametrize("named", ["../a", "a.jsonl", "a/b", "-r", "a b", "a\\b"])
def test_a_conversation_that_could_be_a_file_is_refused(named: str) -> None:
    assert Pi().start(Turn("hello", conversation_id=named)) == Failure("error", BAD_SESSION)


def test_an_effort_that_pi_does_not_know_is_refused() -> None:
    refused = Pi().start(Turn("hello", effort="very"))
    assert isinstance(refused, Failure) and "'very' is not one of off" in refused.detail


# ---------------------------------------------------------------------------- what is shown


@pytest.mark.parametrize(
    "line",
    ["", "no JSON", '{"type": "me', "[1, 2]", "7", '{"type": "a_new_record", "text": "?"}',
     '{"type": []}', '{"type": "message_end", "message": 5}', '{"type": "message_update"}',
     "[" * 100_000, '{"n": ' + "9" * 5000 + "}"],
)  # fmt: skip
def test_a_cut_or_unknown_record_shows_nothing_and_does_not_end_the_turn(line: str) -> None:
    events, ended = read(piece("Yes"), line, piece("."), message())
    assert (events, ended) == ([Text("Yes"), Text(".")], Answer("Yes."))


def test_two_messages_have_a_blank_line_between_them() -> None:
    _, ended = read(
        piece("One"), message("One"), message("", "message_start"), piece("Two"), message()
    )
    assert ended == Answer("One\n\nTwo")
    assert read(message("Whole"))[1] == Answer("Whole")


def test_the_message_of_the_person_is_not_shown() -> None:
    mine = {
        "type": "message_end",
        "message": {"role": "user", "content": [{"type": "text", "text": "Hi"}]},
    }
    assert read(mine, message("ok"))[0] == [Text("ok")]


def test_the_answer_names_the_conversation_when_it_is_one() -> None:
    last = {"type": "message_end", "message": {"role": "assistant", "content": []}}
    told = read({"type": "session", "id": "c-2"}, last, conversation_id="c-1")
    assert told == ([], Answer("", conversation="c-2"))
    assert read({"type": "session", "id": "../a"}, last) == ([], Answer(""))


def test_the_tokens_of_all_messages_are_added_up() -> None:
    used = {"input": 2, "output": 1, "totalTokens": 3, "cost": {"total": 0.25}}
    ended = read(message("a", usage=used), message("b", usage=used), message("c", usage=5))[1]
    assert isinstance(ended, Answer) and ended.usage == {
        "total_cost_usd": 0.5, "input_tokens": 4, "output_tokens": 2, "cache_read_tokens": 0,
        "cache_write_tokens": 0, "total_tokens": 6,
    }  # fmt: skip


# ---------------------------------------------------------------------------- what goes wrong


@pytest.mark.parametrize(
    ("errors", "told"),
    [("No API key found for acme.\nmore", "No API key found for acme. Sign pi in on this PC: pi auth login acme"),
     ("OAuth refresh failed for acme: invalid_grant tok_1",
      "OAuth refresh failed for acme (invalid_grant). Sign pi in on this PC: pi auth login acme"),
     ('Authentication failed for "A b". 401 tok_1',
      'Authentication failed for "<provider>" (401). Sign pi in on this PC: pi auth login <provider>'),
     ("No models available. x", "No models available. Sign pi in on this PC: pi auth login <provider>")],
)  # fmt: skip
def test_a_sign_in_error_names_the_command_and_no_part_of_a_token(errors: str, told: str) -> None:
    assert read(code=1, errors=errors)[1] == Failure("exit", told)


def test_any_other_error_is_its_first_line_that_is_no_warning() -> None:
    errors = "\x1b]0;pi\x07\x1b[33mWarning: old\x1b[0m\n\n\x1b[31mError: quota\x1b[0m\nstack\n"
    assert read(code=1, errors=errors)[1] == Failure("exit", "Error: quota")


def test_a_message_that_failed_is_an_error_until_a_later_one_is_good() -> None:
    failed = message(stopReason="error", errorMessage="quota")
    assert read(failed)[1] == Failure("error", "quota")
    assert read(message(stopReason="aborted"))[1] == Failure(
        "error", "pi stopped the reply (aborted)"
    )
    assert isinstance(read(failed, message("ok"))[1], Answer)


def test_an_end_without_a_reply_is_an_error() -> None:
    assert read()[1] == Failure("error", "pi ended without a reply")
    asks = "Session found in different project: /a. Fork?"
    assert read(errors=asks)[1] == Failure("error", OTHER_FOLDER)


# ---------------------------------------------------------------------------- the program


@pytest.mark.parametrize(
    ("printed", "version"),
    [("1.8.0\n", "1.8.0"), ("1.8.0-beta.1", "1.8.0-beta.1"), ("1.8.0\rnote", "1.8.0"),
     ("pi 3.14 calculator", None), ("3.14", None), ("", None)],
)  # fmt: skip
def test_another_program_with_the_name_pi_is_not_taken_for_it(
    printed: str, version: str | None
) -> None:
    assert Pi().parse_version(printed) == version


def test_a_program_with_the_name_pi_is_passed_over_for_the_right_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    printed = {tmp_path / "bin/pi": "pi 3.14 calculator", tmp_path / ".local/bin/pi": "1.8.0"}
    for program, version in printed.items():
        program.parent.mkdir(parents=True)
        program.write_text(f"#!/bin/sh\necho {version}\n")
        program.chmod(0o700)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    right = str((tmp_path / ".local/bin/pi").resolve())
    assert PluginDriver(Pi).detect() == (right, "1.8.0")


def test_the_list_of_the_program_is_read_by_its_columns() -> None:
    output = (
        "A notice\n"
        "provider  model    context  max-out  thinking  images\n"
        "acme      a-1      200K     64K      yes       no\r\n"
        "acme      b        8K       4K       no        no\n"
        "\n"
    )
    assert Pi().parse_models(output) == [
        Model("acme/a-1", "a-1", "acme, context 200K, max output 64K", Pi.efforts),
        Model("acme/b", "b", "acme, context 8K, max output 4K", ()),
    ]
    assert Pi().parse_models("No models available.") == []


def test_nobody_signed_in_is_the_reason_for_no_list() -> None:
    said = "No models available. Sign pi in on this PC: pi auth login <provider>"
    assert Pi().no_models("No models available. x\n", "") == Failure("said", said)
    assert Pi().no_models("", "the service is away") is None
