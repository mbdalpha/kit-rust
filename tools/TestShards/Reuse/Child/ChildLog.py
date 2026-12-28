from __future__ import annotations

from typing import NamedTuple


# child log needs an explicit state contract so dependency changes cannot revive stale passing results
class ChildLog(NamedTuple):
    Pid: int
    Parent: int
    Module: str
    Python: str
    Helper: bool
    Files: frozenset[str]
    Folders: frozenset[str]
    Spawns: int
    Opaque: bool
