from __future__ import annotations

import os as OsLib
import subprocess as Subprocess
import sys as System
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from itertools import repeat
from pathlib import Path as FilePath
from typing import NamedTuple


# findings travel with the passing files so callers can remember one and print the other
class RunResult(NamedTuple):
    Passed: list[str]
    Output: str
    IsClean: bool


# tools come from the running environment because the key describes only that environment
def FindTool(Command: Sequence[str]) -> list[str]:
    if Command[0] == "python":
        return [System.executable, *Command[1:]]
    ToolPath = FilePath(System.executable).parent / Command[0]
    return [str(ToolPath) if ToolPath.is_file() else Command[0], *Command[1:]]


# type checkers search the path for an interpreter so the running environment must come first
def MakeEnviron() -> dict[str, str]:
    FolderText = str(FilePath(System.executable).parent)
    PathText = OsLib.environ.get("PATH", "")
    return {**OsLib.environ, "PATH": f"{FolderText}{OsLib.pathsep}{PathText}"}


# merged output keeps each finding next to its summary because tools use both streams
def RunTool(
    RootPath: FilePath, Command: Sequence[str]
) -> Subprocess.CompletedProcess[str]:
    return Subprocess.run(
        FindTool(Command),
        cwd=RootPath,
        env=MakeEnviron(),
        stdout=Subprocess.PIPE,
        stderr=Subprocess.STDOUT,
        text=True,
        check=False,
    )


# halving a failed group isolates the bad files so clean neighbours keep their result
def RunGroup(
    RootPath: FilePath, Command: Sequence[str], Paths: Sequence[str]
) -> RunResult:
    Result = RunTool(RootPath, [*Command, *Paths])
    if Result.returncode == 0:
        return RunResult(list(Paths), "", True)
    if len(Paths) == 1:
        return RunResult([], Result.stdout or f"{Paths[0]} failed\n", False)
    Middle = len(Paths) // 2
    First = RunGroup(RootPath, Command, Paths[:Middle])
    Second = RunGroup(RootPath, Command, Paths[Middle:])
    if First.IsClean and Second.IsClean:
        return RunResult([], Result.stdout, False)
    return RunResult(First.Passed + Second.Passed, First.Output + Second.Output, False)


# bounded groups let two workers share the load so an edit never repeats the whole tree
def RunFiles(
    RootPath: FilePath,
    Command: Sequence[str],
    Paths: Sequence[str],
    Chunk: int,
    Workers: int,
) -> RunResult:
    Groups = [Paths[Start : Start + Chunk] for Start in range(0, len(Paths), Chunk)]
    with ThreadPoolExecutor(Workers) as WorkerPool:
        Results = list(
            WorkerPool.map(RunGroup, repeat(RootPath), repeat(Command), Groups)
        )
    return RunResult(
        [PathText for Result in Results for PathText in Result.Passed],
        "".join(Result.Output for Result in Results),
        all(Result.IsClean for Result in Results),
    )
