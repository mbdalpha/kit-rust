from __future__ import annotations

import json as JsonLib
from pathlib import Path as FilePath

from tools.TestShards.Reuse.Child.ChildLog import ChildLog


# the log operation needs a distinct decoding boundary so dependency changes cannot revive stale passing results
def ReadLog(LogPath: FilePath) -> ChildLog:
    Lines = LogPath.read_text(encoding="utf-8").splitlines()
    Groups: dict[str, list[str]] = {}
    for LineText in Lines:
        KindText, ValueText = JsonLib.loads(LineText)
        Groups.setdefault(KindText, []).append(ValueText)
    Header = JsonLib.loads(Groups["H"][0])
    return ChildLog(
        int(Header["Pid"]),
        int(Header["Parent"]),
        str(Header["Module"]),
        str(Header["Python"]),
        Header["Helper"] is True,
        frozenset(Groups.get("F", ())),
        frozenset(Groups.get("D", ())),
        len(Groups.get("S", ())),
        "X" in Groups,
    )
