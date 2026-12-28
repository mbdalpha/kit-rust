from __future__ import annotations

import argparse as Argparse
import subprocess as Subprocess
import sys as System
from pathlib import Path as FilePath

from tools.CheckCache.CheckSpec import CheckSpec
from tools.CheckCache.CheckTable import KChecks
from tools.CheckCache.PassStore import PassStore
from tools.CheckCache.ReadEnviron import ReadEnviron
from tools.CheckCache.ReadState import ReadState
from tools.CheckCache.SelectFiles import MakeKey


# explicit names let an author repeat one check while the default covers all of them
def ParseArgs(ArgList: list[str] | None) -> Argparse.Namespace:
    ParserInfo = Argparse.ArgumentParser(
        description="Run the repository checks whose inputs changed since they last passed."
    )
    _ = ParserInfo.add_argument(
        "Names",
        nargs="*",
        metavar="CHECK",
        help=" ".join(SpecInfo.Name for SpecInfo in KChecks),
    )
    _ = ParserInfo.add_argument(
        "--tests",
        dest="Tests",
        nargs="+",
        default=[],
        metavar="PATH",
        help="also run these test folders or modules",
    )
    _ = ParserInfo.add_argument("--workers", dest="Workers", type=int, default=2)
    return ParserInfo.parse_args(ArgList)


# the combined key answers an unchanged tree first because that is the most common run
def IsTreeClean(
    RootPath: FilePath, Store: PassStore, Selected: list[CheckSpec], Workers: int
) -> bool:
    States = ReadState(RootPath)
    EnvironText = ReadEnviron()
    Lines = [
        f"{PathText} {State.Index} {State.Content}"
        for PathText, State in States.items()
    ]
    WholeKey = MakeKey(repr(Selected), EnvironText, *Lines)
    if WholeKey in Store.LoadKeys("Whole"):
        print(f"{len(Selected)} checks passed, nothing changed")
        return True
    from tools.CheckCache.RunSpec import IsSpecClean

    Verdicts = [
        IsSpecClean(RootPath, Store, SpecInfo, States, EnvironText, Workers)
        for SpecInfo in Selected
    ]
    if all(Verdicts) and ReadState(RootPath) == States:
        Store.SaveKeys("Whole", [WholeKey])
    return all(Verdicts)


# test folders are named explicitly because the full suite takes hours on one machine
def MainRun(ArgList: list[str] | None = None) -> int:
    ArgsInfo = ParseArgs(ArgList)
    Names: list[str] = ArgsInfo.Names
    Folders: list[str] = ArgsInfo.Tests
    Unknown = set(Names) - {SpecInfo.Name for SpecInfo in KChecks}
    if Unknown:
        print(f"unknown checks: {' '.join(sorted(Unknown))}", file=System.stderr)
        return 2
    TopArgs = ["git", "rev-parse", "--show-toplevel"]
    RootPath = FilePath(Subprocess.check_output(TopArgs, text=True).strip())
    Store = PassStore(RootPath)
    IsClean = True
    if Names or not Folders:
        Selected = [
            SpecInfo for SpecInfo in KChecks if not Names or SpecInfo.Name in Names
        ]
        IsClean = IsTreeClean(RootPath, Store, Selected, ArgsInfo.Workers)
    if Folders:
        from tools.CheckCache.RunTests import IsTestsClean

        IsClean &= IsTestsClean(RootPath, Store.FolderPath, Folders, ArgsInfo.Workers)
    return 0 if IsClean else 1


if __name__ == "__main__":
    raise SystemExit(MainRun())
