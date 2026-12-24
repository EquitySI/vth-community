"""`make install-core` (``scripts/install_core.py``): pip's temporary folder is on disk and goes
when the run ends. The real ``make`` runs with a stand-in for ``PYTHON``: it runs a script with the
real Python and takes the place of ``-m pip``, so nothing is installed and nothing is fetched.
"""

from __future__ import annotations

import os
import shlex
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT = ROOT / "scripts" / "install_core.py"

#: It writes its TMPDIR and arguments to $SEEN, leaves a file and a "build" (a child process) as
#: pip does, waits while $HOLD is a file, and exits with $CODE.
STAND_IN = """\
import os, subprocess, sys, time
from pathlib import Path

if sys.argv[1] != "-m":
    os.execv(sys.executable, [sys.executable, *sys.argv[1:]])
seen, hold = Path(os.environ["SEEN"]), Path(os.environ["HOLD"])
Path(os.environ["TMPDIR"], "pip-install-x", "target").mkdir(parents=True)
build = subprocess.Popen(["sleep", "300"])
Path(f"{seen}.new").write_text("\\n".join([os.environ["TMPDIR"], str(build.pid), *sys.argv[1:]]))
Path(f"{seen}.new").rename(seen)
while hold.is_file():
    time.sleep(0.05)
build.kill()
build.wait()
sys.exit(int(os.environ.get("CODE", "0")))
"""


def until(true: Callable[[], object], what: str) -> None:
    end = time.monotonic() + 20
    while not true():
        assert time.monotonic() < end, f"not within 20 s: {what}"
        time.sleep(0.02)


def running(pid: int) -> bool:
    state = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True
    ).stdout.strip()
    return bool(state) and not state.startswith("Z")


@dataclass
class Run:
    """One `make install-core` in a process group of its own."""

    process: subprocess.Popen[str]
    seen: Path
    hold: Path

    def saw(self) -> list[str]:
        until(self.seen.is_file, "pip started")
        return self.seen.read_text().splitlines()

    @property
    def tmpdir(self) -> Path:
        return Path(self.saw()[0])

    @property
    def build(self) -> int:
        return int(self.saw()[1])

    @property
    def arguments(self) -> list[str]:
        return self.saw()[2:]

    def kill(self, signum: int) -> None:
        os.killpg(self.process.pid, signum)

    def end(self) -> str:
        return self.process.communicate(timeout=30)[0]


@dataclass
class Machine:
    """A home, a stand-in for PYTHON and the runs of one test."""

    home: Path
    env: dict[str, str]
    runs: list[Run] = field(default_factory=list)

    @property
    def parent(self) -> Path:
        return self.home / ".cache" / "vth-community" / "install-tmp"

    def left(self) -> list[Path]:
        return sorted(self.parent.iterdir())

    def start(self, *variables: str, hold: bool = False, env: dict[str, str] | None = None) -> Run:
        number = len(self.runs)
        seen, held = self.home / f"seen-{number}", self.home / f"hold-{number}"
        if hold:
            held.touch()
        process = subprocess.Popen(
            ["make", "install-core", f"PYTHON={self.home / 'python'}", *variables],
            cwd=ROOT,
            env=self.env | {"SEEN": str(seen), "HOLD": str(held)} | (env or {}),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        self.runs.append(Run(process, seen, held))
        return self.runs[-1]


@pytest.fixture
def machine(tmp_path: Path) -> Iterator[Machine]:
    (tmp_path / "stand_in.py").write_text(STAND_IN)
    stand_in = tmp_path / "python"
    command = shlex.join([sys.executable, str(tmp_path / "stand_in.py")])
    stand_in.write_text(f'#!/bin/sh\nexec {command} "$@"\n')
    stand_in.chmod(0o755)
    # Not what a `make check` around this test, or the caller, set for its own run.
    ours = ("MAKE", "MFLAGS", "VT_CORE_PATH", "VTH_INSTALL_TMPDIR", "XDG_CACHE_HOME", "CODE")
    env = {name: value for name, value in os.environ.items() if not name.startswith(ours)}
    machine = Machine(tmp_path, env | {"HOME": str(tmp_path), "TMPDIR": "/tmp/x"})
    yield machine
    for run in machine.runs:
        run.hold.unlink(missing_ok=True)
        try:
            run.kill(signal.SIGKILL)
        except ProcessLookupError:
            pass
        if run.process.stdout is not None and not run.process.stdout.closed:
            run.end()


def test_pip_gets_a_folder_on_disk_and_it_goes(machine: Machine) -> None:
    run = machine.start(hold=True)
    assert run.tmpdir.parent == machine.parent
    assert run.tmpdir.is_dir()
    run.hold.unlink()
    out = run.end()
    assert run.process.returncode == 0, out
    assert machine.left() == []
    revision = (ROOT / "CORE_REVISION").read_text().strip()
    core = f"vector-trading @ git+https://github.com/EquitySI/vth@{revision}"
    assert run.arguments == ["-m", "pip", "install", core, "pytest>=8"]


def test_a_core_checkout_gets_the_same_folder(machine: Machine) -> None:
    run = machine.start("VT_CORE_PATH=/some/core")
    assert run.end() and run.process.returncode == 0
    assert run.tmpdir.parent == machine.parent
    assert run.arguments == ["-m", "pip", "install", "-e", "/some/core", "pytest>=8"]
    assert machine.left() == []


@pytest.mark.parametrize(
    ("name", "below"),
    [("VTH_INSTALL_TMPDIR", ""), ("XDG_CACHE_HOME", "vth-community/install-tmp")],
)
def test_the_caller_names_the_parent(machine: Machine, name: str, below: str) -> None:
    named = machine.home / "named folder"
    env = {"XDG_CACHE_HOME": str(machine.home / "cache"), name: str(named)}
    run = machine.start(env=env)
    assert run.end() and run.process.returncode == 0
    assert run.tmpdir.parent == named / below
    assert list((named / below).iterdir()) == []
    assert not machine.parent.exists()


def test_a_failure_keeps_pips_exit_code(machine: Machine) -> None:
    run = machine.start(env={"CODE": "7"})
    out = run.end()
    # make itself exits 2 for every failed recipe and prints the recipe's code.
    assert run.process.returncode == 2 and "Error 7" in out, out
    assert run.tmpdir.parent == machine.parent
    assert machine.left() == []
    env = machine.env | {"SEEN": str(run.seen), "HOLD": str(run.hold), "CODE": "7"}
    command = [sys.executable, str(SCRIPT), str(machine.home / "python"), "-m", "pip"]
    assert subprocess.run(command, env=env).returncode == 7


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP])
def test_a_stopped_run_removes_its_folder(machine: Machine, signum: int) -> None:
    run = machine.start(hold=True)
    build = run.build
    run.kill(signum)
    run.end()
    assert run.process.returncode != 0
    assert machine.left() == []
    assert not running(build)


