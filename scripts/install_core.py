"""Run pip with a temporary folder on disk: `make install-core` runs this.

    python scripts/install_core.py <command> [argument ...]    # python -m pip install ...

pip clones the core and builds its Rust code below `TMPDIR`, by default `/tmp`, which is a memory
disk on many machines. So every run makes a folder of its own, `run-vth-core-*`, and the command
gets it as `TMPDIR`. The parent is `VTH_INSTALL_TMPDIR`, else
`$XDG_CACHE_HOME/vth-community/install-tmp`, else `~/.cache/vth-community/install-tmp`. The
caller's `TMPDIR` is not used: coding tools set it to a folder below `/tmp`.

The folder is removed when the command ends, and on INT, TERM and HUP. When only the parent
(`make`) is killed, as some `timeout` commands do, the run stops as on a TERM, so that no build goes
on with nobody waiting for it. After a KILL of this script the folder stays, and the next run
removes it. A run holds a lock (`flock`) on its folder, and so does its command; the
system ends the lock with them, so a free lock means a dead run, whatever its process id is now.

Exit: the command's own code, 128 + the signal's number when a signal ended it, 2 on a usage error
or a folder that cannot be made. Linux and macOS; the standard library only.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from types import FrameType
from typing import Final

PREFIX: Final = "run-vth-core-"
STOPS: Final = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
#: Seconds a stopped command gets to end by itself before the next, harder signal.
GRACE: Final = 5.0


def say(text: str) -> None:
    # A caller that is gone may have closed the pipe; the run still has to clean up.
    with contextlib.suppress(OSError):
        print(f"install_core: {text}", file=sys.stderr, flush=True)


def parent_folder() -> Path:
    named = os.environ.get("VTH_INSTALL_TMPDIR")
    if named:
        return Path(named).expanduser().absolute()
    cache = Path(os.environ.get("XDG_CACHE_HOME") or "")
    # The XDG specification: a relative path is ignored.
    base = cache if cache.is_absolute() else Path.home() / ".cache"
    return base / "vth-community" / "install-tmp"


@contextlib.contextmanager
def opened(folder: Path) -> Iterator[int]:
    """The descriptor of a folder; its lock ends when every process that has it closed it."""
    descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        yield descriptor
    finally:
        os.close(descriptor)


def remove(folder: Path) -> None:
    # Again when a process that is just ending still wrote a file.
    for pause in (0.0, 0.2, 1.0):
        time.sleep(pause)
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return
    say(f"could not remove {folder}; the next install tries again")


def sweep(parent: Path) -> None:
    """Remove the folders of dead runs. The caller holds the parent's lock."""
    for folder in sorted(parent.glob(f"{PREFIX}*")):
        try:
            if folder.lstat().st_uid != os.getuid():
                continue
            with opened(folder) as descriptor:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                say(f"removing what a cut-off install left: {folder}")
                remove(folder)
        except BlockingIOError:
            continue  # a live run
        except OSError as error:
            say(f"left {folder} alone: {error}")


@contextlib.contextmanager
def run_folder(parent: Path) -> Iterator[tuple[Path, int]]:
    """A locked folder of this run, and its descriptor. Another run neither sees it before it is
    locked nor sweeps at the same time: both happen under the parent's lock."""
    with contextlib.ExitStack() as stack:
        with opened(parent) as gate:
            fcntl.flock(gate, fcntl.LOCK_EX)
            sweep(parent)
            folder = Path(tempfile.mkdtemp(prefix=PREFIX, dir=parent))
            descriptor = stack.enter_context(opened(folder))
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            stack.callback(remove, folder)  # before the lock ends
        yield folder, descriptor


def tree(root: int) -> list[int]:
    """The process ``root`` and all below it, parents first (one `-o` per column: macOS)."""
    try:
        table = subprocess.run(
            ["ps", "-A", "-o", "pid=", "-o", "ppid="], capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return [root]
    children: dict[int, list[int]] = {}
    for line in table.splitlines():
        pid, parent = map(int, line.split())
        children.setdefault(parent, []).append(pid)
    found = [root]
    for pid in found:
        found.extend(children.get(pid, []))
    return found


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def stop(child: subprocess.Popen[bytes], signum: int) -> None:
    """End the command and the build below it. A signal to this process alone (`make` passes only
    TERM on) did not reach them. Ctrl-C did, and pip rolls back on it, so it gets the time to."""
    pids = tree(child.pid)
    for send in (None, signal.SIGTERM, signal.SIGKILL):
        if send is None and signum != signal.SIGINT:
            continue
        for pid in pids:
            if send is not None:
                with contextlib.suppress(OSError):
                    os.kill(pid, send)
        until = time.monotonic() + GRACE
        while time.monotonic() < until:
            # poll() first: it reaps the child, which is a zombie and so "alive" until then.
            if child.poll() is not None and not any(map(alive, pids)):
                return
            time.sleep(0.05)


def run(command: list[str], parent: Path) -> int:
    stopped: list[int] = []
    caller = os.getppid()

    def note(signum: int, _frame: FrameType | None) -> None:
        stopped.append(signum)

    for signum in STOPS:
        # nohup and a background job of a script ignore a signal on purpose: keep that.
        if signal.getsignal(signum) is not signal.SIG_IGN:
            signal.signal(signum, note)
    with run_folder(parent) as (folder, descriptor):
        if not stopped:
            say(f"temporary folder {folder}")
            child = subprocess.Popen(
                command, env=os.environ | {"TMPDIR": str(folder)}, pass_fds=(descriptor,)
            )
            while child.poll() is None and not stopped:
                with contextlib.suppress(subprocess.TimeoutExpired):
                    child.wait(timeout=0.2)
                if os.getppid() != caller:
                    say("the caller is gone: stopping")
                    stopped.append(signal.SIGTERM)
            if stopped:
                stop(child, stopped[0])
    if stopped:
        return 128 + stopped[0]
    return child.returncode if child.returncode >= 0 else 128 - child.returncode


def main(command: list[str]) -> int:
    if not command:
        say("usage: install_core.py <command> [argument ...]")
        return 2
    parent = parent_folder()
    try:
        parent.mkdir(parents=True, exist_ok=True)
        return run(command, parent)
    except OSError as error:
        say(f"{error} (VTH_INSTALL_TMPDIR names another folder than {parent})")
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
