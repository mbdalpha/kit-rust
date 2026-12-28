from __future__ import annotations

import json as JsonLib
import subprocess as Subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path as FilePath
from typing import cast as CastValue

from tools.CheckCache.FileState import FileState
from tools.CheckCache.ListImports import ListImports
from tools.CheckCache.LinkImports import LinkImports
from tools.CheckCache.DigestImports import DigestImports
from tools.CheckCache.RunFiles import FindTool, MakeEnviron, RunResult
from tools.TestShards.Reuse.Cache.ReadObject import ReadObject
from tools.TestShards.Reuse.Cache.ReadStrings import ReadStrings


# parsed imports are remembered by content because parsing every source dominates a small edit
def ReadImports(
    RootPath: FilePath, StorePath: FilePath, Contents: Mapping[str, str]
) -> dict[str, list[str]]:
    Known: dict[str, object] = {}
    if StorePath.is_file():
        Known = ReadObject(JsonLib.loads(StorePath.read_text()), StorePath.name)
    Parsed = {
        ContentId: ReadStrings(Known[ContentId], ContentId)
        for ContentId in Contents.values()
        if ContentId in Known
    }
    IsChanged = False
    for PathText, ContentId in Contents.items():
        if ContentId not in Parsed:
            SourceText = (RootPath / PathText).read_text(encoding="utf-8-sig")
            Parsed[ContentId] = ListImports(SourceText)
            IsChanged = True
    if IsChanged:
        PartPath = StorePath.with_suffix(".partial")
        _ = PartPath.write_text(JsonLib.dumps(Parsed))
        _ = PartPath.replace(StorePath)
    return {PathText: Parsed[ContentId] for PathText, ContentId in Contents.items()}


# a closure digest stands for one file because its types depend on everything it imports
def DigestSources(
    RootPath: FilePath, StorePath: FilePath, States: Mapping[str, FileState]
) -> dict[str, str]:
    Contents = {
        PathText: State.Content
        for PathText, State in States.items()
        if State.Content
        and PathText.endswith((".py", ".pyi"))
        and not PathText.startswith(("examples/", "modules/", "re/"))
    }
    Imports = ReadImports(RootPath, StorePath, Contents)
    return DigestImports(LinkImports(Imports, frozenset(Contents)), Contents)


# a full run uses the configured folders because a long explicit list is much slower
def RunPyright(
    RootPath: FilePath,
    Command: Sequence[str],
    Paths: Sequence[str],
    IsAll: bool,
    Workers: int,
) -> RunResult:
    ArgList = ["--threads", str(Workers), "--outputjson", *([] if IsAll else ["-"])]
    Result = Subprocess.run(
        [*FindTool(Command), *ArgList],
        cwd=RootPath,
        env=MakeEnviron(),
        input="\n".join(Paths),
        capture_output=True,
        text=True,
        check=False,
    )
    if Result.returncode not in {0, 1}:
        return RunResult([], Result.stdout + Result.stderr, False)
    Report = ReadObject(JsonLib.loads(Result.stdout), "pyright")
    Summary = ReadObject(Report["summary"], "summary")
    if Summary["filesAnalyzed"] != len(Paths):
        return RunResult([], "pyright did not analyze every requested file\n", False)
    Diagnostics = Report["generalDiagnostics"]
    if not isinstance(Diagnostics, list):
        raise ValueError("pyright returned no diagnostics list")
    Reported: set[str] = set()
    Lines: list[str] = []
    for ItemInfo in CastValue(list[object], Diagnostics):
        Fields = ReadObject(ItemInfo, "diagnostic")
        Start = ReadObject(ReadObject(Fields["range"], "range")["start"], "start")
        NameText = FilePath(str(Fields["file"])).relative_to(RootPath).as_posix()
        Reported.add(NameText)
        LineNum = int(str(Start["line"])) + 1
        Lines.append(
            f"{NameText}:{LineNum}: {Fields['severity']}: {Fields['message']}\n"
        )
    Passed = [PathText for PathText in Paths if PathText not in Reported]
    return RunResult(Passed, "".join(Lines), Result.returncode == 0)
