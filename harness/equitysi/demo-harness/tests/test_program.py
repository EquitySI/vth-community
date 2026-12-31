"""The program itself, `demo-agent` in this folder: it prints what the saved turns say, and a turn of it
runs through vth's own runner. It is a script that repeats the message, so no account is used and
nothing is sent. The program of a real harness is never started by a test.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from vector_trading.errors import ConfigError
from vector_trading.services.chat.drivers.base import SendRequest
from vector_trading.services.chat.harness_driver import PluginDriver
from vth.community_equitysi.demo_harness import DemoAgent

HERE = Path(__file__).parent
TURNS = json.loads((HERE / "harness_answers.json").read_text(encoding="utf-8"))["turns"]


@pytest.fixture
def program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The script in a folder on `PATH`, as a person installs it, and an empty home."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    folder = tmp_path / "bin"
    folder.mkdir()
    file = Path(shutil.copy(HERE / "demo-agent", folder))
    file.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:{Path(sys.executable).parent}:/usr/bin:/bin")
    return file


@pytest.mark.parametrize("turn", TURNS, ids=lambda turn: turn["name"])
def test_it_prints_the_saved_output(program: Path, turn: dict[str, Any]) -> None:
    done = subprocess.run([program, *turn["words"]], capture_output=True, text=True, check=False)
    saved = [line if isinstance(line, str) else json.dumps(line) for line in turn["output"]]
    assert done.stdout.splitlines() == saved
    assert (done.returncode, done.stderr) == (turn["exit_code"], "")


def send(message: str, **more: Any) -> list[dict[str, Any]]:
    """One turn through the runner of vth, which finds the program on `PATH`."""
    driver = PluginDriver(DemoAgent)
    path, version = driver.detect()
    assert path is not None and version == "demo-agent 1.0"
    return list(driver.send(path, SendRequest(prompt=message, session_id="s_1", **more)))


@pytest.mark.usefixtures("program")
def test_a_turn_through_vth_repeats_the_message() -> None:
    first = send("hello there")[-1]
    assert (first["status"], first["response"]) == ("SUCCESS", "hello there")
    again = send("--help", conversation_id=first["conversation_id"])[-1]
    assert again["conversation_id"] == first["conversation_id"]
    assert again["response"] == "--help"  # a message, not an option


@pytest.mark.usefixtures("program")
def test_a_failed_turn_through_vth_names_the_reason() -> None:
    with pytest.raises(ConfigError, match="exited with code 3: you asked for a failure"):
        send("/fail")


def test_the_settings_file_names_the_model(program: Path, tmp_path: Path) -> None:
    file = tmp_path / "home/.demo-agent/settings.json"
    file.parent.mkdir(parents=True)
    file.write_text('{"model": "demo-2"}')
    assert PluginDriver(DemoAgent).default_model == "demo-2"
    done = subprocess.run([program, "run", "--json", "x"], capture_output=True, text=True, check=True)
    assert json.loads(done.stdout.splitlines()[0])["model"] == "demo-2"
