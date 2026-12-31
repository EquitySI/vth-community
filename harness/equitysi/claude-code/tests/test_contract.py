"""Claude Code in vth: the saved turns, which are those of the driver that vth had before this plugin,
and what the class does with a line, a file or an error that no saved turn has.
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
    Event,
    Failure,
    Text,
    Thinking,
    Tool,
    Turn,
)
from vth.community_equitysi.claude_code import ClaudeCode

#: The file that `make check` plays; it is the one of the core, byte for byte.
SAVED = Path(__file__).with_name("harness_answers.json")
TURNS = json.loads(SAVED.read_text(encoding="utf-8"))["turns"]


def line_of(kind: str, **fields: Any) -> str:
    return json.dumps({"type": kind, **fields})


def message(*blocks: dict[str, Any], kind: str = "assistant", **fields: Any) -> str:
    return line_of(kind, message={"content": list(blocks)}, **fields)


def piece(text: str) -> str:
    delta = {"type": "text_delta", "text": text}
    return line_of("stream_event", event={"type": "content_block_delta", "delta": delta})


def read(
    *lines: str, code: int = 0, errors: str = "", conversation: str | None = None
) -> tuple[list[Event], Answer | Failure]:
    """What a new reader makes of the output `lines` and the exit code."""
    reader = ClaudeCode().reader(Turn("hello", conversation_id=conversation))
    return [event for line in lines for event in reader.line(line)], reader.end(code, errors)


# ---------------------------------------------------------------------------- the saved turns


def test_the_class_gives_the_saved_answers() -> None:
    check_harness(ClaudeCode, SAVED)


def test_another_answer_is_noticed() -> None:
    document = json.loads(SAVED.read_text(encoding="utf-8"))
    document["turns"][0]["events"][-1]["response"] = "Something else."
    with pytest.raises(ExtensionCheckError, match="events is"):
        check_harness(ClaudeCode, document)


@pytest.mark.parametrize("turn", TURNS, ids=lambda turn: turn["name"])
def test_a_program_that_prints_a_saved_turn_is_answered_the_same(
    play: Callable[..., Any], turn: dict[str, Any]
) -> None:
    words, events, failure, _ = play(ClaudeCode, turn)
    assert words == turn["words"]
    assert events == [{k: v for k, v in e.items() if v is not None} for e in turn["events"]]
    assert failure == (turn["failure"] and turn["failure"]["message"])


# ---------------------------------------------------------------------------- what is sent


def words(**asked: Any) -> list[str]:
    return list(ClaudeCode().start(Turn(**{"message": "hello", **asked})).words)


def test_a_message_that_looks_like_an_option_stays_a_message() -> None:
    assert words(message="--version")[:2] == ["-p", "\n--version"]


def test_a_turn_with_no_choice_names_only_the_default_model() -> None:
    fixed = ["--verbose", "--output-format", "stream-json", "--include-partial-messages"]
    assert words() == ["-p", "hello", *fixed]
    assert words(default_model="haiku") == ["-p", "hello", "--model", "haiku", *fixed]


def test_a_resumed_conversation_and_the_extra_words_are_in_the_command() -> None:
    sent = words(model="opus", effort="low", conversation_id="c-1", extra_words=("--debug",))
    assert sent[2:8] == ["--model", "opus", "--effort", "low", "--resume", "c-1"]
    assert sent[-1] == "--debug"


def test_each_folder_of_the_attached_files_is_opened_once() -> None:
    sent = words(files=("/b/two.txt", "/a/one.png", "/b/three.txt"))
    assert [sent[i + 1] for i, word in enumerate(sent) if word == "--add-dir"] == ["/a", "/b"]
    assert not [word for word in sent if word.endswith((".txt", ".png"))]


# ---------------------------------------------------------------------------- what is shown


@pytest.mark.parametrize(
    "line",
    ["", "no JSON", '{"type": "assis', "[1, 2]", "7", '{"type": "a_new_record", "text": "?"}',
     '{"type": "assistant"}', '{"type": "assistant", "message": {"content": [1, {}]}}',
     '{"type": "stream_event", "event": []}', "[" * 100_000, '{"n": ' + "9" * 5000 + "}"],
)  # fmt: skip
def test_a_cut_or_unknown_record_shows_nothing_and_does_not_end_the_turn(line: str) -> None:
    events, ended = read(piece("Yes"), line, piece("."))
    assert events == [Text("Yes"), Text(".")]
    assert ended == Answer("Yes.")


def test_a_carriage_return_ends_a_line_too() -> None:
    events, _ = read("\ufeff" + piece("one") + "\r" + piece("two") + "\r")
    assert events == [Text("one"), Text("two")]


def test_a_whole_message_is_the_answer_only_when_no_piece_came() -> None:
    whole = message({"type": "text", "text": "One"}, {"type": "text", "text": " two"})
    assert read(whole) == ([], Answer("One two"))
    assert read(piece("Three"), whole)[1] == Answer("Three")
    assert read(line_of("result", result="Four"))[1] == Answer("Four")


def test_the_answer_names_a_new_conversation_and_that_of_the_result() -> None:
    first, last = line_of("system", session_id="c-1"), line_of("result", session_id="c-2")
    assert read(first, first) == ([], Answer("", conversation="c-1"))
    assert read(first, last, conversation="c-0") == ([], Answer("", conversation="c-2"))
    assert read(first, conversation="c-0") == ([], Answer("", conversation="c-0"))


def test_a_tool_call_and_its_result_are_one_step() -> None:
    call = {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}}
    done = {"type": "tool_result", "tool_use_id": "t1", "content": [{"text": "a"}, {"text": "b"}]}
    failed = {**done, "content": "no", "is_error": True}
    events, _ = read(message(call), message(done, kind="user"), message(failed, kind="user"))
    assert events == [
        Tool("t1", "Bash", "ls"),
        Tool("t1", state="done", output="a\nb"),
        Tool("t1", state="failed", output="no"),
    ]


@pytest.mark.parametrize(
    ("name", "asked", "bot", "text"),
    [("Task", {"subagent_type": "reviewer", "description": "Look"}, "reviewer", "Look"),
     ("Agent", {"prompt": "Look"}, "agent", "Look"),
     ("Bash", {"command": "vth chat send --bot risk hi"}, "risk", "vth chat send --bot risk hi")],
)  # fmt: skip
def test_a_message_to_another_agent_is_shown_as_one(
    name: str, asked: dict[str, Any], bot: str, text: str
) -> None:
    call = {"type": "tool_use", "id": "t1", "name": name, "input": asked}
    done = {"type": "tool_result", "tool_use_id": "t1", "content": "fine"}
    inside = message({"type": "thinking", "thinking": "hm"}, parent_tool_use_id="t1")
    events, _ = read(message(call), inside, message(done, kind="user"))
    assert events == [Agent("t1", bot, text), Agent("t1", state="done", output="fine")]


def test_a_thinking_block_is_shown() -> None:
    assert read(message({"type": "thinking", "thinking": "hm"}))[0] == [Thinking("hm")]


def test_a_call_that_names_no_known_field_shows_its_input() -> None:
    call = {"type": "tool_use", "id": "t1", "name": "Todo", "input": {"b": 1, "a": 2}}
    assert read(message(call))[0] == [Tool("t1", "Todo", '{"a": 2, "b": 1}')]


def test_the_tokens_and_the_cost_are_those_of_the_result() -> None:
    result = line_of("result", result="", usage={"input_tokens": 3}, total_cost_usd=0.5)
    assert read(piece("Yes"), result)[1] == Answer(
        "Yes", {"input_tokens": 3, "total_cost_usd": 0.5}
    )


# ---------------------------------------------------------------------------- what goes wrong


def test_a_sign_in_error_is_told_in_the_words_of_the_program() -> None:
    said = "Not logged in · Please run /login"
    assert read(line_of("result", is_error=True, result=said), code=1)[1] == Failure("exit", said)


def test_an_error_is_an_error_even_when_the_program_ends_with_0() -> None:
    assert read(piece("Ye"), line_of("result", is_error=True))[1] == Failure("exit", "Ye")


def test_a_conversation_that_the_program_does_not_know_gives_no_conversation(
    play: Callable[..., Any],
) -> None:
    """Its error record names an id. Told to vth, that id would be asked for in every later message."""
    said = "No conversation found with session ID: c-1"
    refused = line_of("result", is_error=True, result=said, session_id="c-1")
    assert read(refused, code=1, conversation="c-1") == ([], Failure("exit", said))
    asked = {"message": "hello", "conversation_id": "c-1"}
    played = play(ClaudeCode, {"turn": asked, "output": [refused], "exit_code": 1})
    assert played.events == [] and said in str(played.failure)


def test_the_error_output_says_it_first() -> None:
    result = line_of("result", is_error=True, result="in the record")
    assert read(result, code=1, errors="on the error output")[1] == Failure(
        "exit", "on the error output"
    )
    assert read(piece("Ye"), code=9)[1] == Failure("exit", "Ye")


# ---------------------------------------------------------------------------- the models


def test_the_models_are_the_four_short_names_with_all_efforts() -> None:
    assert [model.id for model in ClaudeCode.models] == ["fable", "opus", "sonnet", "haiku"]
    assert ClaudeCode.default_model == "haiku" and ClaudeCode.models_words == ()
    assert ClaudeCode.efforts == ("low", "medium", "high", "xhigh", "max")
    assert ClaudeCode.home_variable == "CLAUDE_CONFIG_DIR"
