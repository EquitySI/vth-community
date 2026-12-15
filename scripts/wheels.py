"""The prebuilt wheels of native packages (PLG-36, Spec 41 section 15.2 ``wheels``): the rules
`make build` (scripts/build_entry.py), the catalog workflow (scripts/build_wheels.py), the
generator (scripts/build_catalog.py) and the validator (scripts/validate_catalog.py) share.

A package with ``[tool.vth] native = true`` ships compiled code. It is never built on the
person's machine: the ``catalog.yml`` workflow builds its wheels on GitHub's runners from the
reviewed source and commits them under ``wheels/<id>/<version>/<file>.whl``, and the catalog line
lists them as ``wheels: [{file, platform, sha256, bytes}]``. ``vth plugins install`` fetches the
one for the person's platform, checks its size, SHA-256, file name and file list, and installs it
with ``pip install --no-deps``.

A wheel here is accepted when:

* its file name is ``<dist>-<version>-<python>-<abi>-<platform>.whl`` with ``<dist>`` the
  package's name as a wheel spells it (``kimnt93.demo-rust`` is ``kimnt93_demo_rust``) and the
  package's version;
* it runs on every Python vth supports (3.11 and later) with one file per platform: the stable ABI
  (``cp311-abi3`` or an older ``cp3X``) or a pure ``py3-none-any``;
* it is at most 15,000,000 bytes (``WHEEL_MAX_BYTES``);
* its file list passes the core's stage rule (``plugin_wheel.wheel_problem``): only the package's
  own import tree ``vth/community_<owner_>/<slug_>/`` and its one dist-info.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass
from typing import Any, Final

from vector_trading.extensions import ids
from vector_trading.extensions.catalog import version_key
from vector_trading.extensions.contracts import WHEEL_MAX_BYTES
from vector_trading.services.plugin_wheel import wheel_problem

#: The folder of the repository that holds the wheels: written by the catalog workflow only.
WHEELS_DIR: Final = "wheels"
#: The versions of one entry whose wheels the repository keeps: the newest two.
KEEP_VERSIONS: Final = 2
#: The oldest Python vth runs on: a stable-ABI wheel is tagged for it or an older one.
PYTHON_FLOOR: Final = (3, 11)

_NAME = re.compile(
    r"(?P<dist>[A-Za-z0-9_.]+)-(?P<version>[A-Za-z0-9_.!+]+)(?:-\d[A-Za-z0-9_.]*)?"
    r"-(?P<python>[a-z0-9_.]+)-(?P<abi>[a-z0-9_.]+)-(?P<platform>[A-Za-z0-9_.]+)\.whl"
)
_PATH = re.compile(r"wheels/(?P<id>[^/]+)/(?P<version>[^/]+)/(?P<file>[^/]+\.whl)")
_VERSIONED_TAG = re.compile(r"(?:many|musl)linux_(\d+)_(\d+)_\w+|macosx_(\d+)_(\d+)_\w+")


@dataclass(frozen=True)
class WheelName:
    """The parts of a wheel's file name (PEP 427, PEP 425)."""

    dist: str
    version: str
    python: tuple[str, ...]
    abi: tuple[str, ...]
    platforms: tuple[str, ...]

    @property
    def platform(self) -> str:
        """The platform tag the catalog lists: of a compressed set (``manylinux_2_27_x86_64.
        manylinux_2_28_x86_64``), the one the most machines meet (the oldest C library or
        macOS); the file name carries it, as the core's install checks."""

        def need(tag: str) -> tuple[int, int]:
            found = _VERSIONED_TAG.fullmatch(tag)
            if found is None:
                return (0, 0)
            major, minor = found[1] or found[3], found[2] or found[4]
            return (int(major), int(minor))

        return min(self.platforms, key=lambda tag: (need(tag), self.platforms.index(tag)))


