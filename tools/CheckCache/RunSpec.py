from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path as FilePath

from tools.CheckCache.CheckSpec import CheckSpec
from tools.CheckCache.FileState import FileState
from tools.CheckCache.PassStore import PassStore
from tools.CheckCache.RunFiles import RunFiles, RunResult, RunTool
from tools.CheckCache.RunPyright import DigestSources, RunPyright
from tools.CheckCache.ReadState import ReadState
from tools.CheckCache.SelectFiles import MakeGuard, MakeKey, MakeTreeKey, SelectFiles


# file keys name the path because several rules judge the name as well as the content
def MakeFileKeys(
    RootPath: FilePath,
    Store: PassStore,
    SpecInfo: CheckSpec,
    States: Mapping[str, FileState],
    GuardText: str,
) -> dict[str, str]:
    if SpecInfo.Unit == "Tree":
        return {}
    Paths = SelectFiles(SpecInfo, States)
    if SpecInfo.Unit != "Imports":
        return {
            PathText: MakeKey("File", GuardText, PathText, States[PathText].Content)
            for PathText in Paths
        }
    Digests = DigestSources(RootPath, Store.FolderPath / "ImportNames", States)
    return {
        PathText: MakeKey("Imports", GuardText, PathText, Digests[PathText])
        for PathText in Paths
    }


# each unit needs its own command form because only some tools accept a file list
def RunUnit(
    RootPath: FilePath,
    SpecInfo: CheckSpec,
    Pending: list[str],
    IsAll: bool,
    Workers: int,
) -> RunResult:
    if SpecInfo.Unit == "Tree":
        Outcome = RunTool(RootPath, SpecInfo.Command)
        IsClean = Outcome.returncode == 0
        return RunResult([], "" if IsClean else Outcome.stdout, IsClean)
    if not Pending:
        return RunResult([], "", True)
    if SpecInfo.Unit == "Imports":
        return RunPyright(RootPath, SpecInfo.Command, Pending, IsAll, Workers)
    return RunFiles(RootPath, SpecInfo.Command, Pending, SpecInfo.Chunk, Workers)


# keys are compared again after the run so an edit made meanwhile is never marked as checked
def IsSpecClean(
    RootPath: FilePath,
    Store: PassStore,
    SpecInfo: CheckSpec,
    States: Mapping[str, FileState],
    EnvironText: str,
    Workers: int,
) -> bool:
    GuardText = MakeGuard(SpecInfo, States, EnvironText)
    TreeKey = MakeTreeKey(SpecInfo, States, GuardText)
    Known = Store.LoadKeys(SpecInfo.Name)
    if TreeKey in Known:
        print(f"{SpecInfo.Name}: passed, unchanged")
        return True
    FileKeys = MakeFileKeys(RootPath, Store, SpecInfo, States, GuardText)
    Pending = [
        PathText for PathText, KeyText in FileKeys.items() if KeyText not in Known
    ]
    if SpecInfo.Unit == "Imports" and 2 * len(Pending) > len(FileKeys):
        Pending = list(FileKeys)
    Result = RunUnit(
        RootPath, SpecInfo, Pending, len(Pending) == len(FileKeys), Workers
    )
    After = ReadState(RootPath)
    AfterGuard = MakeGuard(SpecInfo, After, EnvironText)
    AfterKeys = MakeFileKeys(RootPath, Store, SpecInfo, After, AfterGuard)
    Passed = [
        FileKeys[PathText]
        for PathText in Result.Passed
        if AfterKeys.get(PathText) == FileKeys[PathText]
    ]
    if Result.IsClean and MakeTreeKey(SpecInfo, After, AfterGuard) == TreeKey:
        Passed.append(TreeKey)
    Store.SaveKeys(SpecInfo.Name, Passed)
    CountText = f", {len(Pending)} of {len(FileKeys)} files" if FileKeys else ""
    VerdictText = "passed" if Result.IsClean else "FAILED"
    print(f"{Result.Output}{SpecInfo.Name}: {VerdictText}{CountText}", flush=True)
    return Result.IsClean
