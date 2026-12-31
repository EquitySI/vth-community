"""What the tests of this entry share: the package below `src/`, and a stand-in for the program, a
small script that prints the output of a saved turn. No test starts the program of the agent.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from vector_trading.errors import CancelledError, ConfigError  # noqa: E402
from vector_trading.extensions.testing import HARNESS_KEY  # noqa: E402
from vector_trading.services.chat.drivers.base import ProviderEndpoint, SendRequest  # noqa: E402
from vector_trading.services.chat.harness_contract import ChatHarness  # noqa: E402
from vector_trading.services.chat.harness_driver import PluginDriver  # noqa: E402

_PROGRAM = """#!{python} -IS
import json, os, sys
plan = json.load(open({plan!r}, encoding="utf-8"))
if sys.argv[1:] == plan["models_words"]:
    sys.stdout.write(plan["models"])
    sys.exit(0 if plan["models"] else 1)
holds = sorted(name for name, value in os.environ.items() if plan["key"] in value)
json.dump([sys.argv[1:], holds], open({words!r}, "w", encoding="utf-8"))
sys.stderr.write(plan["errors"])
sys.stdout.buffer.write(plan["output"].encode("utf-8"))
sys.exit(plan["exit_code"])
"""


class Played(NamedTuple):
    words: list[str] | None  # None when the program was not started
    events: list[dict[str, Any]]
    failure: str | None
    holders: list[str]  # the variables of the program that held the key of the custom provider


def _printed(lines: list[Any], end: str = "\n") -> str:
    shown = [line if isinstance(line, str) else json.dumps(line) for line in lines]
    return ("\n".join(shown) + (end if shown else "")).replace("{key}", HARNESS_KEY)


@pytest.fixture
def play(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[[type[ChatHarness], dict[str, Any]], Played]:
    """Runs a saved turn through the runner of vth with a script in the place of the program, in an
    empty home."""

    def run(cls: type[ChatHarness], turn: dict[str, Any]) -> Played:
        home, script, words = tmp_path / "home", tmp_path / "program", tmp_path / "words.json"
        for name, text in {".keep": "", **turn.get("home", {})}.items():
            (home / name).parent.mkdir(parents=True, exist_ok=True)
            (home / name).write_text(text, encoding="utf-8")
        monkeypatch.setenv("HOME", str(home))
        if cls.home_variable is not None:
            monkeypatch.delenv(cls.home_variable, raising=False)
        plan = {
            "key": HARNESS_KEY,
            "models_words": list(cls.models_words),
            "models": _printed(turn.get("models", [])),
            "output": _printed(turn.get("output", []), turn.get("last_line_end", "\n")),
            "errors": _printed(turn.get("errors", [])),
            "exit_code": turn.get("exit_code", 0),
        }
        (tmp_path / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        text = _PROGRAM.format(
            python=sys.executable, plan=str(tmp_path / "plan.json"), words=str(words)
        )
        script.write_text(text, encoding="utf-8")
        script.chmod(0o700)
        asked, provider = turn["turn"], turn["turn"].get("provider")
        request = SendRequest(
            prompt=asked["message"],
            session_id="s_1",
            model=asked.get("model"),
            reasoning=asked.get("effort"),
            conversation_id=asked.get("conversation_id"),
            extra_args=asked.get("extra_words", []),
            files=[Path("{files}") / name for name in asked.get("files", [])],
            thread_usage=asked.get("thread_usage"),
            provider=provider
            and ProviderEndpoint(
                provider["name"], provider["base_url"], HARNESS_KEY if provider["key"] else None
            ),
        )
        events: list[dict[str, Any]] = []
        failure = None
        try:
            for event in PluginDriver(cls).send(str(script), request):
                events.append({name: value for name, value in event.items() if value is not None})
        except (ConfigError, CancelledError) as error:
            failure = str(error)
        started, holders = json.loads(words.read_text("utf-8")) if words.exists() else (None, [])
        return Played(started, events, failure, holders)

    return run
