"""One real turn of your program on this PC, through vth's own runner. For you, the author: no check
runs it.

    python tests/turn.py "Say hello in one word."
    python tests/turn.py --save-as "an answer" "Say hello in one word."

It starts the program with your rights and your sign-in, so the program sends what it always sends,
and the turn costs what a turn costs you. It runs in an empty folder of its own, unless `--folder`
names one. Ctrl+C ends the program and everything it started.

It prints what your class makes of the turn, one event a line. With `--save-as NAME` it prints the
turn as an item of `tests/harness_answers.json` instead. **Clean such an item before you save it:** no
key, account, name or path of a person belongs in that file.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from vector_trading.errors import CancelledError, ConfigError  # noqa: E402
from vector_trading.services.chat.drivers.base import SendRequest  # noqa: E402
from vector_trading.services.chat.harness_driver import PluginDriver  # noqa: E402
from vector_trading.services.chat.harness_run import Run  # noqa: E402
from vth.community_equitysi.antigravity import Antigravity  # noqa: E402


class Recorded(Run):
    """The runner of vth, which also remembers what went in and what came out."""

    saved: dict[str, Any] = {}

    def __init__(
        self, words: list[str], *, environment: dict[str, str] | None, **more: Any
    ) -> None:
        super().__init__(words, environment=environment, **more)
        given = environment or {}  # None: the program is asked for its list of models
        set_here = {k: v for k, v in given.items() if os.environ.get(k) != v}
        self.saved.update(words=words[1:], environment=set_here, output=[])

    def lines(self) -> Iterator[bytes]:
        for line in super().lines():
            self.saved["output"].append(line.decode("utf-8", errors="replace"))
            yield line

    def end(self) -> tuple[int, str]:
        code, errors = super().end()
        self.saved.update(exit_code=code, errors=errors.splitlines())
        return code, errors


def record_of(line: str) -> Any:
    """A line as the saved file has it: a JSON record as it is, any other line as its text."""
    try:
        value = json.loads(line)
    except (ValueError, RecursionError):
        return line
    return value if isinstance(value, dict) and json.dumps(value) == line else line


def main() -> int:
    parser = argparse.ArgumentParser(description="One real turn of the program on this PC.")
    parser.add_argument("message")
    parser.add_argument("--program", help="the program's file, when it is not on PATH")
    parser.add_argument("--model")
    parser.add_argument("--effort", help="a reasoning level of the program")
    parser.add_argument("--conversation", help="the id of a conversation to go on with")
    parser.add_argument("--folder", type=Path, help="the folder the program works in")
    parser.add_argument("--save-as", metavar="NAME", help="print the turn for the saved answers")
    asked = parser.parse_args()
    driver = PluginDriver(Antigravity, start=Recorded)
    path, version = driver.detect(asked.program)
    if path is None:
        names = " or ".join(Antigravity.programs)
        print(f"{names} was not found, or it did not print its version.", file=sys.stderr)
        return 1
    print(f"{path}, version {version}", file=sys.stderr)
    opened: list[str] = []
    events: list[dict[str, Any]] = []
    failure = None
    with tempfile.TemporaryDirectory(prefix="vth-turn-") as empty:
        request = SendRequest(
            prompt=asked.message,
            session_id="s_turn",
            model=asked.model,
            reasoning=asked.effort,
            conversation_id=asked.conversation,
            cwd=asked.folder or Path(empty),
            on_conversation=opened.append,
        )
        try:
            with closing(driver.send(path, request)) as turn:  # type: ignore[type-var]
                for event in turn:
                    events.append(event)
                    if asked.save_as is None:
                        print(json.dumps(event, ensure_ascii=False), flush=True)
        except (ConfigError, CancelledError) as error:
            failure = {"error": type(error).__name__, "message": str(error)}
            print(f"no answer: {error}", file=sys.stderr)
    if asked.save_as is not None:
        given = {
            "message": asked.message, "model": asked.model, "effort": asked.effort,
            "conversation_id": asked.conversation,
        }  # fmt: skip
        saved = Recorded.saved
        item = {
            "name": asked.save_as,
            "turn": {name: value for name, value in given.items() if value is not None},
            "output": [record_of(line) for line in saved.get("output", [])],
            "errors": saved.get("errors", []),
            "exit_code": saved.get("exit_code", 0),
            "words": saved.get("words"),
            "environment": saved.get("environment", {}),
            "folder": f"{{home}}/{Antigravity.folder}" if Antigravity.folder else None,
            "opened": opened,
            "events": events,
            "failure": failure,
        }
        print(json.dumps(item, indent=2, ensure_ascii=False))
        print("Take out every key, account, name and path of yours first.", file=sys.stderr)
    return 1 if failure else 0


if __name__ == "__main__":
    sys.exit(main())
