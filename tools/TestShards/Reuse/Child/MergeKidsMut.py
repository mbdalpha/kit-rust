from __future__ import annotations

import os as OsLib
import platform as Platform
from pathlib import Path as FilePath
from shutil import rmtree as RemoveTree

from tools.TestShards.Reuse.Child.ChildLog import ChildLog
from tools.TestShards.Reuse.Child.IsRunning import IsRunning
from tools.TestShards.Reuse.Child.ReadLog import ReadLog
from tools.TestShards.Reuse.Track.TrackState import TrackState


# every started process must be matched because one silent child could hide any dependency
def HasSilentChild(LogList: list[ChildLog], Module: str, Spawns: int) -> bool:
    Pending = [(OsLib.getpid(), Spawns)]
    Reached: set[int] = set()
    while Pending:
        Parent, Expected = Pending.pop()
        Children = [
            LogInfo
            for LogInfo in LogList
            if LogInfo.Parent == Parent and LogInfo.Pid not in Reached
        ]
        if len({LogInfo.Pid for LogInfo in Children if not LogInfo.Helper}) < Expected:
            return True
        Reached.update(LogInfo.Pid for LogInfo in Children)
        Pending.extend((LogInfo.Pid, LogInfo.Spawns) for LogInfo in Children)
    return any(
        LogInfo.Opaque
        or LogInfo.Module != Module
        or LogInfo.Pid not in Reached
        or LogInfo.Python != Platform.python_version()
        or IsRunning(LogInfo.Pid)
        for LogInfo in LogList
    )


# child reads join their module and the helper that started them so cached helper results stay covered
def MergeKidsMut(State: TrackState) -> None:
    ByModule: dict[str, list[ChildLog]] = {}
    for LogPath in sorted(FilePath(State.ChildDir).glob("Child-*.log")):
        try:
            LogInfo = ReadLog(LogPath)
        except (IndexError, KeyError, OSError, TypeError, ValueError):
            State.Failures += 1
            continue
        ByModule.setdefault(LogInfo.Module, []).append(LogInfo)
    for ModKey, Record in State.Modules.items():
        LogList = ByModule.get(ModKey, [])
        Files = {PathText for LogInfo in LogList for PathText in LogInfo.Files}
        Folders = {PathText for LogInfo in LogList for PathText in LogInfo.Folders}
        Record.Files.update(Files)
        Record.Folders.update(Folders)
        IsSilent = HasSilentChild(LogList, ModKey, Record.Spawns)
        Record.Opaque = Record.Opaque or IsSilent
        for Opener in Record.Openers:
            State.Links.setdefault(Opener, set()).update(Files - {Opener})
            State.Listers.setdefault(Opener, set()).update(Folders)
            if IsSilent:
                State.Spawners.add(Opener)
    RemoveTree(State.ChildDir, ignore_errors=True)
