from __future__ import annotations

import json as JsonLib
import subprocess as Subprocess
import sys as System
from collections.abc import Mapping, Sequence
from datetime import UTC
from datetime import datetime as DateTime
from datetime import timedelta as TimeDelta
from pathlib import Path as FilePath
from tempfile import TemporaryDirectory

from tools.CheckCache.FileState import FileState
from tools.CheckCache.ReadEnviron import ReadEnviron
from tools.CheckCache.ReadState import ReadState
from tools.CheckCache.SelectFiles import MakeKey
from tools.TestShards.ReadReportLog import ReadReportLog
from tools.TestShards.Reuse.Cache.ComputeGuard import ComputeGuard
from tools.TestShards.Reuse.Cache.DigestFolders import DigestFolders
from tools.TestShards.Reuse.Cache.FindMissing import FindMissing
from tools.TestShards.Reuse.Cache.LoadDeps import LoadDeps
from tools.TestShards.Reuse.Cache.MeasureModules import MeasureModules
from tools.TestShards.Reuse.Cache.ReadObject import ReadObject
from tools.TestShards.Reuse.Cache.ReadTexts import ReadTexts
from tools.TestShards.Reuse.Cache.TreeIndex import TreeIndex
from tools.TestShards.Reuse.Select.MatchEntry import MatchEntry
from tools.TestShards.TallyReports import TallyReports

# a week matches the queue so an unseen outside change cannot hide for longer
KMaxAge = TimeDelta(days=7)

# bounded batches keep finished results when a long run is interrupted
KBatch = 32

# record folders use a short digest prefix so directories stay small
KKeyLength = 24


# absent files are dropped because a sparse checkout runs its tests without them
def ReadPresent(States: Mapping[str, FileState]) -> TreeIndex:
    Blobs = {
        PathText: State.Content for PathText, State in States.items() if State.Content
    }
    return TreeIndex(Blobs, DigestFolders(Blobs))


# the guard covers pytest settings and recording code because either can change an outcome
def MakeTestGuard(TreeInfo: TreeIndex, EnvironText: str) -> str:
    GuardInfo = ComputeGuard(TreeInfo.Blobs, System.version)
    Sources = {
        PathText: BlobId
        for PathText, BlobId in TreeInfo.Blobs.items()
        if PathText.startswith("tools/CheckCache/")
    }
    return MakeKey("Tests", EnvironText, JsonLib.dumps([GuardInfo, Sources]))


# recorded inputs decide reuse because a test may read any repository file
class TestRecords:

    # the guard names the folder so records from another environment are never read
    def __init__(self, FolderPath: FilePath, GuardText: str) -> None:
        super().__init__()
        self.FolderPath = FolderPath / "Tests" / GuardText[:KKeyLength]
        self.FolderPath.mkdir(parents=True, exist_ok=True)

    # hashed names keep nested module paths inside one flat folder
    def FindRecord(self, ModKey: str) -> FilePath:
        return self.FolderPath / MakeKey(ModKey)[:KKeyLength]

    # the recorded tests stand for the module because collection inputs are recorded with it
    def IsCurrent(self, ModKey: str, TreeInfo: TreeIndex) -> bool:
        RecordPath = self.FindRecord(ModKey)
        if not RecordPath.is_file():
            return False
        Entry = ReadObject(JsonLib.loads(RecordPath.read_text()), ModKey)
        Members = list(ReadTexts(Entry.get("Outcomes"), ModKey))
        Oldest = DateTime.now(UTC) - KMaxAge
        return MatchEntry(ModKey, Entry, Members, TreeInfo, Oldest) is not None

    # replacing whole files keeps readers from seeing half of a record
    def SaveRecord(self, ModKey: str, Entry: Mapping[str, object]) -> None:
        RecordPath = self.FindRecord(ModKey)
        PartPath = RecordPath.with_suffix(".partial")
        _ = PartPath.write_text(JsonLib.dumps(Entry))
        _ = PartPath.replace(RecordPath)


# one batch records its inputs while it runs so the next run can prove nothing changed
def RunBatch(
    RootPath: FilePath, Records: TestRecords, Modules: Sequence[str], Workers: int
) -> int:
    Before = ReadPresent(ReadState(RootPath))
    with TemporaryDirectory(prefix="KitTests") as FolderText:
        LogPath = FilePath(FolderText) / "Report.jsonl"
        Status = Subprocess.run(
            [
                *(System.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"),
                *("-p", "tools.TestShards.Reuse.Track.TrackHooks"),
                *(f"--test-deps={FolderText}", f"--report-log={LogPath}"),
                *("--numprocesses", str(Workers), *Modules),
            ],
            cwd=RootPath,
            check=False,
        ).returncode
        LogInfo = ReadReportLog(LogPath)
        Graph = LoadDeps(sorted(LogPath.parent.glob("Deps-*.json")))
        if FindMissing([LogPath]) or Graph.Failed or not LogInfo.Finished:
            return Status or 1
    After = ReadPresent(ReadState(RootPath))
    EndTime = DateTime.now(UTC)
    Outcomes = TallyReports([LogInfo]).Outcomes
    Stamp = {"MeasuredAt": EndTime.isoformat(), "MeasuredRun": "local"}
    Entries, Reasons = MeasureModules(Graph, Before, Outcomes, Stamp)
    for ModKey, Entry in Entries.items():
        Members = [TestId for TestId in Outcomes if TestId.split("::")[0] == ModKey]
        if MatchEntry(ModKey, Entry, Members, After, EndTime - KMaxAge) is not None:
            Records.SaveRecord(ModKey, Entry)
    for ReasonText, Count in Reasons.items():
        print(f"{Count} test modules will run again because they {ReasonText}")
    return Status


# modules without a current record run again so reuse never hides an untested change
def IsTestsClean(
    RootPath: FilePath,
    StorePath: FilePath,
    Folders: Sequence[str],
    Workers: int,
) -> bool:
    TreeInfo = ReadPresent(ReadState(RootPath))
    EnvironText = ReadEnviron()
    Records = TestRecords(StorePath, MakeTestGuard(TreeInfo, EnvironText))
    Modules = [
        PathText
        for PathText in TreeInfo.Blobs
        if PathText.endswith("Tests.py")
        and any(
            f"{PathText}/".startswith(f"{PartText.rstrip('/')}/")
            for PartText in Folders
        )
    ]
    if not Modules:
        raise ValueError(f"no test modules in {' '.join(Folders)}")
    Pending = [
        PathText for PathText in Modules if not Records.IsCurrent(PathText, TreeInfo)
    ]
    Statuses = [
        RunBatch(RootPath, Records, Pending[Start : Start + KBatch], Workers)
        for Start in range(0, len(Pending), KBatch)
    ]
    Reused = len(Modules) - len(Pending)
    IsClean = not any(Statuses)
    VerdictText = "passed" if IsClean else "FAILED"
    print(f"Tests: {VerdictText}, {Reused} modules reused, {len(Pending)} run")
    return IsClean
