"""Run Python Kit on many argument lists, importing it once and forking for each one."""

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

KWorkers = 2
KEnviron = {"COLUMNS": "80", "NO_COLOR": "1", "LC_ALL": "C.UTF-8"}
KResult = tuple[int, bytes, bytes]


def RunCase(Program: str, Args: list[str]) -> KResult:
    Result = subprocess.run([Program, *map(os.fsencode, Args)], capture_output=True, env={**os.environ, **KEnviron}, timeout=50, check=False)
    return Result.returncode, Result.stdout, Result.stderr


def RunForked(Args: list[str], Folder: Path, ModuleFile: Path | None = None) -> int:
    """Start Python Kit in a forked child whose output goes to files in Folder."""
    Folder.mkdir()
    Child = os.fork()
    if Child:
        return Child
    Code = 1
    try:
        for Number, Name in ((1, "out"), (2, "err")):
            os.dup2(os.open(Folder / Name, os.O_WRONLY | os.O_CREAT), Number)
        from KitCli.MainEntry import MainEntry as KitEntry

        os.environ.update(KEnviron)
        sys.argv[:] = ["kit", *Args]
        try:
            Code = KitEntry()
        except SystemExit as Stop:
            Code = Stop.code if isinstance(Stop.code, int) else int(Stop.code is not None)
        except BaseException:
            sys.excepthook(*sys.exc_info())
        if ModuleFile is not None:
            _ = ModuleFile.write_text(json.dumps(sorted(sys.modules)))
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        os._exit(Code)


def ReadForked(Child: int, Folder: Path) -> KResult:
    _, Status = os.waitpid(Child, 0)
    return os.waitstatus_to_exitcode(Status), (Folder / "out").read_bytes(), (Folder / "err").read_bytes()


def RunPython(Cases: list[list[str]], Folder: Path) -> list[KResult]:
    ModuleFile = Folder / "modules.json"
    _ = ReadForked(RunForked(Cases[0], Folder / "warm", ModuleFile), Folder / "warm")
    for Name in json.loads(ModuleFile.read_text()):
        if Name.partition(".")[0] in {"KitCli", "convert", "interchange"}:
            _ = importlib.import_module(Name)
    Results: list[KResult] = []
    Running: list[tuple[int, Path]] = []
    for Index, Args in enumerate(Cases):
        if len(Running) == KWorkers:
            Results.append(ReadForked(*Running.pop(0)))
        Target = Folder / str(Index)
        Running.append((RunForked(Args, Target), Target))
    return Results + [ReadForked(*Item) for Item in Running]