def test_a_term_to_make_alone_ends_the_build_too(machine: Machine) -> None:
    run = machine.start(hold=True)
    build = run.build
    run.process.terminate()
    run.end()
    assert run.process.returncode != 0
    assert machine.left() == []
    assert not running(build)


@pytest.mark.parametrize("closed", [False, True], ids=["output open", "output closed"])
def test_a_kill_of_make_alone_ends_the_run(machine: Machine, closed: bool) -> None:
    """Not every `timeout --signal=KILL` reaches the process group."""
    run = machine.start(hold=True)
    build = run.build
    if closed:
        assert run.process.stdout is not None
        run.process.stdout.close()
    run.process.kill()
    run.process.wait()
    assert closed or "the caller is gone" in run.end()
    until(lambda: machine.left() == [], "the folder is removed")
    assert not running(build)


def test_the_next_run_removes_what_a_killed_run_left(machine: Machine) -> None:
    killed = machine.start(hold=True)
    folder = killed.tmpdir
    killed.kill(signal.SIGKILL)
    killed.end()
    assert machine.left() == [folder]
    foreign = [machine.parent / "pip-install-other", machine.parent / "notes"]
    for other in foreign:
        other.mkdir()
    after = machine.start()
    out = after.end()
    assert after.process.returncode == 0, out
    assert f"removing what a cut-off install left: {folder}" in out
    assert machine.left() == sorted(foreign)


def test_a_live_run_keeps_its_folder(machine: Machine) -> None:
    live = machine.start(hold=True)
    folder = live.tmpdir
    other = machine.start()
    assert other.end() and other.process.returncode == 0
    assert other.tmpdir != folder
    assert machine.left() == [folder] and (folder / "pip-install-x").is_dir()
    live.hold.unlink()
    out = live.end()
    assert live.process.returncode == 0, out
    assert machine.left() == []


def test_pip_alive_after_its_script_was_killed_keeps_the_folder(machine: Machine) -> None:
    """A KILL of the script alone: pip still builds, and it holds the lock."""
    live = machine.start(hold=True)
    folder = live.tmpdir
    table = subprocess.run(
        ["ps", "-A", "-o", "pid=", "-o", "args="], capture_output=True, text=True
    ).stdout
    mine = [
        int(line.split()[0])
        for line in table.splitlines()
        if str(SCRIPT.name) in line and sys.executable in line and str(machine.home) in line
    ]
    assert len(mine) == 1, table
    os.kill(mine[0], signal.SIGKILL)
    assert machine.start().end()
    assert machine.left() == [folder]
    live.kill(signal.SIGKILL)
    until(lambda: not running(live.build), "the build ended")
    assert machine.start().end()
    assert machine.left() == []
