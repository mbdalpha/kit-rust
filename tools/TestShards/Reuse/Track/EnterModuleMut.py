from __future__ import annotations

import os as OsLib
from pathlib import Path as FilePath

from tools.TestShards.Reuse.Track.TrackState import TrackState

# the start file lives beside its reader so both always describe the same record format
KHookPath = str(FilePath(__file__).resolve().parents[1] / "Child/ChildStart.py")

# children only record while a module owns them so worker processes never record themselves
KTrackNames = ("DIR", "ROOT", "COPY", "HOOK", "MODULE")


# child processes learn their owning module from the environment because audit hooks cannot change a start
def EnterModuleMut(State: TrackState, ModKey: str | None) -> None:
    State.Current = ModKey
    CopyText = OsLib.environ.get("KIT_RESEARCH_CHECKOUT", "")
    CopyRoot = OsLib.path.realpath(CopyText) if CopyText else ""
    Values = (State.ChildDir, State.RootText.rstrip(OsLib.sep), CopyRoot, KHookPath)
    for NameText, ValueText in zip(KTrackNames, (*Values, ModKey or ""), strict=True):
        if ModKey is None:
            _ = OsLib.environ.pop(f"KIT_TRACK_{NameText}", None)
        else:
            OsLib.environ[f"KIT_TRACK_{NameText}"] = ValueText
