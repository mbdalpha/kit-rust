from __future__ import annotations

import os as OsLib
from collections.abc import Callable


from tools.TestShards.Reuse.Track.ContextMut import ContextMut
from tools.TestShards.Reuse.Track.NoteOpenMut import NoteOpenMut
from tools.TestShards.Reuse.Track.TrackState import TrackState


# opens behind a directory handle need the worker state because the audit event omits the directory
class OpenNotes:

    # the original call must survive because the wrapper replaces it for the whole session
    def __init__(self, State: TrackState) -> None:
        super().__init__()
        self.State = State
        self.OpenRaw: Callable[..., int] = OsLib.open

    # resolved paths follow the same rule as every other read in this process
    def NotePath(self, PathValue: object, KindText: str) -> None:
        if self.State.Active and KindText == "F":
            NoteOpenMut(self.State, (PathValue, None, OsLib.O_RDONLY))

    # an unresolved directory makes only the current module opaque rather than losing the whole cache
    def WriteLine(self, KindText: str, Text: str) -> None:
        Record = ContextMut(self.State)
        if KindText == "X" and Text and Record is not None:
            Record.Opaque = True
