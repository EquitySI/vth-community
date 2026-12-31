"""The class with the saved turns of its program (`check_harness`), and the reader on lines that a
program may print. No program is started, no account is used and nothing is sent.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from vector_trading.extensions.testing import ExtensionCheckError, check_harness
from vector_trading.services.chat.harness_contract import Answer, Event, Failure, Text, Turn
from vth.community_your_login.my_harness import SIGNED_OUT, MyAgent

ANSWERS = Path(__file__).with_name("harness_answers.json")


def read(*lines: str, code: int = 0, errors: str = "") -> tuple[list[Event], Answer | Failure]:
    """What a new reader makes of the output `lines` and the exit code."""
    reader = MyAgent().reader(Turn("hello"))
    return [event for line in lines for event in reader.line(line)], reader.end(code, errors)


def test_the_class_gives_the_saved_answers() -> None:
    check_harness(MyAgent, ANSWERS)


def test_another_answer_is_noticed() -> None:
    """The saved turns are compared: a changed one fails."""
    document = json.loads(ANSWERS.read_text(encoding="utf-8"))
    document["turns"][0]["events"][-1]["response"] = "Something else."
    with pytest.raises(ExtensionCheckError, match="events is"):
        check_harness(MyAgent, document)


def test_a_message_that_starts_with_a_dash_is_no_option() -> None:
    assert MyAgent().start(Turn("--help")).words == ["run", "--json", "\n--help"]


@pytest.mark.parametrize("line", ["", "Warning: old", '{"type": "te', "[1]", '{"type": "new"}'])
def test_a_line_it_does_not_know_means_nothing(line: str) -> None:
    text = '{"type": "text", "text": "hello"}'
    assert read(line, text, line) == ([Text("hello")], Answer())


def test_a_failed_turn_has_one_reason() -> None:
    error = '{"type": "error", "text": "%s"}'
    assert read(error % "signed out", code=1)[1] == Failure(sentence=SIGNED_OUT)
    assert read(error % "too long", code=2)[1] == Failure("exit", "too long")
    assert read(code=2, errors="no such option")[1] == Failure("exit", "no such option")


def test_the_settings_file_of_the_program_names_the_default_model() -> None:
    assert MyAgent().models_of({"model": "my-2"}) == ("my-2", ())
    assert MyAgent().models_of({}) == (None, ())
