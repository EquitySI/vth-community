"""oh-my-pi in vth: the saved turns, which are those of the driver that vth had before this plugin,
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
    Start,
    Text,
    Thinking,
    Tool,
    Turn,
)
from vth.community_kimnt93.oh_my_pi import OhMyPi

#: The file that `make check` plays; it is the one of the core, byte for byte.
SAVED = Path(__file__).with_name("harness_answers.json")
DOCUMENT = json.loads(SAVED.read_text(encoding="utf-8"))


def read(
    *records: Any, code: int = 0, errors: str = "", **asked: Any
) -> tuple[list[Event], Answer | Failure]:
    """What a new reader makes of the output `records`; a text is a line as it is."""
    reader = OhMyPi().reader(Turn(**{"message": "hello", **asked}))
    lines = [record if isinstance(record, str) else json.dumps(record) for record in records]
    events: list[Event] = []
    for line in lines:
        for event in reader.line(line):
            events.append(event)
            if isinstance(event, End):
                return events, event.failure
    return events, reader.end(code, errors)


def words(**asked: Any) -> list[str]:
    start = OhMyPi().start(Turn(**{"message": "hello", **asked}))
    assert isinstance(start, Start)
    return list(start.words)


# ---------------------------------------------------------------------------- the saved turns


def test_the_class_gives_the_saved_answers() -> None:
    check_harness(OhMyPi, SAVED)


def test_another_answer_is_noticed() -> None:
    document = {**DOCUMENT, "turns": [json.loads(json.dumps(DOCUMENT["turns"][0]))]}
    document["turns"][0]["events"][-1]["response"] = "Something else."
    with pytest.raises(ExtensionCheckError, match="events is"):
        check_harness(OhMyPi, document)


@pytest.mark.parametrize("turn", DOCUMENT["turns"], ids=lambda turn: turn["name"])
def test_a_program_that_prints_a_saved_turn_is_answered_the_same(
    play: Callable[..., Any], turn: dict[str, Any]
) -> None:
    played = play(OhMyPi, turn)
    assert played.words == turn["words"]
    assert played.events == [{k: v for k, v in e.items() if v is not None} for e in turn["events"]]
    assert played.failure == (turn["failure"] and turn["failure"]["message"])


def update(kind: str, **fields: Any) -> dict[str, Any]:
    return {"type": "message_update", "assistantMessageEvent": {"type": kind, **fields}}


def piece(text: str) -> dict[str, Any]:
    return update("text_delta", delta=text)


def message(text: str = "", kind: str = "message_end", **fields: Any) -> dict[str, Any]:
    content = [{"type": "text", "text": text}]
    return {"type": kind, "message": {"role": "assistant", "content": content, **fields}}


# ---------------------------------------------------------------------------- what is sent


def test_a_message_that_looks_like_an_option_stays_a_message() -> None:
    assert words(message="--help") == ["-p", "--mode", "json", "\n--help"]


def test_the_choices_of_the_person_are_in_the_command() -> None:
    sent = words(model="m", effort="off", conversation_id="c-1", extra_words=("--no-lsp",))
    assert sent[3:] == ["--model", "m", "--thinking=off", "--resume", "c-1", "--no-lsp", "hello"]
    assert words(default_model="d")[3:5] == ["--model", "d"]


# ---------------------------------------------------------------------------- what is shown


@pytest.mark.parametrize(
    "line",
    ["", "no JSON", '{"type": "me', "[1, 2]", "7", '{"type": "a_new_record", "text": "?"}',
     '{"type": []}', '{"event": {}}', '{"type": "message_end", "message": 5}',
     '{"type": "message_update"}', "[" * 100_000, '{"n": ' + "9" * 5000 + "}"],
)  # fmt: skip
def test_a_cut_or_unknown_record_shows_nothing_and_does_not_end_the_turn(line: str) -> None:
    events, ended = read(piece("Yes"), line, piece("."), message())
    assert events == [Text("Yes"), Text(".")]
    assert isinstance(ended, Answer) and ended.response == "Yes."


def test_a_carriage_return_ends_a_line_too() -> None:
    events, _ = read("\ufeff" + json.dumps(piece("one")) + "\r" + json.dumps(piece("two")) + "\r")
    assert events == [Text("one"), Text("two")]


def test_the_id_of_the_conversation_is_told() -> None:
    assert read({"type": "session", "id": "c-2"}, conversation_id="c-1")[0] == [Conversation("c-2")]
    assert read({"type": "session", "id": 5})[0] == []


def test_a_whole_message_is_the_answer_only_when_no_piece_came() -> None:
    whole = read(message("Whole"))[1]
    assert isinstance(whole, Answer) and whole.response == "Whole"
    both = read(piece("Part"), message("Whole"))[1]
    assert isinstance(both, Answer) and both.response == "Part"


def test_a_tool_and_its_result_are_one_step() -> None:
    start = {"type": "tool_execution_start", "toolCallId": "t", "toolName": "web_search"}
    end = {"type": "tool_execution_end", "toolCallId": "t", "result": {"content": "found"}}
    assert read({**start, "args": {"query": "price"}}, end, {**end, "isError": True})[0] == [
        Tool("t", "web_search", "price", "running"),
        Tool("t", state="done", output="found"),
        Tool("t", state="failed", output="found"),
    ]


def test_a_message_to_another_agent_is_shown_as_one() -> None:
    start = {"type": "tool_execution_start", "toolCallId": "t"}
    end = {"type": "tool_execution_end", "toolCallId": "t", "result": "fine"}
    task = {**start, "toolName": "Task", "args": {"subagent_type": "review", "prompt": "Look"}}
    said = "vth chat send --bot risk hi"
    assert read(task, end)[0] == [
        Agent("t", "review", "Look", "running"),
        Agent("t", state="done", output="fine"),
    ]
    shell = {**start, "toolName": "bash", "args": {"command": said}}
    assert read(shell)[0] == [Agent("t", "risk", said, "running")]


def test_a_thinking_step_is_shown() -> None:
    assert read(update("thinking_end", content="hm"))[0] == [Thinking("hm")]
    assert read(update("thinking_end", content=" "))[0] == []


def test_a_lost_connection_is_told_until_the_service_answers() -> None:
    lost = {"type": "auto_retry_start", "errorMessage": "Couldn't connect to https://x"}
    events, _ = read(lost, lost, piece("ok"), message())
    assert [event for event in events if isinstance(event, Connection)] == [
        Connection(False, lost["errorMessage"]),
        Connection(False, lost["errorMessage"]),
        Connection(True),
    ]
    notices = [event for event in events if isinstance(event, Notice)]
    assert len(notices) == 1 and "https" not in notices[0].message
    refused = {"type": "auto_retry_start", "errorMessage": "500"}
    assert Connection(True) in read(lost, refused)[0]


def test_the_tokens_of_all_messages_are_added_up_and_none_twice() -> None:
    used = {"input": 2, "output": 1, "totalTokens": 3, "cost": {"total": 0.25}, "reasoning": 1}
    ended = read(
        message("a", usage=used), message("a", "turn_end", usage=used), message("b", usage=used)
    )[1]
    assert isinstance(ended, Answer) and ended.usage == {
        "total_cost_usd": 0.5, "input_tokens": 4, "output_tokens": 2, "cache_read_tokens": 0,
        "cache_write_tokens": 0, "total_tokens": 6, "reasoning_tokens": 2,
    }  # fmt: skip


# ---------------------------------------------------------------------------- what goes wrong


def test_a_sign_in_error_is_told_in_the_words_of_the_program() -> None:
    said = "No API key found for anthropic"
    assert read(code=1, errors=said + "\n")[1] == Failure("exit", said)
    assert read(message(stopReason="error", errorMessage=said))[1] == Failure("error", said)
    both = read(message(stopReason="error", errorMessage=said), code=1, errors="ended")[1]
    assert both == Failure("exit", f"ended ({said})")


def test_a_message_that_failed_is_an_error_until_a_later_one_is_good() -> None:
    failed = message(stopReason="aborted")
    assert read(piece("Ye"), failed)[1] == Failure("error", "omp stopped the reply (aborted)")
    assert isinstance(read(failed, piece("Yes"), message())[1], Answer)


def test_an_end_without_a_reply_is_an_error() -> None:
    assert read({"type": "session", "id": "c"})[1] == Failure("error", "omp ended without a reply")
    gave_up = {"type": "auto_retry_end", "success": False, "finalError": "quota"}
    assert read(gave_up)[1] == Failure("error", "quota")


# ---------------------------------------------------------------------------- the models


def test_the_list_of_the_program_is_read() -> None:
    listed = [
        {"selector": "s/a", "name": "A", "contextWindow": 9, "thinking": ["low", 5]},
        {"id": "b", "reasoning": False, "contextWindow": True}, 5, {}, {"id": "c"},
    ]  # fmt: skip
    assert OhMyPi().parse_models(json.dumps({"models": listed})) == [
        Model("s/a", "A", "", ("low",), 9),
        Model("b", "b", "", ()),
        Model("c", "c", ""),
    ]
    for output in ("", "[]", '{"models": 5}', '{"models": [', "[" * 100_000):
        assert OhMyPi().parse_models(output) == []


def test_the_list_may_take_20_seconds() -> None:
    """omp asks the services that the person signed in to before it prints it."""
    assert OhMyPi.models_limit == 20
