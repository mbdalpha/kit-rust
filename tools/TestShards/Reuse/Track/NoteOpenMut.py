from __future__ import annotations

import os as OsLib

from tools.TestShards.Reuse.Child.ChildStart import ReadPath
from tools.TestShards.Reuse.Track.AuditPath import AuditPath
from tools.TestShards.Reuse.Track.ContextMut import ContextMut
from tools.TestShards.Reuse.Track.FindOpener import FindOpener
from tools.TestShards.Reuse.Track.IsReadOpen import IsReadOpen
from tools.TestShards.Reuse.Track.NoteListMut import NoteListMut
from tools.TestShards.Reuse.Track.TrackState import TrackState


# a directory handle exposes entry names rather than file content so it needs the folder rule
def IsFolder(PathValue: object) -> bool:
    PathText = ReadPath(PathValue)
    return PathText is not None and OsLib.path.isdir(PathText)


# the note open contract needs a shared interpretation so dependency changes cannot revive stale passing results
def NoteOpenMut(State: TrackState, ArgList: tuple[object, ...]) -> None:
    PathValue, ModeValue, FlagValue = (*ArgList, None, None, None)[:3]
    if PathValue is None or not IsReadOpen(ModeValue, FlagValue):
        return
    RelText = AuditPath(State.RootText, PathValue)
    if not RelText:
        return
    if IsFolder(PathValue):
        NoteListMut(State, (PathValue,))
        return
    Opener, _ = FindOpener(State.RootText)
    if Opener is not None and Opener != RelText:
        State.Links.setdefault(Opener, set()).add(RelText)
    Record = ContextMut(State)
    if Record is not None:
        Record.Files.add(RelText)
