"""Qwen Code in vth: the saved turns, which are those of the driver that vth had before this plugin
and one real turn with a tool, and what the class does with a line, a choice or an error that no
saved turn has.
"""

from __future__ import annotations

import json
import os
import random
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from vector_trading.extensions.testing import ExtensionCheckError, check_harness
from vector_trading.services.chat.harness_contract import (
    Agent,
    Answer,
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
from vector_trading.services.chat.harness_driver import PluginDriver, Translation
from vector_trading.services.chat.harnesses import get_db_path
from vector_trading.services.chat.items import ITEM_EVENTS, Transcript, session_items
from vector_trading.services.chat.store import ChatStore
from vth.community_kimnt93.qwen_code import QwenCode

#: The file that `make check` plays: the one of the core, and one real turn more, at its end.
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


# ---------------------------------------------------------------------------- the recorded turn

#: The one real turn of the program 0.35.1 with a tool, recorded for 1.1.0, with its ids and names
#: replaced. Its model asked for the file that is there, and not for the missing one.
RECORDED = next(turn for turn in DOCUMENT["turns"] if turn["name"] == "a-recorded-tool")


def test_the_recorded_turn_shows_its_tool() -> None:
    events, ended = read(*RECORDED["output"])
    assert [event for event in events if isinstance(event, Tool)] == [
        Tool("call_1", "read_file", "/work/note.txt", "running"),
        Tool("call_1", state="done", output="The word is lantern.\n"),
    ]
    assert isinstance(ended, Answer) and ended.response == "The word in note.txt is **lantern**."


def test_the_recorded_turn_shows_its_thinking() -> None:
    blocks = [
        block["thinking"]
        for record in RECORDED["output"]
        if record["type"] == "assistant"
        for block in record["message"]["content"]
        if block["type"] == "thinking"
    ]
    events, _ = read(*RECORDED["output"])
    assert [event for event in events if isinstance(event, Thinking)] == [
        Thinking(text) for text in blocks
    ]
    assert len(blocks) == 2 and blocks[0].startswith("Okay, let's see.")


def test_a_recorded_result_changed_to_an_error_is_a_failed_step() -> None:
    """The recorded result with `is_error` set to true, so changed: the model of the recorded turn
    never asked for the missing file."""
    changed = json.loads(json.dumps(RECORDED["output"]))
    for record in changed:
        for block in record.get("message", {}).get("content", []):
            if block["type"] == "tool_result":
                block["is_error"] = True
    assert kept(*changed) == [
        ("tool", "read_file", "/work/note.txt", "failed", "The word is lantern.")
    ]


def test_the_chat_keeps_the_recorded_steps(play: Callable[..., Any], tmp_path: Path) -> None:
    """As `vth chat send` does: the events of the turn go into its transcript, which is stored on
    the message of the person."""
    played = play(QwenCode, RECORDED)
    assert played.failure is None
    store = ChatStore(get_db_path(tmp_path))
    session = store.create_session(harness="qwen", model="local-model")
    asked = store.add_message(session.id, role="user", content=RECORDED["turn"]["message"])
    transcript = Transcript(tmp_path, lambda: datetime.now(UTC))
    for event in played.events:
        if event["event"] in ITEM_EVENTS:
            transcript.add(event)
    transcript.save(store.db_path, asked.id)
    kept_items = session_items(store.db_path, session.id)
    assert [item["kind"] for item in kept_items] == ["reasoning", "tool", "reasoning"]
    assert _step(kept_items[1]) == ("tool", "read_file", "note.txt", "done", "The word is lantern.")
    assert kept_items[0]["text"].startswith("Okay, let's see.")


# ---------------------------------------------------------------------------- the steps
# No line below is of a recorded turn: they are the records of the program, written by hand.


def message(kind: str, *blocks: Any, **fields: Any) -> dict[str, Any]:
    return {"type": kind, "message": {"content": list(blocks)}, **fields}


def use(key: str, name: str, **asked: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": key, "name": name, "input": asked}


def answered(key: str, text: str, failed: bool = False) -> dict[str, Any]:
    return {"type": "tool_result", "tool_use_id": key, "is_error": failed, "content": text}


def task(subtype: str, key: str, **data: Any) -> dict[str, Any]:
    return {"type": "system", "subtype": subtype, "data": {"tool_use_id": key, **data}}


class Chat:
    """What the chat of vth keeps of a turn: each line goes through the runner of vth into its
    transcript, as `vth chat send` does it."""

    def __init__(self) -> None:
        self._turn = Translation(QwenCode(), Turn("hello"))
        self._turn.start()
        self._transcript = Transcript(None, lambda: datetime(2027, 1, 1, tzinfo=UTC))

    def add(self, record: Any) -> None:
        for event in self._turn.line(json.dumps(record).encode("utf-8")):
            if event["event"] in ITEM_EVENTS:
                self._transcript.add(event)

    def steps(self) -> list[tuple[str, str, str, str, str]]:
        """The tools and agents: (kind, name, what it was asked, state, result)."""
        return [_step(item) for item in self._transcript.items if item["kind"] in ("tool", "agent")]


def _step(item: dict[str, Any]) -> tuple[str, str, str, str, str]:
    asked, result = ("input", "output") if item["kind"] == "tool" else ("text", "reply")
    return item["kind"], item["name"], item[asked], item["state"], item[result]


def kept(*records: Any) -> list[tuple[str, str, str, str, str]]:
    chat = Chat()
    for record in records:
        chat.add(record)
    return chat.steps()


class CommandOrMessage:
    """What the step of a `vth chat send --bot` says the bot was asked: the command before
    EquitySI/vth#1429, the message that it sends since. Equal to these two texts and no other."""

    def __init__(self, command: str, message: str) -> None:
        self.texts = (command, message)

    def __eq__(self, other: object) -> bool:
        return other in self.texts

    def __repr__(self) -> str:
        return " or ".join(map(repr, self.texts))


def test_each_use_of_a_tool_is_one_step_with_its_result() -> None:
    first = message("assistant", use("a", "read_file", file_path="x.txt"))
    second = message("assistant", use("b", "list_directory", path="src"))
    lines = [
        first,
        message("user", answered("a", "X")),
        second,
        message("user", answered("b", "no such folder", failed=True)),
    ]
    assert kept(*lines) == [
        ("tool", "read_file", "x.txt", "done", "X"),
        ("tool", "list_directory", "src", "failed", "no such folder"),
    ]


def test_two_calls_in_one_record_are_two_steps() -> None:
    both = message("assistant", use("a", "grep_search", pattern="f"), use("b", "read_file", n=1))
    results = message("user", answered("b", "B"), answered("a", "A"))
    assert kept(both, results) == [
        ("tool", "grep_search", "f", "done", "A"),
        ("tool", "read_file", '{"n": 1}', "done", "B"),
    ]


def test_a_call_without_a_result_stays_running_and_a_result_without_a_call_shows_nothing() -> None:
    call = message("assistant", use("a", "read_file", file_path="x"))
    assert kept(call, message("user", answered("z", "Z"))) == [
        ("tool", "read_file", "x", "running", "")
    ]
    assert read(message("user", answered("z", "Z")))[0] == []


def test_an_empty_thinking_block_shows_nothing_and_its_pieces_never() -> None:
    delta = stream("content_block_delta", delta={"type": "thinking_delta", "thinking": "hm"})
    empty = message("assistant", {"type": "thinking", "thinking": " \n"})
    full = message("assistant", {"type": "thinking", "thinking": "I read it."})
    events, _ = read(delta, empty, full, piece("ok"), {"type": "result"})
    assert events == [Thinking("I read it."), Text("ok")]


@pytest.mark.parametrize("failed", [False, True], ids=["done", "failed"])
def test_an_agent_in_the_foreground_is_one_step_without_its_own_steps(failed: bool) -> None:
    call = message("assistant", use("a", "agent", subagent_type="explore", description="Look"))
    its_own = [
        message("assistant", use("s", "read_file", file_path="x"), parent_tool_use_id="a"),
        message("user", answered("s", "X"), parent_tool_use_id="a"),
        message("assistant", {"type": "thinking", "thinking": "sub"}, parent_tool_use_id="a"),
        {**piece("sub words"), "parent_tool_use_id": "a"},
        {"type": "result", "is_error": True, "parent_tool_use_id": "a"},
    ]
    reply = message("user", answered("a", "Reply", failed=failed))
    events, ended = read(call, *its_own, reply, piece("Done."), {"type": "result"})
    state = "failed" if failed else "done"
    assert events == [
        Agent("a", "explore", "Look", "running"),
        Agent("a", state=state, output="Reply"),
        Text("Done."),
    ]
    assert ended == Answer("Done.")
    assert kept(call, *its_own, reply) == [
        ("agent", "explore", "Look", "failed" if failed else "replied", "Reply")
    ]


@pytest.mark.parametrize(
    ("status", "state"), [("completed", "replied"), ("failed", "failed"), ("cancelled", "failed")]
)
def test_an_agent_in_the_background_stays_running_until_its_notification(
    status: str, state: str
) -> None:
    call = message("assistant", use("a", "agent", description="Find", prompt="Find the word"))
    started = (call, task("task_started", "a"), message("user", answered("a", "Launched.")))
    assert kept(*started) == [("agent", "agent", "Find", "sent", "")]
    ended = task("task_notification", "a", status=status)
    assert kept(*started, ended) == [("agent", "agent", "Find", state, "")]


def test_a_command_in_the_background_stays_running_until_it_ends() -> None:
    call = message("assistant", use("c", "run_shell_command", command="sleep 9"))
    started = (call, task("task_started", "c"), message("user", answered("c", "Running.")))
    assert kept(*started) == [("tool", "run_shell_command", "sleep 9", "running", "")]
    done = task("task_notification", "c", status="completed")
    assert kept(*started, done) == [("tool", "run_shell_command", "sleep 9", "done", "")]


def test_a_notification_of_a_monitor_that_goes_on_ends_nothing() -> None:
    """Qwen Code sends `task_notification` with the status `running` for each event of a monitor."""
    started = (
        message("assistant", use("m", "monitor", command="tail log")),
        task("task_started", "m"),
        task("task_notification", "m", status="running"),
    )
    assert kept(*started) == [("tool", "monitor", "tail log", "running", "")]
    assert kept(*started, task("task_notification", "m", status="completed"))[0][3] == "done"


def test_a_command_that_writes_to_a_bot_is_a_message_to_it() -> None:
    command = "vth chat send --bot trader 'How is the book?'"
    call = message("assistant", use("c", "run_shell_command", command=command))
    # The reader says the command, whatever vth keeps of it.
    assert read(call)[0] == [Agent("c", "trader", command, "running")]
    asked = CommandOrMessage(command, "How is the book?")
    assert kept(call, message("user", answered("c", "Flat."))) == [
        ("agent", "trader", asked, "replied", "Flat.")
    ]


def test_a_good_result_after_an_error_is_an_answer() -> None:
    """An agent fails in the foreground: the program prints an error, goes on, and ends well."""
    failed = {"type": "result", "is_error": True, "error": {"message": "400 the model is gone"}}
    good = {"type": "result", "is_error": False, "result": "The agent failed, sorry."}
    answer = [stream("content_block_start"), piece("The agent failed, sorry.")]
    events, ended = read(piece(ERROR), failed, *answer, good)
    assert events == [Text("The agent failed, sorry.")]
    assert ended == Answer("The agent failed, sorry.")
    assert read(good, failed)[1] == Failure("exit", "400 the model is gone")


def test_the_text_of_the_answer_is_as_before_with_steps_between_its_pieces() -> None:
    events, ended = read(
        piece("I read it. "),
        message("assistant", use("c", "read_file", file_path="a")),
        message("user", answered("c", "ok"), {"type": "text", "text": "not shown"}),
        stream("content_block_start"),
        piece("Done."),
        {"type": "result"},
    )
    assert [event for event in events if isinstance(event, Text)] == [
        Text("I read it. "),
        Text("Done."),
    ]
    assert ended == Answer("I read it. Done.")


# ---------------------------------------------------------------------------- rules of the steps
# The steps of a turn are state that changes with records which can repeat or come in another
# order, so these rules were written before the code. R1 to R5 and R7 are Behaviour 1 to 6 of issue
# #120, with one thing more in R5: a notification with the status `running` ends nothing, because
# the monitor of Qwen Code sends one for each of its events. R6 is not in the issue: nobody has
# accepted it yet.
#
# R1  A `thinking` block of an `assistant` record is one Thinking with its text. An empty one shows
#     nothing, and neither do its pieces (`thinking_delta`).
# R2  A `tool_use` block of an `assistant` record is one step with the key of the call: the name of
#     the program, the field of the input that says most, `running`. One record can hold several.
# R3  The `tool_result` with that key, in a `user` record, makes the step `done`, or `failed` with
#     `is_error`, with its text. A result of a call that was never shown shows nothing.
# R4  The tool `agent`, and a shell command that writes to a bot, are messages to an agent. A record
#     with a `parent_tool_use_id` shows nothing and changes nothing.
# R5  After `task_started` a result changes nothing: the step is `running` and has no text.
#     `task_notification` ends it: `completed` is `done`, `running` changes nothing, any other
#     status is `failed`.
# R6  The records that follow a call can come in any order and any number of times: the step ends
#     the same.
# R7  The last `result` decides how the turn ended: a good one clears an earlier error.

#: The number of random cases of each rule.
CASES = int(os.environ.get("LOGIC_CASES", "300"))


def test_rule_r1_r2_every_block_of_a_record_is_one_step_in_its_place() -> None:
    rng = random.Random(1)
    for case in range(CASES):
        blocks: list[dict[str, Any]] = []
        expected: list[Event] = []
        for number in range(rng.randrange(6)):
            pick = rng.choice(["thinking", "empty", "blank", "tool", "text"])
            if pick == "thinking":
                blocks.append({"type": "thinking", "thinking": f"t{number}"})
                expected.append(Thinking(f"t{number}"))
            elif pick in ("empty", "blank"):
                blocks.append({"type": "thinking", "thinking": "" if pick == "empty" else " \n "})
            elif pick == "tool":
                blocks.append(use(f"c{number}", "read_file", file_path=f"f{number}"))
                expected.append(Tool(f"c{number}", "read_file", f"f{number}", "running"))
            else:
                blocks.append({"type": "text", "text": "words"})
        delta = {"type": "thinking_delta", "thinking": "piece"}
        pieces = [stream("content_block_delta", delta=delta)] * rng.randrange(3)
        events, _ = read(*pieces, message("assistant", *blocks), {"type": "result"})
        steps = [event for event in events if isinstance(event, (Agent, Thinking, Tool))]
        assert steps == expected, (case, blocks)


class Call(NamedTuple):
    """One call of a random turn: its record, those that follow it by name, and how it is shown."""

    made: dict[str, Any]
    after: dict[str, dict[str, Any]]
    shown: tuple[str, str, str | CommandOrMessage]  # kind, name, what it was asked
    ends: str | None  # "done", "failed", or None for a call that never ends
    result: str  # the text of its result, when it is in the foreground


def a_call(rng: random.Random, number: int) -> Call:
    key, what = f"call_{number}", rng.choice(["tool", "agent", "bot"])
    shown: tuple[str, str, str | CommandOrMessage]
    if what == "tool":
        made = use(key, "read_file", file_path=f"f{number}")
        shown = ("tool", "read_file", f"f{number}")
    elif what == "agent":
        made = use(key, "agent", subagent_type="explore", description=f"d{number}")
        shown = ("agent", "explore", f"d{number}")
    else:
        command = f"vth chat send --bot b{number} hi"
        made = use(key, "run_shell_command", command=command)
        shown = ("agent", f"b{number}", CommandOrMessage(command, "hi"))
    behind, ends = rng.random() < 0.5, rng.choice([None, "done", "failed"])
    after: dict[str, dict[str, Any]] = {}
    if behind:
        after["started"] = task("task_started", key)
        after["launched"] = message("user", answered(key, "launched"))
        if ends:
            status = "completed" if ends == "done" else rng.choice(["failed", "cancelled"])
            after["ended"] = task("task_notification", key, status=status)
        if rng.random() < 0.3:
            after["event"] = task("task_notification", key, status="running")
    elif ends:
        after["result"] = message("user", answered(key, f"out{number}", failed=ends == "failed"))
    return Call(message("assistant", made), after, shown, ends, f"out{number}")


def expected_step(call: Call, seen: set[str]) -> tuple[str, str, str | CommandOrMessage, str, str]:
    """How a step is shown is a matter of which records of its call came, not of their order."""
    state, result = "running", ""
    if "ended" in seen:
        state = str(call.ends)
    elif "started" not in seen and "result" in seen:
        state, result = str(call.ends), call.result
    elif "started" not in seen and "launched" in seen:
        state, result = "done", "launched"
    kind, name, asked = call.shown
    if kind == "agent":
        state = {"running": "sent", "done": "replied", "failed": "failed"}[state]
    return kind, name, asked, state, result


def noise(rng: random.Random, calls: list[Call]) -> dict[str, Any]:
    """A record that changes nothing: a step of another agent, or one that says nothing."""
    key = f"call_{rng.randrange(len(calls))}"
    says_nothing = [
        message("assistant", use("sub", "read_file", file_path="x"), parent_tool_use_id=key),
        message("user", answered(key, "not mine", failed=True), parent_tool_use_id=key),
        {**task("task_notification", key, status="failed"), "parent_tool_use_id": key},
        message("user", {"type": "text", "text": "a notice of the program"}),
        message("assistant", {"type": "thinking", "thinking": "hm"}),
        {"type": "system", "subtype": "a_new_record", "data": {"tool_use_id": key}},
        piece("words"),
    ]
    return rng.choice(says_nothing)


def test_rule_r2_to_r6_a_step_is_what_the_records_of_its_call_say() -> None:
    rng = random.Random(2)
    for case in range(CASES):
        calls = [a_call(rng, number) for number in range(rng.randint(1, 4))]
        # The call first, then what follows it in any order; some records again, and noise.
        queues = []
        for at, call in enumerate(calls):
            after = [(at, name, record) for name, record in call.after.items()]
            queues.append([(at, "made", call.made), *rng.sample(after, len(after))])
        lines: list[tuple[int | None, str, dict[str, Any]]] = []
        while any(queues):
            lines.append(rng.choice([queue for queue in queues if queue]).pop(0))
        for _ in range(rng.randrange(6)):
            first = rng.randrange(len(lines))
            lines.insert(rng.randint(first + 1, len(lines)), lines[first])
        for _ in range(rng.randrange(5)):
            lines.insert(rng.randint(0, len(lines)), (None, "noise", noise(rng, calls)))
        chat, order, seen = Chat(), [], [set() for _ in calls]
        for number, (at, name, record) in enumerate(lines):
            chat.add(record)
            if at is not None:
                if at not in order:
                    order.append(at)
                seen[at].add(name)
            expected = [expected_step(calls[at], seen[at]) for at in order]
            assert chat.steps() == expected, (case, number, [line[:2] for line in lines])


def test_rule_r7_the_last_result_decides_how_the_turn_ended() -> None:
    rng = random.Random(7)
    for case in range(CASES):
        lines: list[dict[str, Any]] = []
        said = ""
        for number in range(rng.randint(1, 4)):
            bad = rng.random() < 0.5
            lines.append(stream("content_block_start"))
            if bad and rng.random() < 0.5:  # the program sends the error as text too
                lines += [piece(ERROR[:4]), piece(ERROR[4:])]
            else:
                lines.append(piece(f"t{number} "))
                said += f"t{number} "
            error = {"type": "result", "is_error": True, "error": {"message": f"e{number}"}}
            lines.append(error if bad else {"type": "result"})
        events, ended = read(*lines)
        assert "".join(e.text for e in events if isinstance(e, Text)) == said, (case, lines)
        assert ended == (Failure("exit", f"e{number}") if bad else Answer(said)), (case, lines)


# ---------------------------------------------------------------------------- the saved file


def test_the_saved_file_holds_no_address_no_email_and_no_home_folder() -> None:
    """Also in the pieces of the recorded turn, put together: a path may be cut over several."""
    pieces: dict[str, str] = {}
    for record in RECORDED["output"]:
        delta = record.get("event", {}).get("delta", {})
        for name in ("thinking", "text", "partial_json"):
            pieces[name] = pieces.get(name, "") + str(delta.get(name, ""))
    assert pieces["thinking"] and pieces["text"] and pieces["partial_json"]
    held = SAVED.read_text(encoding="utf-8") + "\n".join(pieces.values())
    for pattern in (
        r"[A-Za-z][A-Za-z0-9+.-]*://",  # an address
        r"\b\d{1,3}(?:\.\d{1,3}){3}\b",  # an address as a number
        r"[\w.+-]+@[\w-]+\.\w+",  # an e-mail address
        r"/(?:home|Users|root)/|[A-Za-z]:\\+Users|~/",  # a home folder
    ):
        assert not re.search(pattern, held), pattern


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
