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
ASKED = next((saved["words"] for saved in SAVED["lists"] if saved["words"]), None)

_PROGRAM = """#!{python} -IS
import json, sys
plan = json.load(open({plan!r}, encoding="utf-8"))
kind = "version" if sys.argv[1:] == ["--version"] else "turn"
sys.stdout.write(plan["list" if sys.argv[1:] == plan["words"] else kind])
"""


def _printed(lines: list[Any]) -> str:
    return "".join((x if isinstance(x, str) else json.dumps(x)) + "\n" for x in lines)


def turn(folder: Path, *words: str) -> str:
    """What `turn.py` prints for the message of the first saved turn."""
    program, plan = folder / "program", folder / "plan.json"
    texts: dict[str, Any] = {"version": "1.2.3\n", "turn": _printed(FIRST["output"])}
    texts |= {"list": _printed(FIRST.get("models", [])), "words": ASKED}
    plan.write_text(json.dumps(texts), encoding="utf-8")
    program.write_text(_PROGRAM.format(python=sys.executable, plan=str(plan)), encoding="utf-8")
    program.chmod(0o700)
    done = subprocess.run(
        [sys.executable, str(HERE / "turn.py"), "--program", str(program), *words]
        + [FIRST["turn"]["message"]],
        env={"PATH": os.environ["PATH"], "HOME": str(folder), "VT_HOME": str(folder / "vt")},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_a_real_turn_prints_the_events_that_vth_shows(tmp_path: Path) -> None:
    events = [json.loads(line) for line in turn(tmp_path).split("\n") if line]
    saved = [{k: v for k, v in event.items() if v is not None} for event in FIRST["events"]]
    assert [{k: v for k, v in event.items() if v is not None} for event in events] == saved


def test_a_real_turn_can_be_printed_for_the_saved_answers(tmp_path: Path) -> None:
    item = json.loads(turn(tmp_path, "--save-as", "again"))
    for name in ("output", "words", "opened", "failure"):
        assert item[name] == FIRST[name], name
