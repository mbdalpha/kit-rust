from __future__ import annotations

from tools.TestShards.Reuse.Child.ChildStart import IsNested, IsTracked
from tools.TestShards.Reuse.Track.ContextMut import ContextMut
from tools.TestShards.Reuse.Track.FindOpener import FindOpener
from tools.TestShards.Reuse.Track.TrackState import TrackState


# the note spawn contract needs a shared interpretation so dependency changes cannot revive stale passing results
def NoteSpawnMut(
    State: TrackState, EventName: str, ArgList: tuple[object, ...]
) -> None:
    if IsNested(EventName):
        return
    Opener, _ = FindOpener(State.RootText)
    Record = ContextMut(State)
    if (
        Record is not None
        and EventName != "os.fork"
        and IsTracked(EventName, ArgList)
    ):
        Record.Spawns += 1
        if Opener is not None:
            Record.Openers.add(Opener)
        return
    if Opener is not None:
        State.Spawners.add(Opener)
    if Record is not None:
        Record.Opaque = True
