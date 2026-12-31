"""`tests/turn.py`, the author's one real turn, run here against a stand-in for the program that prints
a version, the models and the first saved turn. The program of the agent is not started.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
SAVED = json.loads((HERE / "harness_answers.json").read_text(encoding="utf-8"))
FIRST = SAVED["turns"][0]
ASKED = next((saved["words"] for saved in SAVED.get("lists", []) if saved["words"]), None)

_PROGRAM = """#!{python} -IS
import json, sys
plan = json.load(open({plan!r}, encoding="utf-8"))
kind = "version" if sys.argv[1:] == ["--version"] else "turn"
kind = "list" if sys.argv[1:] == plan["words"] else kind
print(kind, file=open(plan["started"], "a", encoding="utf-8"))
sys.stdout.write(plan[kind])
"""

# `turn.py` with the class of this entry as one that has its model chosen from the list of the program:
# vth then asks for that list before the turn.
_ASKS_FIRST = """
import runpy, sys
from vector_trading.services.chat import harness_driver
from vector_trading.services.chat.harness_contract import Model

class AsksFirst(harness_driver.PluginDriver):
    def __init__(self, cls, **more):
        changed = {
            "models_words": ("list-models",),
            "live_default": True,
            "parse_models": lambda self, output: [Model(name) for name in output.split()],
        }
        super().__init__(type(cls.__name__, (cls,), changed), **more)

harness_driver.PluginDriver = AsksFirst
del sys.argv[0]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def _printed(lines: list[Any]) -> str:
    return "".join((x if isinstance(x, str) else json.dumps(x)) + "\n" for x in lines)


def _without_none(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in event.items() if v is not None} for event in events]


def turn(folder: Path, *words: str, asks_first: bool = False) -> str:
    """What `turn.py` prints for the message of the first saved turn."""
    program, plan = folder / "program", folder / "plan.json"
    texts: dict[str, Any] = {"version": "1.2.3\n", "turn": _printed(FIRST["output"])}
    texts |= {"list": _printed(FIRST.get("models", [])), "words": ASKED}
    if asks_first:
        texts |= {"list": "listed-model\n", "words": ["list-models"]}
    texts["started"] = str(folder / "started")
    plan.write_text(json.dumps(texts), encoding="utf-8")
    program.write_text(_PROGRAM.format(python=sys.executable, plan=str(plan)), encoding="utf-8")
    program.chmod(0o700)
    done = subprocess.run(
        [sys.executable, *(["-c", _ASKS_FIRST] if asks_first else []), str(HERE / "turn.py")]
        + ["--program", str(program), *words, FIRST["turn"]["message"]],
        env={"PATH": os.environ["PATH"], "HOME": str(folder), "VT_HOME": str(folder / "vt")},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_a_real_turn_prints_the_events_that_vth_shows(tmp_path: Path) -> None:
    events = [json.loads(line) for line in turn(tmp_path).split("\n") if line]
    assert _without_none(events) == _without_none(FIRST["events"])


def test_a_real_turn_can_be_printed_for_the_saved_answers(tmp_path: Path) -> None:
    item = json.loads(turn(tmp_path, "--save-as", "again"))
    for name in ("output", "words", "opened", "failure"):
        assert item[name] == FIRST[name], name


def test_a_turn_works_when_the_program_is_asked_for_its_models_first(tmp_path: Path) -> None:
    item = json.loads(turn(tmp_path, "--save-as", "again", asks_first=True))
    started = (tmp_path / "started").read_text(encoding="utf-8").split()
    assert started[-2:] == ["list", "turn"]
    assert (item["output"], item["failure"]) == (FIRST["output"], None)
    *steps, result = _without_none(FIRST["events"])  # the result now names the model vth chose
    assert _without_none(item["events"]) == [*steps, {**result, "model": "listed-model"}]
