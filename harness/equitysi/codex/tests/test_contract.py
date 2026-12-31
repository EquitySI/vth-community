"""Codex in vth: the saved turns, which are those of the driver that vth had before this plugin,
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
    Agent,
    Answer,
    Connection,
    Conversation,
    End,
    Event,
    Failure,
    Model,
    Notice,
    Settings,
    Start,
    Text,
    Thinking,
    Tool,
    Turn,
)
from vector_trading.services.chat.harness_find import candidates
from vth.community_equitysi.codex import Codex, turn_usage

#: The file that `make check` plays; it is the one of the core, byte for byte.
SAVED = Path(__file__).with_name("harness_answers.json")
DOCUMENT = json.loads(SAVED.read_text(encoding="utf-8"))


def read(
    *records: Any, code: int = 0, errors: str = "", **asked: Any
) -> tuple[list[Event], Answer | Failure]:
    """What a new reader makes of the output `records`; a text is a line as it is."""
    reader = Codex().reader(Turn(**{"message": "hello", **asked}))
    lines = [record if isinstance(record, str) else json.dumps(record) for record in records]
    events: list[Event] = []
    for line in lines:
        for event in reader.line(line):
            events.append(event)
            if isinstance(event, End):
                return events, event.failure
    return events, reader.end(code, errors)


def words(**asked: Any) -> list[str]:
    start = Codex().start(Turn(**{"message": "hello", **asked}))
    assert isinstance(start, Start)
    return list(start.words)


# ---------------------------------------------------------------------------- the saved turns


def test_the_class_gives_the_saved_answers() -> None:
    check_harness(Codex, SAVED)


def test_another_answer_is_noticed() -> None:
    document = {**DOCUMENT, "turns": [json.loads(json.dumps(DOCUMENT["turns"][0]))]}
    document["turns"][0]["events"][-1]["response"] = "Something else."
    with pytest.raises(ExtensionCheckError, match="events is"):
        check_harness(Codex, document)


@pytest.mark.parametrize("turn", DOCUMENT["turns"], ids=lambda turn: turn["name"])
def test_a_program_that_prints_a_saved_turn_is_answered_the_same(
    play: Callable[..., Any], turn: dict[str, Any]
) -> None:
    played = play(Codex, turn)
    assert played.words == turn["words"]
    assert played.events == [{k: v for k, v in e.items() if v is not None} for e in turn["events"]]
    assert played.failure == (turn["failure"] and turn["failure"]["message"])


def item(kind: str, record: str = "item.completed", **fields: Any) -> dict[str, Any]:
    return {"type": record, "item": {"type": kind, **fields}}


def piece(text: str) -> dict[str, Any]:
    return {"type": "agent_message_delta", "delta": text}


# ---------------------------------------------------------------------------- what is sent


def test_a_message_that_looks_like_an_option_stays_a_message() -> None:
    assert words(message="--help") == ["exec", "--json", "--skip-git-repo-check", "\n--help"]


def test_the_choices_of_the_person_are_in_the_command() -> None:
    sent = words(model="m", effort="low", conversation_id="c-1", extra_words=("--oss",))
    assert sent[:2] == ["exec", "resume"]
    assert sent[4:] == ["-m", "m", "-c", 'model_reasoning_effort="low"', "--oss", "c-1", "hello"]
    assert words(default_model="d")[3:5] == ["-m", "d"]


def test_a_picture_is_attached_and_any_other_file_is_not() -> None:
    assert words(files=("/a/one.PNG", "/a/two.txt"))[1:3] == ["--image=/a/one.PNG", "--json"]


def test_a_picture_whose_path_has_a_comma_is_refused() -> None:
    refused = Codex().start(Turn("hello", files=("/a/b,c.png",)))
    assert isinstance(refused, Failure) and "comma: b,c.png" in refused.detail
    assert words(files=("/a/b,c.txt",))[1] == "--json"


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


def test_the_id_of_the_thread_is_told() -> None:
    events, _ = read({"type": "thread.started", "thread_id": "c-2"}, conversation_id="c-1")
    assert events == [Conversation("c-2")]


@pytest.mark.parametrize("named", ["-x", "../a", "", 5, None, ["c"], "a" * 129])
def test_a_thread_that_is_no_id_is_not_told(named: Any) -> None:
    assert read({"type": "thread.started", "thread_id": named}, piece("ok"))[0] == [Text("ok")]


def test_two_messages_have_a_blank_line_between_them_and_none_is_shown_twice() -> None:
    events, ended = read(
        piece("One"),
        item("agent_message", id="a", text="One."),
        item("agent_message", id="a", text="One."),
        item("agent_message", id="b", text="Two."),
    )
    assert events == [Text("One"), Text("."), Text("\n\nTwo.")]
    assert isinstance(ended, Answer) and ended.response == "One.\n\nTwo."


def test_a_command_is_shown_without_the_shell_around_it() -> None:
    asked = {"id": "c", "command": "bash -lc 'ls -l'"}
    events, _ = read(
        item("command_execution", "item.started", **asked),
        item("command_execution", **asked, aggregated_output="a", exit_code=0),
        item("command_execution", **asked, aggregated_output="no", exit_code=2),
    )
    assert events == [
        Tool("c", "shell", "ls -l", "running", None),
        Tool("c", "shell", "ls -l", "done", "a"),
        Tool("c", "shell", "ls -l", "failed", "no"),
    ]


def test_a_message_to_another_bot_is_shown_as_one() -> None:
    said = "vth chat send --bot risk hi"
    assert read(item("command_execution", "item.started", id="c", command=said))[0] == [
        Agent("c", "risk", said, "running", None)
    ]


def test_the_other_steps_are_shown() -> None:
    call = {"server": "s", "tool": "t", "arguments": {"path": "a"}}
    result = {"content": [{"type": "text", "text": "fine"}]}
    events, _ = read(
        item("reasoning", id="r", text="hm"),
        item("file_change", id="f", changes=[{"kind": "add", "path": "/a/b.py"}]),
        item("mcp_tool_call", id="m", **call, result=result),
        item("web_search", id="w", query="price"),
        item("error", id="e", message="careful"),
    )
    assert events == [
        Thinking("hm", "r"),
        Tool("f", "edit", "add b.py", "done"),
        Tool("m", "s.t", "a", "done", "fine"),
        Tool("w", "web_search", "price", "done"),
        Notice("careful", "e"),
    ]


def test_a_lost_network_is_told_until_the_service_answers() -> None:
    lost = {"type": "error", "message": "Reconnecting... waiting for network (https://x)"}
    events, ended = read(lost, lost, piece("ok"))
    assert [event for event in events if isinstance(event, Connection)] == [
        Connection(False, lost["message"]),
        Connection(False, lost["message"]),
        Connection(True),
    ]
    notices = [event for event in events if isinstance(event, Notice)]
    assert len(notices) == 1 and "https" not in notices[0].message
    assert isinstance(ended, Answer) and ended.response == "ok"


# ---------------------------------------------------------------------------- the tokens


def test_the_tokens_of_a_resumed_turn_are_the_total_less_the_one_before() -> None:
    total = {"type": "turn.completed", "usage": {"input_tokens": 12, "note": "x"}}
    first = read(total)[1]
    assert isinstance(first, Answer) and first.usage == total["usage"]
    asked = {"conversation_id": "c-1", "thread_usage": {"input_tokens": 5}}
    later = read(total, **asked)[1]
    assert isinstance(later, Answer) and later.usage == {"input_tokens": 7}
    other = read({"type": "thread.started", "thread_id": "c-2"}, total, **asked)[1]
    assert isinstance(other, Answer) and other.usage is None


def test_a_count_that_went_down_is_no_use_of_this_turn() -> None:
    assert turn_usage({"input_tokens": 1}, {"input_tokens": 5}) is None
    assert turn_usage({"input_tokens": True}, {"input_tokens": 0}) is None
    assert turn_usage({"input_tokens": 1}, None) is None


# ---------------------------------------------------------------------------- what goes wrong


def test_a_sign_in_error_is_told_in_the_words_of_the_program() -> None:
    said = "401 Unauthorized: sign in again with codex login"
    refused = {"type": "turn.failed", "error": {"message": said}}
    assert read(refused, code=1)[1] == Failure("exit", said)
    assert read(refused)[1] == Failure("failed", said)
    assert read(code=1, errors="Not logged in\n")[1] == Failure("exit", "Not logged in")


def test_a_turn_that_went_on_after_an_error_is_an_answer() -> None:
    lost, done = {"type": "error", "message": "stream lost"}, {"type": "turn.completed"}
    assert isinstance(read(lost, piece("ok"), done)[1], Answer)
    assert read(piece("ok"), lost)[1] == Failure("failed", "stream lost")


def test_an_end_without_a_reply_is_an_error() -> None:
    assert read({"type": "thread.started", "thread_id": "c"})[1] == Failure(
        "failed", "codex ended without a reply"
    )


# ---------------------------------------------------------------------------- the models


def test_the_list_of_the_program_is_read() -> None:
    listed = [
        {"slug": "a", "display_name": "A", "context_window": 9,
         "supported_reasoning_levels": [{"effort": "low"}, "high", None]},
        {"slug": "b", "visibility": "hide"}, 5, {"slug": 5},
        {"id": "c", "context_window": True},
    ]  # fmt: skip
    assert Codex().parse_models(json.dumps({"models": listed})) == [
        Model("a", "A", "", ("low", "high"), 9),
        Model("c", "c", ""),
    ]
    for output in ("", "[]", '{"models": 5}', '{"models": [', "[" * 100_000):
        assert Codex().parse_models(output) == []


def test_the_model_of_the_settings_is_the_default() -> None:
    assert Codex().models_of({"model": " my-model "}) == ("my-model", [])
    assert Codex().models_of({"model": 5}) == Codex().models_of({}) == ("gpt-6.1-sol", [])
    assert Codex.settings is not None and Codex.settings.fields == ("model",)


def test_the_program_is_looked_for_in_the_folder_of_the_container() -> None:
    assert Path("/opt/codex/bin/codex").resolve() in candidates(Codex)


def test_two_files_of_codex_are_read_and_no_other_field_of_them() -> None:
    """The manifest says the same (PKG-HAR-R3), so a person reads it before the install."""
    assert Codex.models_file == Settings(
        ".codex",
        "models_cache.json",
        (
            "models.*.slug",
            "models.*.display_name",
            "models.*.description",
            "models.*.visibility",
            "models.*.context_window",
            "models.*.supported_reasoning_levels.*.effort",
        ),
        models=("models.*.slug",),
    )
    assert Codex.settings == Settings(".codex", "config.toml", ("model",), models=("model",))