def parse_name(file: str) -> WheelName | None:
    """The parts of the wheel file name ``file`` (the last path part), or ``None``."""
    found = _NAME.fullmatch(file.rsplit("/", 1)[-1])
    if found is None:
        return None
    return WheelName(
        found["dist"],
        found["version"],
        tuple(found["python"].split(".")),
        tuple(found["abi"].split(".")),
        tuple(found["platform"].split(".")),
    )


def dist_of(name: str) -> str:
    """``name`` as a wheel file name spells the distribution (PEP 427)."""
    return re.sub(r"[-_.]+", "_", name).lower()


def _runs_everywhere(name: WheelName) -> bool:
    """One file per platform for every Python from 3.11: the stable ABI of 3.11 or older, or a
    pure Python 3 wheel."""
    if name.abi == ("abi3",):
        for tag in name.python:
            found = re.fullmatch(r"cp3(\d+)", tag)
            if found is None or (3, int(found[1])) > PYTHON_FLOOR:
                return False
        return True
    return name.abi == ("none",) and set(name.python) <= {"py3", "py2.py3"}


def problems(data: bytes, file: str, *, name: str, version: str, package: str) -> list[str]:
    """What stops the wheel ``data`` (file name ``file``) from being the prebuilt wheel of the
    package ``name`` ``version`` whose import path is ``package``; empty when nothing does."""
    base = file.rsplit("/", 1)[-1]
    parsed = parse_name(base)
    if parsed is None:
        return [f"{base}: not a wheel file name (<dist>-<version>-<python>-<abi>-<platform>.whl)."]
    out: list[str] = []
    if parsed.dist.lower() != dist_of(name) or parsed.version != version:
        out.append(f"{base}: names {parsed.dist} {parsed.version}, not {dist_of(name)} {version}.")
    if not _runs_everywhere(parsed):
        out.append(
            f"{base}: is tagged {'.'.join(parsed.python)}-{'.'.join(parsed.abi)}; a native "
            "wheel uses the stable ABI of Python 3.11 (cp311-abi3) so one file per platform runs "
            "on every Python vth supports."
        )
    if len(data) > WHEEL_MAX_BYTES:
        out.append(f"{base}: {len(data)} bytes is over the limit of {WHEEL_MAX_BYTES} bytes.")
    found = wheel_problem(data, name=name, version=version, package=package)
    if found is not None:
        out.append(f"{base}: {found}.")
    return out


def native(pyproject: str | None) -> bool:
    """Whether a package's ``pyproject.toml`` text says ``[tool.vth] native = true``."""
    try:
        document = tomllib.loads(pyproject or "")
    except tomllib.TOMLDecodeError:
        return False
    return document.get("tool", {}).get("vth", {}).get("native") is True


def package_of(entry_id: str) -> str:
    """The import path of the package ``<owner>.<slug>``."""
    owner, slug = entry_id.split(".", 1)
    return ids.import_path(owner, slug)


def split_path(path: str) -> tuple[str, str, str] | None:
    """``(id, version, file)`` of a path ``wheels/<id>/<version>/<file>.whl``, else ``None``."""
    found = _PATH.fullmatch(path)
    return None if found is None else (found["id"], found["version"], found["file"])


def listing(paths: tuple[str, ...], read: Any, entry_id: str, versions: list[str]) -> list[dict]:
    """The ``wheels`` field of the catalog line of ``entry_id``: one item per wheel under
    ``wheels/<entry_id>/<version>/`` for a ``version`` of the line, sorted by file. ``read(path)``
    gives a file's bytes."""
    out: list[dict[str, Any]] = []
    for path in sorted(paths):
        parts = split_path(path)
        if parts is None or parts[0] != entry_id or parts[1] not in versions:
            continue
        parsed = parse_name(parts[2])
        data = read(path)
        if parsed is None or data is None:
            continue
        out.append(
            {
                "file": path,
                "platform": parsed.platform,
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
            }
        )
    return out


def newest(versions: set[str], keep: int = KEEP_VERSIONS) -> list[str]:
    """The ``keep`` newest of ``versions``, newest first."""
    return sorted(versions, key=version_key, reverse=True)[:keep]
